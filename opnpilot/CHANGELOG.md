## 0.1.0
- First version: router panel, MQTT sensors (internet, gateways, speed, devices, memory, load, updates), device list (DHCP + ARP), API pass-through and an MCP connector for AI assistants.

## 0.1.1
- The API pass-through and MCP endpoint on the ingress port now also accept other apps on the internal Home Assistant network (e.g. an MCP server add-on).

## 0.2.0
- New router panel design: attention bar (updates, reboot, reserved devices offline), live internet graph for the last hour, connections, device page with filters and details.
- Optional "Install theme": an OPNpilot theme for all of Home Assistant (dark and light).
- Device online/offline history (events) kept while the add-on runs.

## 0.2.1
- Fix: confirmation dialog no longer shows on page load.

## 0.3.0
- New Firewall page: your own rules and aliases, switch them on/off (applied directly, with confirmation).
- New Services page: status of all OPNsense services, start/stop/restart with confirmation.

## 0.4.0
- Dnsmasq support (the default DHCP server since OPNsense 25.7): leases and fixed addresses.
- Give a device a fixed address or remove it, from the device page and through the AI connector (reserve_address / remove_reservation).
- ISC DHCP and Kea remain supported as a fallback for reading leases.
