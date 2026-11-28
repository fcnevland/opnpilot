"""OPNpilot - OPNsense companion for Home Assistant."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import time
from pathlib import Path

import ipaddress

import aiohttp
from aiohttp import web

from mcp_server import MCPServer
from mqtt_bridge import MQTTBridge
from opnsense import OPNsense, OPNsenseError
import theme

VERSION = "0.4.0"
DATA = Path("/data")
STATIC = Path(__file__).parent / "static"
# Supervisor ingress and other apps on the internal Home Assistant network.
INTERNAL_NET = ipaddress.ip_network("172.30.32.0/23")


def internal(remote: str | None) -> bool:
    try:
        ip = ipaddress.ip_address(remote or "")
    except ValueError:
        return False
    return ip.is_loopback or ip in INTERNAL_NET

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("opnpilot")


def load_options() -> dict:
    try:
        return json.loads((DATA / "options.json").read_text())
    except FileNotFoundError:
        return {}


OPT = load_options()
STATE: dict = {"ok": False, "error": "Starting...", "updated": None, "wan_history": [], "events": []}
THEME_RESULT: dict = {}
_last_online: dict[str, bool] = {}
_prev_traffic: dict | None = None


def mcp_token() -> str:
    f = DATA / "mcp_token"
    if f.exists() and f.read_text().strip():
        return f.read_text().strip()
    tok = secrets.token_urlsafe(24)
    f.write_text(tok)
    return tok


# ----------------------------------------------------------------- polling

def wan_key(ifaces: dict) -> str | None:
    wanted = (OPT.get("wan_interface") or "").strip().lower()
    if wanted:
        for k, i in ifaces.items():
            if wanted in (k.lower(), str(i.get("name", "")).lower(), str(i.get("device", "")).lower()):
                return k
    for k, i in ifaces.items():
        if str(i.get("device", "")).startswith("pppoe"):
            return k
    return "wan" if "wan" in ifaces else None


async def poll_once(api: OPNsense) -> None:
    global _prev_traffic
    system, gateways, devices, traffic = await asyncio.gather(
        api.system(), api.gateways(), api.devices(), api.traffic())
    if not system.get("version") and not gateways and not devices:
        raise OPNsenseError("OPNsense returned no data - check URL and API key.")
    wan = {}
    ifs = traffic.get("interfaces", {})
    key = wan_key(ifs)
    if key and _prev_traffic and key in _prev_traffic["interfaces"]:
        dt = float(traffic["time"]) - float(_prev_traffic["time"])
        if dt > 0:
            cur, old = ifs[key], _prev_traffic["interfaces"][key]
            rx = max(cur["rx"] - old["rx"], 0)
            tx = max(cur["tx"] - old["tx"], 0)
            wan = {"interface": cur.get("name") or key,
                   "download_mbps": round(rx * 8 / dt / 1e6, 2),
                   "upload_mbps": round(tx * 8 / dt / 1e6, 2)}
    elif key:
        wan = {"interface": ifs[key].get("name") or key}
    _prev_traffic = traffic
    now = time.time()
    if "download_mbps" in wan:
        hist = STATE["wan_history"]
        hist.append([round(now), wan["download_mbps"], wan["upload_mbps"]])
        cutoff = now - 3600
        while hist and hist[0][0] < cutoff:
            hist.pop(0)
        wan["peak_hour_mbps"] = max(h[1] for h in hist)
    for d in devices:
        if not d.get("mac"):
            continue
        prev = _last_online.get(d["mac"])
        if prev is not None and prev != bool(d.get("online")):
            STATE["events"].insert(0, {"time": round(now), "online": bool(d.get("online")),
                                       "name": d.get("description") or d.get("hostname") or d["mac"],
                                       "ip": d.get("ip")})
        _last_online[d["mac"]] = bool(d.get("online"))
    del STATE["events"][30:]
    STATE.update({
        "ok": True, "error": None, "updated": time.time(),
        "system": system, "gateways": gateways, "devices": devices, "wan": wan,
    })


async def poller(api: OPNsense, bridge: MQTTBridge | None) -> None:
    interval = int(OPT.get("scan_interval", 30))
    while True:
        try:
            await poll_once(api)
            if bridge:
                bridge.publish(STATE)
        except Exception as err:  # noqa: BLE001
            log.warning("poll failed: %s", err)
            STATE.update({"ok": False, "error": str(err)})
        await asyncio.sleep(interval)


async def supervisor_mqtt() -> dict | None:
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        return None
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get("http://supervisor/services/mqtt",
                             headers={"Authorization": f"Bearer {token}"}) as r:
                if r.status != 200:
                    return None
                return (await r.json()).get("data")
    except Exception as err:  # noqa: BLE001
        log.warning("could not get MQTT details: %s", err)
        return None


# ----------------------------------------------------------------- MCP tools

def build_mcp(api: OPNsense) -> MCPServer:
    srv = MCPServer("opnpilot", VERSION)

    def _match(d: dict, q: str) -> bool:
        q = q.lower().strip()
        return any(q in str(d.get(k, "")).lower()
                   for k in ("ip", "mac", "hostname", "description", "manufacturer"))

    @srv.tool("status", "Router overview: version, uptime, load, memory, firmware updates, "
              "gateways (internet), current WAN speed and device counts.")
    async def status():
        if not STATE.get("ok"):
            await poll_once(api)
        devs = STATE.get("devices", [])
        return {
            "system": STATE.get("system"),
            "gateways": STATE.get("gateways"),
            "wan": STATE.get("wan"),
            "devices_online": sum(1 for d in devs if d.get("online")),
            "devices_known": len(devs),
            "reserved_offline": [d for d in devs if d.get("type") == "static" and not d.get("online")],
            "updated": STATE.get("updated"),
        }

    @srv.tool("find_device", "Find devices by IP, MAC, hostname, description or manufacturer. "
              "Shows lease type (static = reserved), online state and ARP presence.",
              {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]})
    async def find_device(query: str):
        devs = await api.devices()
        hits = [d for d in devs if _match(d, query)]
        return hits or f"No device matches '{query}'."

    @srv.tool("list_devices", "List all known devices (DHCP leases + ARP). Optional filters.",
              {"type": "object", "properties": {
                  "online": {"type": "boolean", "description": "true = only online, false = only offline"},
                  "static_only": {"type": "boolean", "description": "only devices with a reserved address"}}})
    async def list_devices(online: bool | None = None, static_only: bool = False):
        devs = await api.devices()
        if online is not None:
            devs = [d for d in devs if bool(d.get("online")) == online]
        if static_only:
            devs = [d for d in devs if d.get("type") == "static"]
        return [{k: d.get(k) for k in ("ip", "mac", "hostname", "description", "type", "online",
                                        "manufacturer")} for d in devs]

    @srv.tool("reserve_address", "Give a device a fixed IPv4 address (Dnsmasq reservation) and apply it.",
              {"type": "object", "properties": {
                  "mac": {"type": "string"}, "ip": {"type": "string"},
                  "name": {"type": "string", "description": "hostname, letters/digits/-"},
                  "description": {"type": "string"}}, "required": ["mac", "ip", "name"]}, read_only=False)
    async def reserve_address(mac: str, ip: str, name: str, description: str = ""):
        if not OPT.get("allow_writes", True):
            raise OPNsenseError("Writes are disabled in the OPNpilot settings (allow_writes).")
        return await api.add_reservation(mac, ip, name, description)

    @srv.tool("remove_reservation", "Remove a fixed address. Pass the MAC or IP of the reserved device.",
              {"type": "object", "properties": {"device": {"type": "string"}}, "required": ["device"]},
              read_only=False)
    async def remove_reservation(device: str):
        if not OPT.get("allow_writes", True):
            raise OPNsenseError("Writes are disabled in the OPNpilot settings (allow_writes).")
        d = device.lower().strip()
        hits = [r for r in await api.reservations() if d in (r["mac"], r["ip"])]
        if len(hits) != 1:
            raise OPNsenseError(f"Expected exactly one reservation for '{device}', found {len(hits)}.")
        return await api.remove_reservation(hits[0]["uuid"])

    @srv.tool("api_get", "GET any OPNsense API endpoint, e.g. '/api/core/service/search' or "
              "'/api/firewall/filter/search_rule'. Returns the JSON as-is.",
              {"type": "object", "properties": {
                  "path": {"type": "string", "description": "API path starting with /api/"},
                  "params": {"type": "object", "description": "query parameters"}},
               "required": ["path"]})
    async def api_get(path: str, params: dict | None = None):
        return await api.get(path, params)

    @srv.tool("api_post", "POST to any OPNsense API endpoint to change configuration or run an action "
              "(e.g. '/api/core/service/restart/dhcpd', '/api/firewall/filter/apply'). "
              "Ask the user first for anything that can interrupt the internet connection.",
              {"type": "object", "properties": {
                  "path": {"type": "string"},
                  "body": {"type": "object", "description": "JSON body (default {})"}},
               "required": ["path"]}, read_only=False)
    async def api_post(path: str, body: dict | None = None):
        if not OPT.get("allow_writes", True):
            raise OPNsenseError("Writes are disabled in the OPNpilot settings (allow_writes).")
        return await api.post(path, body)

    return srv


# ----------------------------------------------------------------- web

def build_ingress_app(api: OPNsense, mcp: MCPServer, token: str) -> web.Application:
    @web.middleware
    async def only_ingress(request: web.Request, handler):
        if request.path != "/health" and not internal(request.remote):
            return web.Response(status=403, text="Only reachable through Home Assistant")
        return await handler(request)

    app = web.Application(middlewares=[only_ingress])

    async def index(_):
        return web.FileResponse(STATIC / "index.html")

    async def health(_):
        return web.Response(text="ok")

    async def state(_):
        return web.json_response(STATE)

    async def info(_):
        return web.json_response({
            "version": VERSION,
            "mcp_enabled": bool(OPT.get("mcp_enabled", True)),
            "mcp_path": f"/mcp/{token}",
            "mcp_port": 8098,
            "allow_writes": bool(OPT.get("allow_writes", True)),
            "configured": bool(OPT.get("api_key") and OPT.get("api_secret")),
            "opnsense_url": OPT.get("opnsense_url"),
            "theme": THEME_RESULT,
        })

    async def passthrough(request: web.Request):
        path = "/api/" + request.match_info["tail"]
        params = dict(request.query)
        try:
            if request.method == "GET":
                data = await api.get(path, params or None)
            else:
                if not OPT.get("allow_writes", True):
                    return web.json_response({"error": "writes disabled"}, status=403)
                body = None
                if request.can_read_body:
                    try:
                        body = await request.json()
                    except Exception:  # noqa: BLE001
                        body = None
                data = await api.post(path, body)
            return web.json_response(data if not isinstance(data, str) else {"text": data})
        except OPNsenseError as err:
            return web.json_response({"error": str(err)}, status=502)

    async def reservation_add(request: web.Request):
        if not OPT.get("allow_writes", True):
            return web.json_response({"error": "writes disabled"}, status=403)
        b = await request.json()
        try:
            res = await api.add_reservation(b["mac"], b["ip"], b["name"], b.get("description", ""))
            await poll_once(api)
            return web.json_response(res)
        except (OPNsenseError, KeyError) as err:
            return web.json_response({"error": str(err)}, status=400)

    async def reservation_del(request: web.Request):
        if not OPT.get("allow_writes", True):
            return web.json_response({"error": "writes disabled"}, status=403)
        try:
            res = await api.remove_reservation(request.match_info["uuid"])
            await poll_once(api)
            return web.json_response(res)
        except OPNsenseError as err:
            return web.json_response({"error": str(err)}, status=400)

    app.router.add_post("/reservation", reservation_add)
    app.router.add_post("/reservation/{uuid}/delete", reservation_del)
    app.router.add_get("/", index)
    app.router.add_get("/health", health)
    app.router.add_get("/state", state)
    app.router.add_get("/info", info)
    app.router.add_route("*", "/mcp", mcp.handle)
    app.router.add_route("*", "/api/{tail:.*}", passthrough)
    return app


def build_mcp_app(mcp: MCPServer, token: str) -> web.Application:
    app = web.Application()
    app.router.add_route("*", f"/mcp/{token}", mcp.handle)

    async def nope(_):
        return web.Response(status=404)
    app.router.add_route("*", "/{tail:.*}", nope)
    return app


async def main() -> None:
    url, key, secret = OPT.get("opnsense_url", ""), OPT.get("api_key", ""), OPT.get("api_secret", "")
    api = OPNsense(url, key, secret, bool(OPT.get("verify_ssl", False)))
    token = mcp_token()
    mcp = build_mcp(api)
    if OPT.get("install_theme", False):
        THEME_RESULT.update(theme.install(VERSION))

    runners = []
    r = web.AppRunner(build_ingress_app(api, mcp, token), access_log=None)
    await r.setup()
    await web.TCPSite(r, "0.0.0.0", 8099).start()
    runners.append(r)
    if OPT.get("mcp_enabled", True):
        r2 = web.AppRunner(build_mcp_app(mcp, token), access_log=None)
        await r2.setup()
        await web.TCPSite(r2, "0.0.0.0", 8098).start()
        runners.append(r2)
        log.info("MCP endpoint listening on port 8098 (secret path, see the OPNpilot panel)")

    if not (key and secret):
        STATE.update({"ok": False, "error": "Fill in api_key and api_secret in the add-on configuration."})
        log.warning("No API key configured yet.")
        while True:
            await asyncio.sleep(3600)

    bridge = None
    if OPT.get("mqtt_enabled", True):
        m = await supervisor_mqtt()
        if m:
            bridge = MQTTBridge(m["host"], int(m["port"]), m.get("username"), m.get("password"))
            bridge.start()
            log.info("Publishing sensors through MQTT (%s:%s)", m["host"], m["port"])
        else:
            log.warning("No MQTT broker found; sensors are disabled.")
    try:
        await poller(api, bridge)
    finally:
        if bridge:
            bridge.stop()
        await api.close()
        for r in runners:
            await r.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
