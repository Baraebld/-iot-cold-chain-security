// Copy to include/secrets.h (gitignored) and fill in. Values are in shared/config/secrets.env:
//   WIFI_LAB_SSID / WIFI_LAB_PSK, MQTT_ESP8266_USERNAME / MQTT_ESP8266_PASSWORD
// Or generate it:  .\.venv\Scripts\python.exe -m pc.tools.make_esp8266_secrets
#pragma once
#define WIFI_SSID "coldchain-lab"
#define WIFI_PSK "change-me"
#define MQTT_USER "esp8266"
#define MQTT_PASSWORD "change-me"
