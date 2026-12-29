# ESP8266 NodeMCU + DHT11 reference sensor (Task 3.2)

Independent **physical** temperature reference. It publishes to `lab/fridge01/sensors/reference` as MQTT user
`esp8266` over the Pi's isolated Wi-Fi `coldchain-lab` (2.4 GHz, WPA2). Behaviour and payload are described in
`src/main.cpp` and `docs/reference_sensor.md`.

## Legacy sketch

The task description refers to an existing sketch in `esp8266/legacy_dht11_sketch/`. **There was none** (the owner had no
copy). The owner wired the DHT11 data line to **D0 (GPIO16)**.

**DHT library:** the Adafruit "DHT sensor library" (the fallback the task names) **cannot read a DHT11 on D0**. It
switches the pin to `INPUT_PULLUP`, which the ESP8266 core silently ignores on GPIO16, so the pin stays an output
driving low and every read returns NaN (verified on the board). The firmware therefore uses a small built-in reader
(`include/dht11_reader.h`, standard DHT11 single-wire protocol with checksum). It uses plain `INPUT` on GPIO16 and
relies on the module's pull-up resistor. The `probe` environment (Adafruit library, pins D1–D7) remains as a pin
finder for other wirings.

## Wiring

| DHT11 | NodeMCU (v2/v3) |
|---|---|
| VCC (+) | 3V3 |
| GND (−) | GND |
| DATA (out) | **D0 (GPIO16)** (`DHT_PIN` in `include/config.h`) |

* 3-pin **module** (on a small PCB): it already has the pull-up resistor (required on D0, which has no internal pull-up).
* Bare 4-pin sensor (pins 1–4 from the left, grille facing you): 1 = VCC, 2 = DATA, 3 = not connected,
  4 = GND, plus a **10 kΩ pull-up between DATA and 3V3**.
* Keep the DHT11 dry: it is not waterproof (see `docs/reference_sensor.md`).

## One-time setup (PC, Windows)

1. USB driver (done on this PC on 2026-12-01: Silicon Labs 11.2.0.167 from Windows Update, board = **COM10**):
   the board's USB chip is a **CP2102** (Device Manager shows "CP2102 USB to UART Bridge Controller").
   Without its driver it is listed with a warning (code 28) and there is no COM port. Install the Silicon Labs
   "CP210x Universal Windows Driver" (Device Manager → right-click → Update driver → Search automatically, or
   download it from silabs.com, unzip, right-click `silabser.inf` → Install). Then a **COM** port appears under
   "Ports (COM & LPT)". CH340 boards need the CH340 driver instead.
2. Credentials header (gitignored), generated from `shared/config/secrets.env` without printing it:
   ```powershell
   .\.venv\Scripts\python.exe -m pc.tools.make_esp8266_secrets
   ```

## Flash and monitor (PlatformIO)

```powershell
cd esp8266\reference_temperature_sensor
$pio = "$env:USERPROFILE\.platformio\penv\Scripts\pio.exe"   # or just "pio" if it is on PATH

# 1) find the DHT11 pin (only needed once)
& $pio run -e probe -t upload
& $pio device monitor -b 115200        # look for "FOUND  T=..": set DHT_PIN in include/config.h; Ctrl+C

# 2) the real firmware
& $pio run -t upload
& $pio device monitor -b 115200
```
If several COM ports exist, add `--upload-port COM5` / `--port COM5`. Close the monitor before uploading. If the
upload fails, hold **FLASH**, press **RST**, release FLASH, and retry; lower `upload_speed` to 115200 in
`platformio.ini` if it fails repeatedly.

Expected serial log:
```
[boot] fridge01-esp8266-ref DHT11 reference sensor, reset reason: Power On
[boot] boot_id=3fa85f64, DHT11 on pin 2, read every 5 s, publish every 10 s
[wifi] WiFi connected, ip=192.168.60.5x rssi=-45 dBm
[ntp] NTP synced from 192.168.60.1: 2026-12-01T10:00:01.123Z
[mqtt] MQTT connected (connect #1)
[read] T=22.0 C RH=41 % status=ok
[mqtt] publish seq=1 ok {"device_id":"fridge01-esp8266-ref",...}
```

## Arduino IDE alternative (if PlatformIO fails)

1. File → Preferences → Additional boards manager URLs:
   `https://arduino.esp8266.com/stable/package_esp8266com_index.json`; Boards Manager → install **esp8266**.
2. Library Manager: **PubSubClient** (Nick O'Leary). No DHT library is needed (built-in reader).
3. Make a sketch folder `reference_temperature_sensor/` and copy into it `src/main.cpp` renamed to
   `reference_temperature_sensor.ino`, plus `include/config.h`, `include/dht11_reader.h` and `include/secrets.h`.
   Add `#define MQTT_MAX_PACKET_SIZE 512` at the top of `config.h` (PlatformIO sets it as a build flag).
4. Tools → Board: **NodeMCU 1.0 (ESP-12E Module)**, Upload speed 115200, Port: your COM port. Upload.
5. Serial Monitor at **115200** baud.
