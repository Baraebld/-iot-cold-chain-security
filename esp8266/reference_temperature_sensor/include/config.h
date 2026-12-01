// IoT Cold-Chain Security - ESP8266 NodeMCU + DHT11 reference sensor configuration (Task 3.2).
// No secrets here: Wi-Fi/MQTT credentials are in include/secrets.h (gitignored, copy secrets.example.h).
#pragma once

// ---- Sensor -------------------------------------------------------------------------------------------
// DHT11 data pin: D0 (GPIO16), as wired by the owner (2026-12-01). No legacy sketch existed. D0 has no internal
// pull-up, so it needs the pull-up of a DHT11 module (or 10 kOhm to 3V3). NodeMCU: D0=16 D1=5 D2=4 D4=2 ...
#ifndef DHT_PIN
#define DHT_PIN D0
#endif

// DHT11 can be read at most once every 2 s; we read every 5 s.
#define READ_INTERVAL_MS 5000UL
// Normal publish period. A change of sensor_status is published immediately (so an unplugged sensor is
// reported within ~15 s: 3 failed reads at 5 s), then the period restarts.
#define PUBLISH_INTERVAL_MS 10000UL

// sensor_status rules (Task 3.2)
#define T_MIN_C 0.0f          // DHT11 range 0..50 C
#define T_MAX_C 50.0f
#define RH_MIN_PCT 20.0f      // DHT11 range 20..90 %RH
#define RH_MAX_PCT 90.0f
#define MAX_JUMP_C 5.0f       // |T - previous read| > 5 C  -> "invalid"
#define DISCONNECT_AFTER_FAILS 3   // NaN on >= 3 reads in a row -> "disconnected"

// ---- Network ------------------------------------------------------------------------------------------
#define MQTT_HOST "192.168.60.1"       // Pi, isolated lab Wi-Fi "coldchain-lab"
#define MQTT_PORT 1883
#define MQTT_TOPIC "lab/fridge01/sensors/reference"
#define MQTT_CLIENT_ID "fridge01-esp8266-ref"
#define MQTT_KEEPALIVE_S 30
#define MQTT_RETRY_MS 5000UL           // reconnect attempt period (non-blocking main loop)
#define NTP_SERVER "192.168.60.1"      // chrony on the Pi; UTC (offset 0, no DST)
#define DEVICE_ID "fridge01-esp8266-ref"
#define SENSOR_MODEL "DHT11"
#define WIFI_STATUS_LOG_MS 10000UL
