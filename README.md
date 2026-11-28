# OPNpilot

**OPNsense in Home Assistant** - a router panel in the sidebar, sensors through MQTT and an AI (MCP) connector, in one add-on.

- Router panel: internet status, live speed, all devices (DHCP + ARP) with online/offline, reserved addresses, updates.
- Sensors (MQTT discovery): internet, gateways, download/upload, devices online, memory, load, updates, reboot required.
- AI connector: an MCP endpoint so an AI assistant can look things up and manage OPNsense for you.
- API pass-through: any OPNsense API endpoint through Home Assistant ingress, no open ports.

## Install
Settings > Add-ons > Add-on store > ⋮ > Repositories > add `https://github.com/fcnevland/opnpilot`, then install **OPNpilot**.
See [DOCS.md](opnpilot/DOCS.md) for setup.

---

**NL** - OPNpilot brengt OPNsense in Home Assistant: een routerpagina in de zijbalk, sensoren via MQTT en een
AI-koppeling (MCP). Toevoegen via Instellingen > Add-ons > Add-on-winkel > ⋮ > Repositories >
`https://github.com/fcnevland/opnpilot`.

This repository contains no passwords or keys; you enter those in Home Assistant.
