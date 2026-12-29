# Network setup: PC ↔ Raspberry Pi 5 lab link (Task 0.1)

Last updated: 2026-11-29 (UTC).

## Topology

```
   Internet
      │
      │  Wi-Fi (phone hotspot / home Wi-Fi; changes over time, DHCP)
      ▼
 ┌──────────────────────────── PC (Windows 11, "Baraa_Omen") ───────────────────┐
 │  Wi-Fi adapter "Wi-Fi"           : DHCP, default route, PC internet           │
 │  Ethernet adapter "Ethernet"     : 192.168.50.1/24   lab link (static, no GW) │
 │   (Realtek GbE, ifIndex 20)        192.168.137.1/24  Windows ICS (NAT → Wi-Fi) │
 └───────────────────────────────────────┬──────────────────────────────────────┘
                                         │ direct Ethernet cable
 ┌───────────────────────────────────────┴──── Raspberry Pi 5 ("raspberrypi") ──┐
 │  eth0 (NM profile "pc-link")     : 192.168.50.10/24   lab link (MQTT, SSH)    │
 │                                    192.168.137.10/24  internet via PC ICS     │
 │                                    default GW + DNS = 192.168.137.1           │
 │                                    IPv6 link-local fe80::2ecf:67ff:fe26:6e30  │
 │  wlan0                           : not used for internet (no reachable SSID)  │
 │                                    Part 3: becomes hotspot 192.168.60.1/24    │
 └───────────────────────────────────────────────────────────────────────────────┘
```

| Item | Value |
|---|---|
| Lab subnet | 192.168.50.0/24 (no gateway on this subnet) |
| PC lab IP | 192.168.50.1 (adapter `Ethernet`) |
| Pi lab IP | 192.168.50.10 (`eth0`) |
| Pi internet path | eth0 → 192.168.137.1 (Windows ICS on the PC) → PC Wi-Fi |
| Pi OS | Debian 13 "trixie" (Raspberry Pi OS), aarch64, kernel 6.18.60+rpt-rpi-2712 after the 2026-11-29 full-upgrade (was 6.12.75) |
| Pi user | `baraa`. `sudo` asks for the password: the 2026-11-29 `raspberrypi-sys-mods` upgrade removed the old passwordless-sudo rule |
| SSH alias (lab IP) | `ssh coldpi` → baraa@192.168.50.10 |
| SSH alias (recovery) | `ssh coldpi-ll` → baraa@raspberrypi.local (IPv6 link-local over the same cable) |
| Pi timezone | UTC, NTP via systemd-timesyncd |

### Deviation from the original plan (decided by the project owner)

The original plan (Task 0.1) says the Pi gets internet from its **own Wi-Fi** and
the cable stays a pure lab link with no gateway. In practice the PC moves between
phone hotspots, so the Pi could not keep a stable Wi-Fi connection: the
configured SSID "MMM" disappeared in the middle of an `apt` run. The owner chose
to **share the PC's Wi-Fi to the Pi over the cable with Windows Internet Connection
Sharing (ICS)** instead.

Consequences:

* The lab addresses **192.168.50.1 / 192.168.50.10 are unchanged and still have no
  gateway**. All project services (MQTT broker, SSH alias `coldpi`) use only these.
* A second subnet, 192.168.137.0/24, exists on the same cable only for the Pi's
  outbound internet. The PC NATs it; nothing on the internet can reach the Pi.
* In Task 0.2 the Mosquitto listener binds to **192.168.50.10 and 127.0.0.1 only**.
  The firewall must allow MQTT only from 192.168.50.0/24, **not** 192.168.137.0/24.
* If the PC's internet is down, or ICS is off, the Pi has no internet. The lab link still works.
* Part 3 frees wlan0 for the ESP8266 hotspot without losing the Pi's internet. That's a side benefit.

## Why native Windows Python (not WSL2)

WSL2 is installed (Ubuntu, docker-desktop) in its default **NAT** networking mode
(no `%USERPROFILE%\.wslconfig`). In NAT mode WSL sits behind a virtual switch
(172.30.112.0/20) and cannot address the directly cabled 192.168.50.0/24 link
reliably. **Decision:** the PC code runs with native Windows Python (3.12 is
installed at `%LOCALAPPDATA%\Programs\Python\Python312`). If WSL is ever needed,
add to `%USERPROFILE%\.wslconfig`:

```ini
[wsl2]
networkingMode=mirrored
```

then run `wsl --shutdown`.

## Commands used

### PC (Windows, PowerShell **as Administrator**)

```powershell
# Static lab IP on the cabled adapter, no gateway, no DNS
New-NetIPAddress -InterfaceAlias "Ethernet" -IPAddress 192.168.50.1 -PrefixLength 24
Set-DnsClientServerAddress -InterfaceAlias "Ethernet" -ResetServerAddresses

# Let the Pi ping the PC (Windows blocks inbound ICMP by default). Lab subnet only.
New-NetFirewallRule -DisplayName "Coldchain lab: ICMPv4 echo in" -Direction Inbound `
  -Protocol ICMPv4 -IcmpType 8 -InterfaceAlias "Ethernet" -RemoteAddress 192.168.50.0/24 -Action Allow
```

ICS was enabled in the GUI: `ncpa.cpl` → right-click **Wi-Fi** → Properties →
**Sharing** → tick "Allow other network users to connect through this computer's
Internet connection" → Home networking connection: **Ethernet**. Windows then
sets 192.168.137.1/24 on `Ethernet` and runs a DHCP/DNS proxy there.

### PC (normal user): SSH key and aliases

```powershell
ssh-keygen -t ed25519 -f $env:USERPROFILE\.ssh\coldpi_ed25519 -N '""' -C "coldchain-pc-to-pi"
```

`%USERPROFILE%\.ssh\config`:

```
Host coldpi
    HostName 192.168.50.10
    User baraa
    IdentityFile ~/.ssh/coldpi_ed25519
    IdentitiesOnly yes
    ServerAliveInterval 30
    ConnectTimeout 10

Host coldpi-ll
    HostName raspberrypi.local
    User baraa
    IdentityFile ~/.ssh/coldpi_ed25519
    IdentitiesOnly yes
    ConnectTimeout 10
```

Windows OpenSSH refuses a config file that other accounts can access. The file
inherited access for a second local account (`barae bld`), so inheritance was
removed:

```powershell
icacls $env:USERPROFILE\.ssh\config /inheritance:r /grant:r "${env:USERNAME}:F" "SYSTEM:F" "Administrators:F"
```

Installing the public key on the Pi. **Pitfall:** piping from Windows PowerShell
5.1 adds a UTF-8 BOM, and sshd then ignores the key. Use Git Bash, or strip the BOM:

```bash
# from Git Bash on the PC
cat ~/.ssh/coldpi_ed25519.pub | ssh baraa@<pi-ip> \
  'mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys'
# if it was done from PowerShell, fix it on the Pi:
sed -i -e '1s/^\xEF\xBB\xBF//' -e 's/\r$//' ~/.ssh/authorized_keys
```

### Pi (over SSH)

Backup of the original NetworkManager profiles:
`~/coldchain/backup/nm-system-connections-<UTC timestamp>/` (`MMM.nmconnection`,
`pc-link.nmconnection`).

```bash
# eth0 lab link: static, IPv6 link-local kept for the recovery alias
sudo nmcli con mod pc-link \
  connection.interface-name eth0 connection.autoconnect yes connection.autoconnect-priority 100 \
  ipv4.method manual ipv4.addresses "192.168.50.10/24,192.168.137.10/24" \
  ipv4.gateway 192.168.137.1 ipv4.dns 192.168.137.1 ipv4.ignore-auto-dns yes ipv4.never-default no \
  ipv6.method link-local ipv6.addr-gen-mode eui64

# stop NetworkManager's auto-generated DHCP profile from competing for eth0
sudo nmcli con mod "Wired connection 1" connection.autoconnect no
sudo nmcli dev reapply eth0        # applies without dropping the SSH session

# time
sudo timedatectl set-timezone UTC
sudo timedatectl set-ntp true

# apt: the Pi has no IPv6 route and the ICS DNS proxy is occasionally flaky
printf 'Acquire::ForceIPv4 "true";\nAcquire::Retries "5";\n' | sudo tee /etc/apt/apt.conf.d/99coldchain-network
sudo apt-get update && sudo apt-get -y full-upgrade
```

## Verification (run these any time)

```powershell
# PC
ping -n 3 192.168.50.10
ssh coldpi "hostname; ip -4 -br addr show eth0; ip route; timedatectl | grep -E 'Time zone|synchronized|NTP'"
ssh coldpi "ping -c3 192.168.50.1; ping -c3 1.1.1.1"
ssh coldpi-ll "echo recovery path ok"
```

## Undo

### PC

```powershell
# (Administrator)
Remove-NetIPAddress -InterfaceAlias "Ethernet" -IPAddress 192.168.50.1 -Confirm:$false
Set-NetIPInterface -InterfaceAlias "Ethernet" -Dhcp Enabled
Remove-NetFirewallRule -DisplayName "Coldchain lab: ICMPv4 echo in"
# ICS: ncpa.cpl → Wi-Fi → Properties → Sharing → untick "Allow other network users…"
```

SSH: delete the `coldpi` / `coldpi-ll` blocks from `~/.ssh/config`, delete
`~/.ssh/coldpi_ed25519*`, and on the Pi remove the `coldchain-pc-to-pi` line from
`~/.ssh/authorized_keys`.

### Pi

```bash
sudo nmcli con mod pc-link ipv4.method auto ipv4.addresses "" ipv4.gateway "" ipv4.dns "" \
  ipv4.ignore-auto-dns no ipv4.never-default no ipv6.method auto ipv6.addr-gen-mode default \
  connection.autoconnect-priority 0
sudo nmcli con mod "Wired connection 1" connection.autoconnect yes
sudo nmcli con up pc-link
sudo timedatectl set-timezone Europe/London      # original value
sudo rm /etc/apt/apt.conf.d/99coldchain-network
# or restore the files from ~/coldchain/backup/nm-system-connections-*/ into
# /etc/NetworkManager/system-connections/ (root:root, 600) and run: sudo nmcli con reload
```

If the IPv4 setup is ever broken, `ssh coldpi-ll` still reaches the Pi over IPv6
link-local on the same cable.

## Firewall (added in Task 0.2)

ufw is active on the Pi: inbound deny by default, outbound allowed. Allowed inbound: TCP 22
and 1883 to 192.168.50.10 from 192.168.50.0/24 on eth0, and TCP 22 from `fe80::/10`
on eth0 (recovery alias). Nothing is allowed inbound on 192.168.137.10 (ICS side).
Full commands and the lockout-safe procedure: `docs/broker_setup.md`.

## Notes and limitations

* **Time:** the Pi syncs with NTP over the internet path (ICS). The Pi 5 has an RTC,
  but no battery is fitted, so after a cold boot without internet the clock is wrong
  until NTP syncs. Replay detection (Part 3) depends on this. Task 0.2/3.x will add
  a local time source (chrony) if needed.
* **ICS on Windows** can silently turn off, or reset the adapter, after Windows
  updates or a PC reboot. If the Pi loses internet, re-tick the Sharing box and
  check that 192.168.50.1 is still present (`Get-NetIPAddress -InterfaceAlias Ethernet`).
* The Pi login password is weak. Change it (`passwd`) and consider disabling SSH
  password login once key login is confirmed (`PasswordAuthentication no`).

## Part 3: isolated lab Wi-Fi for the ESP8266 (Task 3.2)

```
 PC 192.168.50.1 ──eth0 (lab link + ICS internet)── Pi 5 ──wlan0 hotspot "coldchain-lab"── ESP8266 NodeMCU + DHT11
                                                    192.168.60.1/24                        192.168.60.50-99 (DHCP)
```

| Item | Value |
|---|---|
| SSID / security | `coldchain-lab`, **WPA2-PSK only** (`key-mgmt wpa-psk`, `proto rsn`, `pairwise/group ccmp`, PMF disabled, no WPA3: the ESP8266 supports neither) |
| Radio | **2.4 GHz** (`band bg`), fixed **channel 6**, 20 MHz; regulatory country **DZ** (`raspi-config nonint do_wifi_country DZ`) |
| Address | 192.168.60.1/24, no gateway (`never-default`), IPv6 disabled on wlan0 |
| DHCP | dnsmasq, DHCP only (`port=0`: no DNS server), range .50–.99, 12 h; sends **no router and no DNS** option, NTP option = 192.168.60.1 |
| Isolation | `net.ipv4.ip_forward=0`, ufw routed policy `disabled`, no NAT/masquerade rule: an ESP8266 can reach only 192.168.60.1 |
| Broker | `listener 1883 192.168.60.1` (+ `net.ipv4.ip_nonlocal_bind=1` so mosquitto starts even if the hotspot is down) |
| Time | chrony (replaced systemd-timesyncd): syncs from the Debian pool via ICS, serves `allow 192.168.60.0/24`, `local stratum 10 orphan` |
| Firewall (ufw, wlan0) | 67/udp (DHCP), 1883/tcp and 123/udp **from 192.168.60.0/24 to 192.168.60.1 only** |
| Home Wi-Fi | profile `MMM` kept, `autoconnect no` |

Files (versioned): `raspberry_pi/network/setup_lab_wifi.sh` (idempotent; installs chrony, dnsmasq, iw first),
`dnsmasq-coldchain-lab.conf`, `chrony-coldchain.conf`, `sysctl-90-coldchain.conf`.

**Internet:** in this lab the Pi's internet comes from the PC over eth0 (Windows ICS, see "Deviation"), not from the
home Wi-Fi, so turning wlan0 into the hotspot did **not** cut it (`ping 1.1.1.1` still works). Packages were still
installed before the switch, as the task asks. The hotspot PSK is only in `shared/config/secrets.env`
(`WIFI_LAB_PSK`, gitignored); it was copied to the Pi through `/dev/shm` and the copy shredded.

Run (from Git Bash in the repo, after `bash scripts/deploy_pi.sh`):
```bash
grep -E '^WIFI_LAB_(SSID|PSK)=' shared/config/secrets.env | ssh coldpi 'umask 077; cat > /dev/shm/wifi.env'
ssh -t coldpi 'cd ~/coldchain/app && sudo bash raspberry_pi/network/setup_lab_wifi.sh /dev/shm/wifi.env'
```

Verify:
```bash
ssh coldpi '/usr/sbin/iw dev wlan0 info; nmcli -g 802-11-wireless.band,802-11-wireless.channel,802-11-wireless-security.key-mgmt,802-11-wireless-security.proto con show coldchain-lab'
ssh coldpi 'cat /proc/sys/net/ipv4/ip_forward; chronyc sources; ss -ltn | grep 1883; ip neigh show dev wlan0'
```
Seen on 2026-11-30: `type AP, ssid coldchain-lab, channel 6 (2437 MHz), width 20 MHz`, `bg 6 wpa-psk rsn`,
`ip_forward=0`, mosquitto listening on 192.168.50.10, 127.0.0.1 and 192.168.60.1.

### Switch back (wlan0 → home Wi-Fi client)
```bash
sudo nmcli con down coldchain-lab
sudo nmcli con modify coldchain-lab connection.autoconnect no
sudo nmcli con modify MMM connection.autoconnect yes && sudo nmcli con up MMM
# optional full removal:
sudo nmcli con delete coldchain-lab
sudo rm /etc/dnsmasq.d/coldchain-lab.conf && sudo systemctl disable --now dnsmasq
sudo ufw delete allow in on wlan0 to any port 67 proto udp
sudo ufw delete allow in on wlan0 from 192.168.60.0/24 to 192.168.60.1 port 1883 proto tcp
sudo ufw delete allow in on wlan0 from 192.168.60.0/24 to 192.168.60.1 port 123 proto udp
# and remove "listener 1883 192.168.60.1" from raspberry_pi/broker/coldchain.conf, redeploy, restart mosquitto
```
Mosquitto keeps running in either state (nonlocal bind). chrony can stay; it only serves 192.168.60.0/24.
