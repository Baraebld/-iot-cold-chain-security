# MQTT broker setup: Mosquitto on the Raspberry Pi 5 (Task 0.2)

Last updated: 2026-11-29 (UTC). Broker: **Mosquitto 2.0.21** (Debian 13 package) on the
Pi at **192.168.50.10:1883**.

## Summary

| Property | Setting |
|---|---|
| Listeners | `192.168.50.10:1883` (lab link) and `127.0.0.1:1883` (Pi-local services). **Not** 0.0.0.0, **not** the ICS address 192.168.137.10, no IPv6 listener |
| Authentication | Required (`allow_anonymous false`). Username + password, PBKDF2-SHA512 hashes in `/etc/mosquitto/passwd` |
| Authorization | Per-user ACL, `/etc/mosquitto/acl`, default deny |
| Transport | Plain MQTT (no TLS) on an isolated cable. See limitations |
| Persistence | On, `/var/lib/mosquitto/`, autosave every 60 s |
| Logs | `/var/log/mosquitto/mosquitto.log` **and** journald (`journalctl -u mosquitto`), UTC timestamps `YYYY-MM-DDTHH:MM:SSZ` |
| Firewall | ufw: inbound deny by default. Allow TCP 22 + 1883 only from 192.168.50.0/24 on eth0, plus TCP 22 from IPv6 link-local (recovery) |
| Start at boot | `mosquitto.service` enabled. Drop-in retries every 5 s with no start limit |

## Files

| Repo (source of truth) | Deployed on the Pi | Owner / mode |
|---|---|---|
| `raspberry_pi/broker/coldchain.conf` | `/etc/mosquitto/conf.d/coldchain.conf` | root:root 644 |
| `raspberry_pi/broker/acl` | `/etc/mosquitto/acl` | mosquitto:mosquitto 600 |
| (generated, never in git) | `/etc/mosquitto/passwd` | mosquitto:mosquitto 600 |
| `raspberry_pi/broker/mosquitto-override.conf` | `/etc/systemd/system/mosquitto.service.d/coldchain.conf` | root:root 644 |
| `raspberry_pi/broker/test_broker_acl.sh` | `~/coldchain/broker/test_broker_acl.sh` | test suite |
| `shared/config/secrets.env` (**gitignored**, PC only) | not stored on the Pi in Task 0.2 | user-only ACL |
| `shared/config/secrets.env.example` | n/a | template |

The Debian default `/etc/mosquitto/mosquitto.conf` is unchanged. It already sets
`persistence true`, `persistence_location /var/lib/mosquitto/`,
`log_dest file /var/log/mosquitto/mosquitto.log` and `include_dir /etc/mosquitto/conf.d`.
These are not repeated in `coldchain.conf`, because Mosquitto rejects duplicate single-value options.

Configuration (`coldchain.conf`, abridged):

```
per_listener_settings false
allow_anonymous false
password_file /etc/mosquitto/passwd
acl_file /etc/mosquitto/acl
listener 1883 192.168.50.10
listener 1883 127.0.0.1
autosave_interval 60
max_queued_messages 20000
log_dest syslog
log_type error / warning / notice / information / subscribe / unsubscribe
connection_messages true
log_timestamp_format %Y-%m-%dT%H:%M:%SZ
```

`max_queued_messages 20000` (added 2026-11-30, Task 2.3) is the number of QoS 1 messages the broker queues
per client while that client catches up (Mosquitto default: 1000). The verbatim replay attack publishes 1260
messages in under a second. With the default, the broker logged `Outgoing messages are being dropped for
client coldchain-pi-ingestion` and the Pi lost replayed AND legitimate messages, a different number in each
run. This is a capacity setting, not a security one: auth, ACL and listeners are unchanged, and anonymous
access is still refused (checked after the change). Installed with the `install` + restart procedure below.

## Users and ACL

Passwords are 32-character random strings (`secrets.token_urlsafe(24)`), unique per
user, stored only in `shared/config/secrets.env` on the PC and as hashes on the Pi.

| User | Used by | Publish (write) | Subscribe (read) |
|---|---|---|---|
| `simulator` | PC refrigerator simulator | `lab/fridge01/sensors/primary`, `lab/fridge01/ctrl/telemetry`, `lab/fridge01/energy` | none |
| `detector` | Pi ingestion/detection services | `lab/fridge01/security/alerts` | `lab/fridge01/#` |
| `esp8266` | ESP8266 NodeMCU + DHT11 reference sensor (Task 3.2; replaced the planned `esp32` user, which was deleted) | `lab/fridge01/sensors/reference` | none |
| `simreader` | PC simulator in reference-coupled mode (Task 3.2) | none | `lab/fridge01/sensors/reference` |
| `attacker` | PC attack generator (simulated leaked credential, see `docs/threat_model.md`) | same 3 topics as `simulator` | none |
| `admin` | Operator debugging | `lab/#` | `lab/#` |

Everything else is denied. Two behaviours of Mosquitto 2.0 to know:

* **Denied publish:** with MQTT v3.1.1 the message is silently dropped. With MQTT v5 and
  QoS ≥ 1 the client receives reason code 0x87 "Not authorized".
  The broker logs `Denied PUBLISH from <client-id> (... '<topic>' ...)` **only at
  `log_type debug`**, which is off in normal operation (see "Logs").
* **Denied read:** the SUBSCRIBE is **accepted** (SUBACK granted QoS), but messages on
  topics the user may not read are never delivered. Tests therefore check delivery,
  not the SUBACK code.

## Listeners

| Listener | Interface | Since |
|---|---|---|
| `192.168.50.10:1883` | eth0, PC lab link | Task 0.2 |
| `127.0.0.1:1883` | loopback, Pi services | Task 0.2 |
| `192.168.60.1:1883` | wlan0, isolated lab Wi-Fi `coldchain-lab` (ESP8266) | Task 3.2 |

The Wi-Fi listener can bind even before the hotspot is up (`net.ipv4.ip_nonlocal_bind=1`, see
`docs/network_setup.md`), so a Wi-Fi problem never stops the broker. ufw only allows 1883 on wlan0 from
192.168.60.0/24 to 192.168.60.1.

## Task 3.2 changes and test results (2026-11-30)

* User `esp32` deleted, `esp8266` and `simreader` added (hashes made with `mosquitto_passwd -U` from a file in
  `/dev/shm`, shredded afterwards). ACL file updated (`raspberry_pi/broker/acl`).
* `test_broker_acl.sh` extended: P8 (esp8266 → reference, simreader receives), N11/N12 (simreader cannot read
  primary or anything else under `lab/fridge01/#`), N13 (simreader cannot publish), N14 (old `esp32` account is
  refused). P5/N6/N7 now use `esp8266`.
* Result: **22 passed, 0 failed**, against 192.168.50.10 **and** against the new 192.168.60.1 listener.
  N7: `esp8266` publishing to `lab/fridge01/sensors/primary` → `Warning: Publish 1 failed: Not authorized.`, not
  delivered.

## Test results (2026-11-29, before and after a reboot)

`raspberry_pi/broker/test_broker_acl.sh` on the Pi, against 192.168.50.10: **17 passed, 0 failed**.
These tests ran before the hardware change: P5/N6/N7 used the planned `esp32` account. Since Task 3.2 that
account is deleted and the same tests use `esp8266` (see above).

| ID | Test | Result |
|---|---|---|
| P1–P3 | simulator → primary / ctrl/telemetry / energy, admin/detector receive | delivered |
| P4 | detector → security/alerts, admin receives | delivered |
| P5 | esp32 → sensors/reference, detector receives | delivered |
| P6 | attacker → primary, detector receives | delivered (by design) |
| P7 | 127.0.0.1 listener works | delivered |
| N1–N3 | anonymous / wrong password / unknown user | `Connection Refused: not authorised` |
| N4 | simulator reads alerts | nothing delivered |
| N5 | attacker reads `lab/fridge01/#` | nothing delivered |
| N6 | esp32 reads primary | nothing delivered |
| N7 | esp32 publishes primary | `Publish 1 failed: Not authorized`, not delivered |
| N8 | simulator publishes fake alert | denied, not delivered |
| N9 | attacker publishes reference | denied, not delivered |
| N10 | detector publishes primary | denied, not delivered |

Broker log evidence (captured with temporary `log_type debug`, removed straight afterwards):

```
2026-11-29T22:48:39Z: Client auto-E17BFE98-... disconnected, not authorised.
2026-11-29T22:48:49Z: Denied PUBLISH from t-pub-esp32 (d0, q1, r0, m1, 'lab/fridge01/sensors/primary', ... (45 bytes))
2026-11-29T22:48:52Z: Denied PUBLISH from t-pub-simulator (d0, q1, r0, m1, 'lab/fridge01/security/alerts', ... (50 bytes))
2026-11-29T22:48:55Z: Denied PUBLISH from t-pub-attacker (d0, q1, r0, m1, 'lab/fridge01/sensors/reference', ... (50 bytes))
2026-11-29T22:48:58Z: Denied PUBLISH from t-pub-detector (d0, q1, r0, m1, 'lab/fridge01/sensors/primary', ... (49 bytes))
```

Firewall check from the PC: 192.168.50.10:22 and :1883 open, 192.168.137.10:22 and :1883 blocked.

### Re-running the tests

From Git Bash on the PC (the passwords go to the Pi's RAM disk and are shredded afterwards):

```bash
grep -E '^MQTT_[A-Z0-9]+_PASSWORD=' shared/config/secrets.env \
  | ssh coldpi 'umask 077; cat > /dev/shm/mq.env; bash ~/coldchain/broker/test_broker_acl.sh /dev/shm/mq.env; rc=$?; shred -u /dev/shm/mq.env; exit $rc'
```

The test clients pass passwords with `-P`, so they are briefly visible in the Pi's
process list. That's acceptable on a single-user lab Pi, but not for production.

## Deploying config changes

```bash
# from Git Bash in the repo root
scp raspberry_pi/broker/coldchain.conf raspberry_pi/broker/acl coldpi:/tmp/
ssh -t coldpi 'sudo install -o root -g root -m 644 /tmp/coldchain.conf /etc/mosquitto/conf.d/coldchain.conf \
  && sudo install -o mosquitto -g mosquitto -m 600 /tmp/acl /etc/mosquitto/acl \
  && rm /tmp/coldchain.conf /tmp/acl && sudo systemctl restart mosquitto && systemctl is-active mosquitto'
```

(Mosquitto also reloads the ACL and password file on `sudo systemctl reload mosquitto`, which sends SIGHUP.)

## Adding a user

1. Add the user's ACL block to `raspberry_pi/broker/acl` and deploy it (above).
2. Add `MQTT_<NAME>_USERNAME` / `MQTT_<NAME>_PASSWORD` to `shared/config/secrets.env`
   (generate with `py -3.12 -c "import secrets; print(secrets.token_urlsafe(24))"`),
   and the placeholder lines to `secrets.env.example`.
3. On the Pi, add the hash without putting the password on the command line:
   ```bash
   sudo mosquitto_passwd /etc/mosquitto/passwd <name>     # prompts twice for the password
   sudo chown mosquitto:mosquitto /etc/mosquitto/passwd && sudo chmod 600 /etc/mosquitto/passwd
   sudo systemctl reload mosquitto
   ```
   Remove a user: `sudo mosquitto_passwd -D /etc/mosquitto/passwd <name>` and reload.
4. Add positive and negative cases for it to `test_broker_acl.sh` and run the suite.

How the initial file was built: `user:password` lines were streamed over SSH to
`/dev/shm` (RAM), hashed in place with `mosquitto_passwd -U`, installed with `install -m 600`
and the plaintext shredded.

## Logs

```bash
ssh coldpi 'sudo tail -f /var/log/mosquitto/mosquitto.log'     # file
ssh coldpi 'sudo journalctl -u mosquitto -f'                   # journald
ssh coldpi 'sudo journalctl -u mosquitto -b --no-pager | grep -E "not authorised|Denied"'
```

Connections, disconnections, auth failures (`not authorised`) and subscriptions are
always logged. Publish-ACL denials need debug logging. Enable it only for a test:

```bash
echo "log_type debug" | sudo tee /etc/mosquitto/conf.d/zz-temp-debug.conf && sudo systemctl restart mosquitto
# ... test ...
sudo rm /etc/mosquitto/conf.d/zz-temp-debug.conf && sudo systemctl restart mosquitto
```

Debug logs every message, so it would flood the log at experiment rates.
(This is a logging change, not a security weakening, so it isn't tracked in
`docs/weakened_settings.md`.)

## Firewall (ufw)

```bash
sudo ufw default deny incoming; sudo ufw default allow outgoing; sudo ufw default deny routed
sudo ufw allow in on eth0 from 192.168.50.0/24 to 192.168.50.10 port 22 proto tcp comment 'SSH from lab link'
sudo ufw allow in on eth0 from 192.168.50.0/24 to 192.168.50.10 port 1883 proto tcp comment 'MQTT from lab link'
sudo ufw allow in on eth0 from fe80::/10 to any port 22 proto tcp comment 'SSH recovery via IPv6 link-local (coldpi-ll)'
sudo ufw logging low
sudo ufw enable
```

* **Lockout protection used:** before `ufw enable`, a 5-minute dead-man timer was armed
  (`sudo systemd-run --unit=ufw-deadman --on-active=300 /usr/sbin/ufw disable`). New SSH
  sessions on both `coldpi` and `coldpi-ll` were tested, and then the timer was cancelled
  (`sudo systemctl stop ufw-deadman.timer`). Use the same pattern for every firewall change.
* **Link-local SSH rule (beyond the task's wording):** `fe80::/10` can't be routed, so
  only a device on the cable can use it, which is the same exposure as 192.168.50.0/24.
  It keeps the `coldpi-ll` recovery path working if the IPv4 config breaks.
* ufw's default rules still allow ICMP echo (ping), DHCP client replies and mDNS.
* **Part 3** will add `allow in on wlan0 from 192.168.60.0/24 to 192.168.60.1 port 1883 proto tcp`
  together with a `listener 1883 192.168.60.1` line. Not done yet (strict task order).
* Undo: `sudo ufw disable` (rules kept) or `sudo ufw --force reset`.

## Known limitations

* **No TLS.** Credentials and payloads cross the cable in clear text. Accepted because the
  link is a dedicated cable with no other hosts. The threat model assumes an attacker with
  a leaked credential, not a sniffer on the cable. TLS is an optional later hardening.
* `sudo` on the Pi now asks for a password (the 2026-11-29 `raspberrypi-sys-mods` upgrade
  removed `010_pi-nopasswd`). Commands above that use `sudo` need `ssh -t coldpi`.
