"""Small async client for the OPNsense REST API."""
from __future__ import annotations

import asyncio
import logging
import ssl
import time
from typing import Any

import aiohttp

log = logging.getLogger("opnpilot.opnsense")


class OPNsenseError(Exception):
    pass


class OPNsense:
    def __init__(self, url: str, key: str, secret: str, verify_ssl: bool = False):
        self.url = url.rstrip("/")
        self._auth = aiohttp.BasicAuth(key, secret)
        if verify_ssl:
            self._ssl: Any = None
        else:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            self._ssl = ctx
        self._session: aiohttp.ClientSession | None = None

    async def _sess(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                auth=self._auth, timeout=aiohttp.ClientTimeout(total=30)
            )
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    @staticmethod
    def _path(path: str) -> str:
        path = "/" + path.lstrip("/")
        if not path.startswith("/api/"):
            path = "/api" + path
        return path

    async def request(self, method: str, path: str, params: dict | None = None,
                      body: Any = None) -> Any:
        sess = await self._sess()
        url = self.url + self._path(path)
        kwargs: dict[str, Any] = {"ssl": self._ssl, "params": params}
        if method.upper() != "GET":
            # OPNsense expects a JSON body on POST, even if empty.
            kwargs["json"] = body if body is not None else {}
        try:
            async with sess.request(method.upper(), url, **kwargs) as resp:
                text = await resp.text()
                if resp.status == 401:
                    raise OPNsenseError("OPNsense refused the API key (401). Check key/secret.")
                if resp.status == 403:
                    raise OPNsenseError(f"No permission for {path} (403). Give the API user more privileges.")
                if resp.status >= 400:
                    raise OPNsenseError(f"{method} {path} -> HTTP {resp.status}: {text[:300]}")
                try:
                    return await resp.json(content_type=None)
                except Exception:
                    return text
        except aiohttp.ClientError as err:
            raise OPNsenseError(f"Cannot reach OPNsense at {self.url}: {err}") from err
        except asyncio.TimeoutError as err:
            raise OPNsenseError(f"Timeout talking to OPNsense ({path})") from err

    async def get(self, path: str, params: dict | None = None) -> Any:
        return await self.request("GET", path, params=params)

    async def post(self, path: str, body: Any = None) -> Any:
        return await self.request("POST", path, body=body)

    # ---------- higher level helpers ----------

    async def _safe(self, coro, default=None):
        try:
            return await coro
        except Exception as err:  # noqa: BLE001
            log.debug("ignored: %s", err)
            return default

    async def reservations(self) -> list[dict]:
        """Fixed addresses (Dnsmasq hosts with a MAC)."""
        res = await self._safe(self.get("/api/dnsmasq/settings/search_host", {"rowCount": -1}), {})
        out = []
        for r in (res or {}).get("rows", []) if isinstance(res, dict) else []:
            mac = (r.get("hwaddr") or "").lower().split(",")[0].strip()
            ip = (r.get("ip") or "").split(",")[0].strip()
            if not ip:
                continue
            out.append({"uuid": r.get("uuid"), "mac": mac, "ip": ip, "hostname": r.get("host") or "",
                        "description": r.get("descr") or ""})
        return out

    async def leases(self) -> list[dict]:
        """DHCPv4 leases from Dnsmasq, with ISC DHCP / Kea as fallback, normalised."""
        out: list[dict] = []
        dm = await self._safe(self.get("/api/dnsmasq/leases/search", {"rowCount": -1}))
        for r in (dm or {}).get("rows", []) if isinstance(dm, dict) else []:
            if ":" in str(r.get("address", "")):
                continue  # IPv6 leases are not shown in the device list
            out.append({
                "ip": r.get("address"), "mac": (r.get("hwaddr") or "").lower(),
                "hostname": r.get("hostname") if r.get("hostname") not in (None, "*") else "",
                "description": "", "type": "static" if r.get("lease_type") == "static" else "dynamic",
                "lease_state": "active", "online": None, "manufacturer": r.get("mac_info") or "",
                "interface": r.get("if_descr") or "", "source": "dnsmasq",
            })
        if not out:
            isc = await self._safe(self.get("/api/dhcpv4/leases/search_lease", {"rowCount": -1}))
            for r in (isc or {}).get("rows", []) if isinstance(isc, dict) else []:
                out.append({
                    "ip": r.get("address"), "mac": (r.get("mac") or "").lower(),
                    "hostname": r.get("hostname") or "", "description": r.get("descr") or "",
                    "type": r.get("type") or "", "lease_state": r.get("state") or "",
                    "online": (r.get("status") == "online") if r.get("status") else None,
                    "manufacturer": r.get("man") or "", "interface": r.get("if_descr") or r.get("if") or "",
                    "source": "isc",
                })
        if not out:
            kea = await self._safe(self.get("/api/kea/leases4/search", {"rowCount": -1}))
            for r in (kea or {}).get("rows", []) if isinstance(kea, dict) else []:
                out.append({
                    "ip": r.get("address"), "mac": (r.get("hwaddr") or "").lower(),
                    "hostname": r.get("hostname") or "", "description": r.get("descr") or "",
                    "type": "dynamic", "lease_state": r.get("state") or "", "online": None,
                    "manufacturer": r.get("man") or "", "interface": r.get("if_descr") or "", "source": "kea",
                })
        return out

    async def add_reservation(self, mac: str, ip: str, name: str, description: str = "") -> dict:
        res = await self.post("/api/dnsmasq/settings/add_host",
                              {"host": {"host": name, "ip": ip, "hwaddr": mac.lower(), "descr": description}})
        if not isinstance(res, dict) or res.get("result") != "saved":
            raise OPNsenseError(f"OPNsense did not save the reservation: {res}")
        await self.post("/api/dnsmasq/service/reconfigure")
        return res

    async def remove_reservation(self, uuid: str) -> dict:
        res = await self.post(f"/api/dnsmasq/settings/del_host/{uuid}")
        await self.post("/api/dnsmasq/service/reconfigure")
        return res

    async def arp(self) -> list[dict]:
        res = await self._safe(self.get("/api/diagnostics/interface/search_arp", {"rowCount": -1}))
        if not isinstance(res, dict):
            res = await self._safe(self.get("/api/diagnostics/interface/getArp"), [])
            rows = res if isinstance(res, list) else []
        else:
            rows = res.get("rows", [])
        return [{
            "ip": r.get("ip"),
            "mac": (r.get("mac") or "").lower(),
            "hostname": r.get("hostname") or "",
            "manufacturer": r.get("manufacturer") or "",
            "interface": r.get("intf_description") or r.get("intf") or "",
            "expired": bool(r.get("expired")),
        } for r in rows]

    async def devices(self) -> list[dict]:
        """Leases merged with the ARP table: one entry per device, with online flag."""
        leases, arp, resv = await asyncio.gather(self.leases(), self.arp(), self.reservations())
        arp_by_mac = {a["mac"]: a for a in arp if a["mac"] and not a["expired"]}
        resv_by_mac = {r["mac"]: r for r in resv if r["mac"]}
        seen: set[str] = set()
        out = []
        for l in leases:
            a = arp_by_mac.get(l["mac"])
            online = l["online"] if l["online"] is not None else bool(a)
            if a and not online:
                online = True
            r = resv_by_mac.get(l["mac"])
            extra = {}
            if r:
                extra = {"type": "static", "reservation": r["uuid"],
                         "description": l.get("description") or r["description"],
                         "hostname": l.get("hostname") or r["hostname"]}
            out.append({**l, **extra, "online": online, "in_arp": bool(a)})
            seen.add(l["mac"])
        for r in resv:
            if r["mac"] in seen:
                continue
            a = arp_by_mac.get(r["mac"])
            out.append({"ip": r["ip"], "mac": r["mac"], "hostname": r["hostname"], "description": r["description"],
                        "type": "static", "reservation": r["uuid"], "lease_state": "", "online": bool(a),
                        "in_arp": bool(a), "manufacturer": a["manufacturer"] if a else "",
                        "interface": a["interface"] if a else "", "source": "reservation"})
            seen.add(r["mac"])
        for a in arp_by_mac.values():
            if a["mac"] in seen:
                continue
            out.append({
                "ip": a["ip"], "mac": a["mac"], "hostname": a["hostname"],
                "description": "", "type": "no-lease", "lease_state": "",
                "online": True, "in_arp": True, "manufacturer": a["manufacturer"],
                "interface": a["interface"], "source": "arp",
            })
        out.sort(key=lambda d: tuple(int(p) if p.isdigit() else 0 for p in (d["ip"] or "0").split(".")))
        return out

    async def gateways(self) -> list[dict]:
        res = await self._safe(self.get("/api/routes/gateway/status"), {})
        items = res.get("items", []) if isinstance(res, dict) else []
        return [{
            "name": g.get("name"),
            "address": g.get("address"),
            "status": g.get("status_translated") or g.get("status"),
            "online": (g.get("status") in ("none", "online")) or (g.get("status_translated") == "Online"),
            "loss": g.get("loss"),
            "delay": g.get("delay"),
        } for g in items]

    async def system(self) -> dict:
        info, res, tm, fw = await asyncio.gather(
            self._safe(self.get("/api/diagnostics/system/system_information"), {}),
            self._safe(self.get("/api/diagnostics/system/system_resources"), {}),
            self._safe(self.get("/api/diagnostics/system/system_time"), {}),
            self._safe(self.get("/api/core/firmware/status"), {}),
        )
        mem = (res or {}).get("memory", {}) if isinstance(res, dict) else {}
        try:
            mem_pct = round(float(mem.get("used")) / float(mem.get("total")) * 100, 1)
        except Exception:  # noqa: BLE001
            mem_pct = None
        load = None
        try:
            load = float(str((tm or {}).get("loadavg", "")).split(",")[0])
        except Exception:  # noqa: BLE001
            pass
        fw = fw if isinstance(fw, dict) else {}
        pending = len(fw.get("new_packages") or []) + len(fw.get("upgrade_packages") or []) \
            + len(fw.get("reinstall_packages") or [])
        versions = (info or {}).get("versions", []) if isinstance(info, dict) else []
        return {
            "hostname": (info or {}).get("name") if isinstance(info, dict) else None,
            "version": versions[0] if versions else None,
            "versions": versions,
            "uptime": (tm or {}).get("uptime") if isinstance(tm, dict) else None,
            "boottime": (tm or {}).get("boottime") if isinstance(tm, dict) else None,
            "load_1m": load,
            "memory_used_pct": mem_pct,
            "updates_pending": pending,
            "update_available": bool(pending) or fw.get("status") == "update" or bool(fw.get("upgrade_major_version")),
            "major_upgrade": fw.get("upgrade_major_version") or None,
            "needs_reboot": str(fw.get("needs_reboot", "0")) == "1",
            "firmware_last_check": fw.get("last_check"),
        }

    async def traffic(self) -> dict:
        res = await self._safe(self.get("/api/diagnostics/traffic/interface"), {})
        ifs = (res or {}).get("interfaces", {}) if isinstance(res, dict) else {}
        out = {}
        for key, i in ifs.items():
            try:
                out[key] = {
                    "name": i.get("name"),
                    "device": i.get("device"),
                    "rx": int(i.get("bytes received", 0)),
                    "tx": int(i.get("bytes transmitted", 0)),
                }
            except (TypeError, ValueError):
                continue
        return {"time": (res or {}).get("time", time.time()) if isinstance(res, dict) else time.time(),
                "interfaces": out}
