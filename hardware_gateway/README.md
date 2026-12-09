# Alan Hardware Gateway V1.0 — candidate
RDK-native service; no Mac SSH tunnel required during normal use. Existing digua-yolo and ESP firmware are unchanged.

## One-time install (RDK, Ubuntu 22.04)
Verify board IP, back up current configuration, check available disk and RAM.
Run on RDK (not Mac):
    sudo apt install python3-venv mosquitto mosquitto-clients openssl avahi-daemon
    sudo bash hardware_gateway/install.sh YOUR_RDK_IPV4
Use a trusted LAN, no router port forwarding. The installer does not edit the stock broker or existing vision services, but apt may start the stock Mosquitto service. Dedicated broker local port 18883 and TLS LAN port 8883. Web UI / WSS on 8780. OSC UDP 9000 loopback by default.
Transfer /etc/alan-gateway/alan-ca.crt securely to clients, verify its fingerprint in person and trust the CA on each client. Never copy the CA private key. Browse https://YOUR_RDK_IPV4:8780 (or the actual hostname.local if mDNS works), enter web_token from local config. IP changes require certificate renewal for IP access; reserve DHCP address or use hostname.local. Leaf certificate expires in one year. Do not disable TLS verification.
systemctl status alan-gateway alan-mqtt
journalctl -u alan-gateway -u alan-mqtt -n 100 --no-pager

## MQTT device pairing
Choose unique device ID (ASCII letters, digits, underscore, hyphen; no reserved rdk-/osc- prefixes or gateway).
    sudo mosquitto_passwd /etc/alan-mqtt/passwords esp32-demo
    sudo systemctl restart alan-mqtt
ESP32 uses MQTTS port 8883, user esp32-demo and the chosen password, verifies alan-ca.crt and hostname/IP. A device must send heartbeat at least every 5 seconds and subscribe to its own command topics. Use NTP for command expiry. Existing firmware is NOT yet adapted.
Topics:
- alan/v1/device/esp32-demo/telemetry/heartbeat JSON {"value":1}
- alan/v1/device/esp32-demo/telemetry/light JSON {"value":0.55}
- alan/v1/device/esp32-demo/command/brightness JSON {"request_id":"...","value":0.4,"sent_at":...,"ttl_ms":1000}
- alan/v1/device/esp32-demo/ack/brightness JSON {"request_id":"...","status":"applied"}
- alan/v1/signal/rdk-x5/people is gateway-produced aggregate signal (gateway ACL currently does not grant third-party read; add explicit read-only observer ACL if required).
Firmware MUST validate allowlisted commands and ranges, deduplicate request_id, reject stale commands, implement safe outputs on link loss, and acknowledge only after applying. QoS1 does not guarantee execution. Never use this demo for safety-critical loads.

## Mapping
Edit /etc/alan-gateway/config.json locally as admin and restart alan-gateway. Empty commands/mappings by default (safe read-only).
Example commands: {"esp32-demo":{"brightness":[0,1]}}
Example mappings: [{"source":"rdk-x5/people","transport":"rdk","input":[0,4],"target":"esp32-demo/brightness","output":[0,1]}]
Input clips to range; target must be authorized and recently seen. Rule evaluates only on live signals, max 10 commands/s per target. UI shows rules; visual editing and persistent scene library are future work.
RDK reads /interaction over 127.0.0.1:8080, only aggregate people/hands if active and fresh. The gateway does not start/change inference modes. No camera frames or identity data forwarded.
OSC: set osc_bind to the explicit trusted RDK LAN IPv4 and osc_allowed_ips to explicit trusted sender IPs; UDP has no authentication, only use on isolated LAN, do not map untrusted inputs to physical commands. Send /alan/in/td/knob float; output targets configured e.g. [{"host":"MAC_LAN_IP","port":9001}]. Gateway sends /alan/out/DEVICE/SIGNAL. TouchDesigner OSC In CHOP on 9001; OSC Out CHOP sends to RDK UDP 9000.
Browser connects WSS /ws, sends web_token as first text frame, receives ready and snapshots, may send {"type":"command","device":"esp32-demo","signal":"brightness","value":0.5}.
Discovery: Avahi advertises gateway; MQTT devices discovered by live telemetry, not automatic password provisioning. Manually browse IP if mDNS unavailable. Web connection currently manual reconnect, not automatic.
## Checks
    cd hardware_gateway
    python3 -m unittest -v test_bus
    python3 -m py_compile bus.py gateway.py
    bash -n install.sh
Real broker, OSC, iPhone certificate, boot/reboot, resource impact, and ESP firmware verification still required. The browser shows broker availability and source freshness separately; acknowledgements are device-reported, not independently measured.
## Disable/rollback
    sudo systemctl disable --now alan-gateway alan-mqtt
Remove the optional /etc/avahi/services/alan-gateway.service advertisement if no longer used. Existing vision/ESP services untouched. Preserve config and CA securely; initial installer refuses overwrite, do not blindly remove existing directories. No public exposure or remote deployment without separate security review.

## V1.4 deployment guard
Initial installation now verifies that the selected RFC1918/link-local IPv4 actually belongs to RDK, binds both TLS listeners to that address, validates local CA HTTPS and MQTT TLS handshakes, and rolls back only new managed files/units on ordinary failures. It does not change firewall or Network Manager. The placeholder in deployment/mosquitto.conf is rendered by install.sh; do not copy it directly. An interrupted power loss/SIGKILL may require manual inspection; a newly created service account is intentionally retained. Existing installs must migrate web_bind and broker listener explicitly; an IP change requires a reviewed rebind and matching certificate, not a firewall change. TLS handshake is not MQTT authentication/actuation acceptance. Dependencies must be preinstalled from trusted sources; installer does not apt-install or start the stock broker. No remote root mechanism is enabled.

## Root-local administrator candidate (not a remote privilege grant)
Fresh installations create root-owned, hash-verified code releases in /opt/alan-gateway/releases and a current symlink; the dedicated Gateway user cannot modify them. The fixed systemd recovery unit restores the old pointer after an interrupted activation. Root-local admin.py supports status, start/stop/restart of only alan-gateway.service and alan-mqtt.service, local staging of reviewed root-owned code, activate and explicit rollback. It accepts no shell strings, arbitrary unit names, remote URLs or package installs. No sudoers entry, network listener or Bridge permission change is installed. Broker package upgrades, dependency changes and systemd unit changes still require separate trusted local review. Use a root-owned staging directory containing only the four fixed code files and run /usr/bin/python3 -I /opt/alan-gateway/admin.py stage /root/REVIEWED_DIRECTORY, then activate with the printed digest. Rollback: /usr/bin/python3 -I /opt/alan-gateway/admin.py rollback. This is a root-local approval boundary, not a signed remote system-level OTA. Unit tests use temp directories and mocked restarts, not a live root service. No existing installation is migrated automatically.

## AlanHarp / Alan3D / TouchDesigner integration candidate
The reusable browser client is integrations/gateway-client.mjs. It accepts an explicit WSS endpoint and in-memory token; reconnect is bounded and authentication failure stops retrying. Same-origin access remains the default. To permit a separately hosted Alan app, the local administrator must explicitly set allowed_origins to the exact HTTPS origin (scheme + host + optional port, no path, wildcard or credentials). Leave it empty until the origin has been reviewed. This grants that origin the existing authenticated bus capabilities; token possession remains required. Browser local-network restrictions and certificate trust may prevent public-hosted pages from accessing a LAN gateway; do not disable TLS or forward ports. Use the same-origin Gateway UI as fallback. For TouchDesigner, keep OSC on loopback unless a private interface and explicit sender IPs are reviewed locally. See integrations/README.md. No AlanHarp/Alan3D repository was modified in this increment.

## Control Center V2.1 beginner UI and stable local name
Use https://alan-rdk.local:8780/ if the device hostname is alan-rdk, Avahi/mDNS is reachable, and the iPhone trusts the original CA. Safari Add to Home Screen provides a convenient shortcut, not a native app or offline cache. The redesigned page includes onboarding, genuine host metrics, online/empty states, range-checked controls, stale snapshot clearing and in-memory token only. No root/OTA control is exposed.
Optional web-only roaming: after deploying updated code, a local administrator may set "web_interfaces": ["wlan0","ap0"] in /etc/alan-gateway/config.json and restart alan-gateway. Only these two named interfaces are accepted; private IPv4 addresses are read every 2 seconds and HTTPS listeners added/removed without changing network settings or using wildcard listeners. Existing web_bind remains the default if the list is empty. Use the DNS certificate name on either interface; the AP numeric IP is NOT covered by older leaf certificates. Do not bypass TLS warnings. The MQTT listener and root-local admin health check still use the original configured IP; a DHCP change can leave broker unavailable or admin activation health failing. No MQTT rebind, Tailscale, certificate reissue, or network modifications in this update. Real AP/STA roaming and iOS mDNS behavior still need device testing.

## V2.2 browser pairing and authorization
An owner signs in using the existing web token, then unlocks admin mode with a separate random secret provisioned locally (only its SHA-256 digest is stored in /etc/alan-gateway/admin-token.sha256, root:alan-gateway 0640). Admin elevation lasts five minutes; generate a single-use 8-digit code (3 minutes, five guesses), cancel it, revoke other browser sessions or change the guest status setting. Guest mode returns only gateway reachability and optionally broker availability; no private diagnostics or controls. Remember-device uses host-only Secure HttpOnly SameSite=Strict cookies and hashed server-side sessions, seven days or eight hours without remember. Persistent SQLite requires StateDirectory=alan-gateway-auth in the systemd service (existing installs need a locally approved drop-in); otherwise sessions and guest setting are memory-only. Sessions are scoped to the browser hostname, not shared between IP and mDNS URLs. Admin elevation and outstanding codes are always memory-only. Existing WSS token clients still work, with no administrator API privileges. Revoking browser sessions does not revoke the legacy token. No arbitrary system config writes, network changes, root execution, or QR generation; the one-time code is the pairing method. Actual browser, reboot and hardware tests remain separate from CI.

## V2.3 guest-first dashboard and direct administrator sign-in
Default guest overview is served by /api/overview, with an explicit projection of memory/disk usage, uptime, temperatures, broker and vision-source status and aggregate device counts. No network interfaces, kernel details, device IDs, raw signals, commands, mappings, secrets or camera data are returned. The existing guest toggle blocks this endpoint for unauthenticated callers. Guests never gain WebSocket command access. Direct admin-login uses the independent administrator key, not the ordinary web token, and creates a role-bearing session with existing expiry (7 days remembered / 8 hours otherwise). SQLite preserves the V2.2 sessions table unchanged; a separate admin table records direct administrator authorization, bound to the current admin-key hash. Direct admin sessions survive service restart when persistent state is enabled; changing the key invalidates that administrator authorization. Old five-minute elevation remains for ordinary operators; direct admin sessions can be downgraded or logged out. The longer remembered admin authorization is limited to web policy settings, pairing and browser-session revocation; no root or system configuration capability is added. Use private devices only. The original token remains an operator credential and legacy WSS SDK authentication is unchanged. QR and AP/STA changes are out of scope.
