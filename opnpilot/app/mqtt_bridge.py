"""Publishes OPNsense state to Home Assistant through MQTT discovery."""
from __future__ import annotations

import json
import logging
import re

import paho.mqtt.client as mqtt

log = logging.getLogger("opnpilot.mqtt")

PREFIX = "homeassistant"
BASE = "opnpilot"


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_") or "x"


class MQTTBridge:
    def __init__(self, host: str, port: int, username: str | None, password: str | None):
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="opnpilot")
        if username:
            self.client.username_pw_set(username, password)
        self.client.will_set(f"{BASE}/status", "offline", retain=True)
        self.client.on_connect = self._on_connect
        self.host, self.port = host, port
        self._announced: set[str] = set()
        self.device: dict = {"identifiers": ["opnpilot"], "name": "OPNsense (OPNpilot)",
                             "manufacturer": "OPNpilot", "model": "OPNsense"}

    def start(self) -> None:
        self.client.connect_async(self.host, self.port, keepalive=60)
        self.client.loop_start()

    def stop(self) -> None:
        try:
            self.client.publish(f"{BASE}/status", "offline", retain=True)
            self.client.loop_stop()
            self.client.disconnect()
        except Exception:  # noqa: BLE001
            pass

    def _on_connect(self, client, userdata, flags, reason, props=None):
        log.info("MQTT connected (%s)", reason)
        self._announced.clear()  # re-announce after reconnect / HA restart
        client.publish(f"{BASE}/status", "online", retain=True)

    def _announce(self, component: str, key: str, name: str, **extra) -> str:
        state_topic = f"{BASE}/{component}/{key}/state"
        if key in self._announced:
            return state_topic
        cfg = {
            "name": name,
            "unique_id": f"opnpilot_{key}",
            "default_entity_id": f"{component}.opnsense_{key}",
            "state_topic": state_topic,
            "availability_topic": f"{BASE}/status",
            "device": self.device,
            **extra,
        }
        self.client.publish(f"{PREFIX}/{component}/opnpilot/{key}/config", json.dumps(cfg), retain=True)
        self._announced.add(key)
        return state_topic

    def _pub(self, component: str, key: str, name: str, value, **extra) -> None:
        topic = self._announce(component, key, name, **extra)
        if isinstance(value, bool) and component == "binary_sensor":
            value = "ON" if value else "OFF"
        self.client.publish(topic, "" if value is None else str(value), retain=True)

    def publish(self, state: dict) -> None:
        if not self.client.is_connected():
            return
        sysi = state.get("system", {})
        if sysi.get("version"):
            self.device["sw_version"] = sysi["version"]
        self._pub("sensor", "version", "Version", sysi.get("version"), icon="mdi:information-outline",
                  entity_category="diagnostic")
        self._pub("sensor", "uptime", "Uptime", sysi.get("uptime"), icon="mdi:timer-outline",
                  entity_category="diagnostic")
        self._pub("sensor", "load_1m", "Load (1 min)", sysi.get("load_1m"), state_class="measurement",
                  icon="mdi:gauge")
        self._pub("sensor", "memory_used", "Memory used", sysi.get("memory_used_pct"),
                  unit_of_measurement="%", state_class="measurement", icon="mdi:memory")
        self._pub("binary_sensor", "update_available", "Update available", sysi.get("update_available"),
                  device_class="update")
        self._pub("sensor", "updates_pending", "Pending updates", sysi.get("updates_pending"),
                  icon="mdi:package-up", state_class="measurement")
        self._pub("binary_sensor", "needs_reboot", "Reboot required", sysi.get("needs_reboot"),
                  device_class="problem")

        for gw in state.get("gateways", []):
            key = "gateway_" + slug(gw["name"])
            self._pub("binary_sensor", key, f"Gateway {gw['name']}", gw.get("online"),
                      device_class="connectivity")

        wan = state.get("wan") or {}
        self._pub("sensor", "wan_download", "Internet download", wan.get("download_mbps"),
                  unit_of_measurement="Mbit/s", state_class="measurement", icon="mdi:download-network")
        self._pub("sensor", "wan_upload", "Internet upload", wan.get("upload_mbps"),
                  unit_of_measurement="Mbit/s", state_class="measurement", icon="mdi:upload-network")
        self._pub("binary_sensor", "internet", "Internet",
                  any(g.get("online") for g in state.get("gateways", [])) if state.get("gateways") else None,
                  device_class="connectivity")

        devs = state.get("devices", [])
        self._pub("sensor", "devices_online", "Devices online", sum(1 for d in devs if d.get("online")),
                  icon="mdi:devices", state_class="measurement")
        self._pub("sensor", "dhcp_leases", "DHCP leases", sum(1 for d in devs if d.get("source") != "arp"),
                  icon="mdi:ip-network", state_class="measurement")
        offline_static = [d for d in devs if d.get("type") == "static" and not d.get("online")]
        self._pub("sensor", "reserved_offline", "Reserved devices offline", len(offline_static),
                  icon="mdi:lan-disconnect", state_class="measurement",
                  json_attributes_topic=f"{BASE}/attr/reserved_offline")
        self.client.publish(f"{BASE}/attr/reserved_offline", json.dumps({
            "devices": [f"{d.get('description') or d.get('hostname') or d['mac']} ({d['ip']})"
                        for d in offline_static]}), retain=True)
