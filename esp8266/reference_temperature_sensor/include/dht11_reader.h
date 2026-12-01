// Minimal DHT11 single-wire reader (Task 3.2).
//
// Why not the Adafruit DHT library: it switches the data pin to INPUT_PULLUP, which the ESP8266 Arduino core
// silently ignores on GPIO16 (D0, where the DHT11 is wired). The pin then stays an OUTPUT driving low and every
// read fails. Here GPIO16 uses plain INPUT (a DHT11 module has its own pull-up resistor; a bare sensor needs
// 10 kOhm to 3V3); the other pins use INPUT_PULLUP as an extra.
//
// Protocol (DHT11 datasheet): host pulls the line low >= 18 ms, releases it; the sensor answers ~80 us low +
// ~80 us high, then 40 bits, each ~50 us low followed by ~26-28 us high (0) or ~70 us high (1).
// Bytes: RH int, RH dec, T int, T dec (bit 7 = negative), checksum = sum of the first 4 bytes.
// Cost: ~20 ms (start pulse, delay() yields to Wi-Fi) + ~4 ms with interrupts off.
#pragma once
#include <Arduino.h>

class Dht11Reader {
 public:
  explicit Dht11Reader(uint8_t pin) : pin_(pin) {}

  void begin() { release(); }

  // true and fills t/rh on a valid read (checksum ok); false = failed read (no response / bad checksum)
  bool read(float& t, float& rh) {
    uint8_t d[5] = {0, 0, 0, 0, 0};
    pinMode(pin_, OUTPUT);
    digitalWrite(pin_, LOW);
    delay(20);  // start signal (>= 18 ms)
    bool ok = true;
    noInterrupts();
    release();
    delayMicroseconds(40);
    // response: low ~80 us, high ~80 us
    if (pulse(LOW) == 0 || pulse(HIGH) == 0) ok = false;
    for (int i = 0; ok && i < 40; i++) {
      if (pulse(LOW) == 0) { ok = false; break; }
      uint32_t high = pulse(HIGH);
      if (high == 0) { ok = false; break; }
      d[i / 8] <<= 1;
      if (high > 40) d[i / 8] |= 1;
    }
    interrupts();
    release();
    if (!ok) return false;
    if ((uint8_t)(d[0] + d[1] + d[2] + d[3]) != d[4]) return false;
    rh = d[0] + d[1] * 0.1f;
    t = d[2] + (d[3] & 0x7f) * 0.1f;
    if (d[3] & 0x80) t = -t;
    return true;
  }

 private:
  uint8_t pin_;

  void release() { pinMode(pin_, pin_ == 16 ? INPUT : INPUT_PULLUP); }

  // duration [us] of the current level, 0 on timeout (> 200 us)
  uint32_t pulse(int level) {
    uint32_t start = micros();
    while (digitalRead(pin_) == level) {
      if (micros() - start > 200) return 0;
    }
    return micros() - start;
  }
};
