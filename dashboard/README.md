# Lab dashboard (Task 3.8)

A read-only web view of the Pi's SQLite DB. It runs on the Raspberry Pi 5 as the systemd service
`coldchain-dashboard` and you open it from the PC at **http://192.168.50.10:8080/** (lab cable only).

It shows:

- "Primary (simulated)" and "Reference — ESP8266 + DHT11 (physical, ±2 °C)" as separate series;
- humidity;
- the `sensor_status` badge;
- the reported compressor / defrost state;
- power and cumulative energy;
- a live alerts feed;
- the alert history with run / experiment filters.

![dashboard during a live controller-manipulation run](../docs/figures/dashboard_attack_run.png)

## Why only the Python standard library

- **No new packages:** `http.server` + `sqlite3` + a plain JS/SVG page needs nothing installed on the Pi. The Pi has
  no internet in the lab setup.
- **Light:** about 50 MB RAM, and about 1.5 % of one core with one open tab during a speedup-1000 run.
- **Lab-only:** no CDN, so the page loads nothing from outside the lab.
- **Why not the others:** Streamlit, Flask + Chart.js and Grafana all need extra packages or 100–300 MB of RAM, which
  is not justified for one fridge and one operator.

## Security

- **Bind address:** it binds only to 192.168.50.10 and refuses any other address. One ufw rule allows TCP 8080 from
  192.168.50.0/24 on eth0.
- **Read-only:** the DB is opened `mode=ro`.
- **Login:** failed logins are throttled (5 per 5 min).
- **Cookie and page headers:** the cookie is `HttpOnly; SameSite=Strict`, and a CSP is set.
- **Limitation:** plain HTTP, no TLS.

## Log in

Use `DASHBOARD_USERNAME` and `DASHBOARD_PASSWORD` from the PC's gitignored `shared/config/secrets.env`. The Pi stores
only a PBKDF2 hash of the password, in `~/coldchain/config/dashboard.env`.

## Install / update

From Git Bash in the repo root:

```bash
bash scripts/deploy_pi.sh --secrets --test     # code + detector creds + dashboard password hash + Pi tests
ssh -t coldpi 'cd ~/coldchain/app && sudo bash raspberry_pi/services/install_dashboard.sh'   # service + ufw rule
```

Logs: `ssh coldpi journalctl -u coldchain-dashboard -f`. Tests: `python -m pytest dashboard/tests`.
