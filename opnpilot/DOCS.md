# OPNpilot

OPNsense in Home Assistant: a router panel in the sidebar, sensors through MQTT and an AI (MCP) connector.

## Setup
1. In OPNsense create a user for OPNpilot (System > Access > Users) and give it the privileges you want
   (for full control: the "GUI - All pages" privilege). Under **API keys** click **+** - a file `apikey.txt` downloads.
2. In this add-on's **Configuration** fill in the OPNsense URL and paste `key` and `secret` from that file.
3. Start the add-on and open **OPNpilot** in the sidebar.

Sensors appear under the device **OPNsense (OPNpilot)** when the Mosquitto broker add-on is running.

## AI connector (MCP)
The add-on serves an MCP endpoint on port 8098 under a secret path (shown in the panel). It is not exposed
to the internet by itself. To use it from a cloud AI assistant, route a tunnel hostname (for example with the
Cloudflared add-on) to `http://<add-on hostname>:8098` and add `https://<tunnel host>/mcp/<secret>` as a custom
connector. Anyone with that URL can control your router, so keep it secret. Turn off **Allow changes** for
read-only access.

## Security
- No ports are opened. The panel is only reachable through Home Assistant (ingress).
- API key and secret stay in the add-on configuration; they are never written to logs.
