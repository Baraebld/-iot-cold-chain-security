#!/usr/bin/env bash
# Turn the Pi's wlan0 into the isolated lab hotspot for the ESP8266 (Task 3.2). Run ON THE PI:
#     sudo bash raspberry_pi/network/setup_lab_wifi.sh /dev/shm/wifi.env
# /dev/shm/wifi.env (RAM, deleted by this script) holds WIFI_LAB_SSID=... and WIFI_LAB_PSK=...
# Idempotent. Steps:
#   1. apt: chrony (replaces systemd-timesyncd), dnsmasq (DHCP only), iw  -- needs internet, done FIRST
#   2. Wi-Fi country DZ; sysctl (no forwarding, nonlocal bind)
#   3. NetworkManager AP "coldchain-lab": 2.4 GHz (band bg, channel 6), WPA2-PSK only (RSN + CCMP, no PMF,
#      no WPA3), 192.168.60.1/24, no gateway, IPv6 off; home Wi-Fi profile autoconnect off
#   4. ufw: DHCP (67/udp) on wlan0, MQTT 1883/tcp + NTP 123/udp from 192.168.60.0/24 to 192.168.60.1 only
# Undo: docs/network_setup.md "Switch back".
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }
ENVF="${1:?usage: $0 /dev/shm/wifi.env}"
# shellcheck disable=SC1090
. "$ENVF"; shred -u "$ENVF" 2>/dev/null || rm -f "$ENVF"
: "${WIFI_LAB_SSID:?}" "${WIFI_LAB_PSK:?}"
[ ${#WIFI_LAB_PSK} -ge 8 ] && [ ${#WIFI_LAB_PSK} -le 63 ] || { echo "PSK must be 8-63 chars" >&2; exit 1; }
SRC="$(cd "$(dirname "$0")" && pwd)"
COUNTRY="${WIFI_COUNTRY:-DZ}"

echo "== 1. packages"
install -m 644 "$SRC/dnsmasq-coldchain-lab.conf" /etc/dnsmasq.d/coldchain-lab.conf 2>/dev/null || {
  mkdir -p /etc/dnsmasq.d; install -m 644 "$SRC/dnsmasq-coldchain-lab.conf" /etc/dnsmasq.d/coldchain-lab.conf; }
DEBIAN_FRONTEND=noninteractive apt-get install -y -q chrony dnsmasq iw >/dev/null
mkdir -p /etc/chrony/conf.d
install -m 644 "$SRC/chrony-coldchain.conf" /etc/chrony/conf.d/coldchain.conf
systemctl restart chrony dnsmasq
echo "   chrony $(chronyc -v | awk '{print $4}'), dnsmasq $(dnsmasq -v | head -1 | awk '{print $3}')"

echo "== 2. country $COUNTRY, sysctl"
raspi-config nonint do_wifi_country "$COUNTRY"
rfkill unblock wifi || true
install -m 644 "$SRC/sysctl-90-coldchain.conf" /etc/sysctl.d/90-coldchain.conf
/usr/sbin/sysctl -q --system
echo "   ip_forward=$(cat /proc/sys/net/ipv4/ip_forward) ip_nonlocal_bind=$(cat /proc/sys/net/ipv4/ip_nonlocal_bind)"

echo "== 3. NetworkManager hotspot"
KF=/etc/NetworkManager/system-connections/coldchain-lab.nmconnection
UUID=$(nmcli -g connection.uuid connection show coldchain-lab 2>/dev/null || cat /proc/sys/kernel/random/uuid)
umask 077
cat > "$KF" <<KEYFILE
[connection]
id=coldchain-lab
uuid=$UUID
type=wifi
interface-name=wlan0
autoconnect=true
autoconnect-priority=100

[wifi]
mode=ap
ssid=$WIFI_LAB_SSID
band=bg
channel=6
powersave=2

[wifi-security]
key-mgmt=wpa-psk
proto=rsn
pairwise=ccmp
group=ccmp
pmf=1
psk=$WIFI_LAB_PSK

[ipv4]
method=manual
address1=192.168.60.1/24
never-default=true

[ipv6]
method=disabled
KEYFILE
chmod 600 "$KF"
nmcli connection reload
for c in $(nmcli -g NAME,TYPE connection show | awk -F: '$2=="802-11-wireless" && $1!="coldchain-lab" {print $1}'); do
  nmcli connection modify "$c" connection.autoconnect no && echo "   home Wi-Fi profile '$c': autoconnect off"
done
nmcli connection up coldchain-lab >/dev/null
sleep 2
nmcli -g GENERAL.STATE,IP4.ADDRESS device show wlan0 | sed 's/^/   /'

echo "== 4. ufw"
ufw allow in on wlan0 to any port 67 proto udp comment 'DHCP for lab Wi-Fi (ESP8266)' >/dev/null
ufw allow in on wlan0 from 192.168.60.0/24 to 192.168.60.1 port 1883 proto tcp comment 'MQTT from lab Wi-Fi' >/dev/null
ufw allow in on wlan0 from 192.168.60.0/24 to 192.168.60.1 port 123 proto udp comment 'NTP from lab Wi-Fi' >/dev/null
ufw status numbered | sed 's/^/   /'
echo "== done"
