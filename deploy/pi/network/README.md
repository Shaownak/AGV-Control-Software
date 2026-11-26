# AGV network (wired + Wi-Fi failover)

Each AGV keeps **both** links connected; Linux routing picks the one that carries traffic:

| Link | Interface | Route metric | Role |
|---|---|---|---|
| Wired | `eth0` | 100 | preferred while the cable is plugged |
| Wi-Fi | `wlan0` | 600 | takes over when the cable is down (and back when it returns) |

Zenoh (fleet API and `rmw_zenoh`) listens on every interface and reconnects by itself, so the PC link and the
AGV-to-AGV link follow the route change without a restart. The agent (`agv_agent/link.py`) reports the active link
(type, IP, Wi-Fi signal) in `AgvStatus.link`, logs an event on every failover and raises `NETWORK-WEAK` when Wi-Fi
carries traffic with a signal below `network_weak_dbm` (-75 dBm).

Setup (part of the Pi setup script, P4.3):

```bash
sudo cp agv-wired.nmconnection.example /etc/NetworkManager/system-connections/agv-wired.nmconnection
sudo cp agv-wifi.nmconnection.example  /etc/NetworkManager/system-connections/agv-wifi.nmconnection   # edit SSID/PSK
sudo chmod 600 /etc/NetworkManager/system-connections/agv-*.nmconnection
sudo nmcli connection reload
```

Requirements on the site network: multicast (UDP 224.0.0.224:7446) between AGVs and the PC for Zenoh scouting, or
fixed peer endpoints in `agv_bringup/config/rmw_zenoh_peer.json5` and the agent's `zenoh_connect`.
TODO(site): SSID, addressing plan, and whether the Wi-Fi infrastructure passes multicast.
