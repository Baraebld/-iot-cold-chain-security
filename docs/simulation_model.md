# Refrigerator simulation model (Task 1.1)

> **Everything here is SIMULATED.** The parameters are modelling assumptions chosen to
> give plausible domestic-refrigerator behaviour. They are not measurements of a real appliance.

Code: `pc/simulation/` (`temperature.py`, `compressor.py`, `energy.py`, `refrigerator.py`,
`params.py`). Parameters: `shared/config/simulation.yaml`. The model is pure Python, with no
MQTT and no wall-clock time.

## Time

* Fixed step **dt_s = 10 s**. `sim_time_s = step × dt_s`, so simulated time never drifts.
* The model has no notion of wall time. The MQTT runner (Task 1.2) will call `step()` every
  `dt_s / speedup` wall seconds: **speedup = simulated seconds per wall second**
  (1 = real time, 60 = 1 simulated hour per wall minute, 360 = 1 simulated day in 4 min).
* `step()` goes from *t* to *t + dt*: the controller decides the actuator states for [t, t+dt)
  from the **measured** temperature at t. The true temperature is integrated, energy is
  accumulated, and the sensor measures the new true temperature. It returns `TrueState` at t + dt.

## Thermal model (`temperature.py`)

First-order lumped model of the compartment (air + contents):

```
dT/dt = (T_ambient − T) / τ_leak − cooling_rate · compressor + defrost_heat_rate · defrost
```

The inputs are constant within a step, so the ODE is linear and is integrated **exactly**:

```
T(t+dt) = T_eq + (T(t) − T_eq) · exp(−dt / τ_leak),   T_eq = T_ambient + τ_leak · (heat·defrost − cool·compressor)
```

This is exact for any dt (verified against 0.1 s Euler integration in the tests), stable,
and dt-independent. **The true temperature is noise-free.** The sensor adds seeded
Gaussian noise (σ = 0.1 °C) to give the **measured** value, and the thermostat
uses the measured value (as a real controller would).

## Controller (`compressor.py`)

* **Hysteresis thermostat:** ON when measured > setpoint + band (5 °C), OFF when measured
  < setpoint − band (3 °C), otherwise unchanged.
* **Compressor protection:** minimum ON 180 s, minimum OFF 300 s, for every switch.
* **Timer defrost:** first at 6 h, then every 8 h on a fixed grid, 20 min each. The compressor is
  forced OFF and the heater ON, so compressor and heater are never on together. If a defrost
  falls due inside the compressor's minimum ON time, its start waits until the compressor
  may stop (≤ 180 s), so compressor protection is never violated.

### Override hook (Part 2, disabled by default)

```python
fridge.force_defrost(start_s, duration_s)   # → Controller.force_defrost
```

This requests an extra defrost window [start_s, start_s + duration_s) on top of the schedule.
It's intended for the controller-manipulation attack (Task 2.4), the one attack allowed to change
ground truth. **Nothing in Part 1 calls it**, and `controller.overrides_active` is `False` by default.
Forced windows obey the same safety rules. Each `TrueState` carries `defrost_source`
(`"scheduled"`, `"forced"`, `"scheduled+forced"` or `None`), so ground truth records why the heater was on.

## Energy (`energy.py`)

```
power_w        = standby_power_w + compressor_power_w·compressor + defrost_heater_power_w·defrost
energy_wh_step = power_w · dt_s / 3600          (exact: power is constant within a step)
energy_wh_cumulative = Σ energy_wh_step         (monotonic)
```

Units: **W** for power, **Wh** for energy.

## TrueState (ground truth record)

| Field | Unit | Meaning |
|---|---|---|
| `step` | – | step index (1 = first step) |
| `sim_time_s` | s | simulated time at the **end** of the step |
| `true_temperature_c` | °C | noise-free compartment temperature at `sim_time_s` |
| `measured_temperature_c` | °C | sensor reading at `sim_time_s` (true + noise) |
| `compressor_actual` | 0/1 | compressor state during the step |
| `defrost_actual` | 0/1 | defrost heater state during the step |
| `power_w` | W | electrical power during the step |
| `energy_wh_step` | Wh | energy used in the step |
| `energy_wh_cumulative` | Wh | total energy since start |
| `defrost_source` | – | why defrost was on (`scheduled` / `forced` / `None`) |

`TrueState` is immutable (`frozen` dataclass). Reported/MQTT values are produced by a separate
reporting layer (Task 1.2) and never overwrite it.

## Parameters (simulated)

| Parameter | Value | Justification (details in `simulation.yaml`) |
|---|---|---|
| dt_s | 10 s | = publish interval; ≪ τ and min ON/OFF times |
| seed | 42 | only random element: sensor noise |
| initial_temperature_c | 6.0 °C | slightly warm start, so the first cycle is visible |
| ambient_temperature_c | 22.0 °C | normal room (energy tests use 25/32 °C) |
| tau_leak_s | 16 200 s (4.5 h) | OFF warm-up ≈ 4 K/h near 4 °C, so ~30 min OFF per 2 K swing |
| cooling_rate_c_per_s | 0.00306 (11 K/h) | net −7 K/h near 4 °C, so ~17 min ON |
| defrost_heat_rate_c_per_s | 0.00139 (5 K/h) | ≈ 9 K/h rise during defrost, so +2–3 K per defrost |
| measurement_noise_std_c | 0.1 °C | NTC thermistor + ADC noise |
| setpoint_c / hysteresis_band_c | 4.0 / ±1.0 °C | typical setpoint; food safety ≤ 5 °C |
| min_on_s / min_off_s | 180 / 300 s | compressor protection (oil return / pressure equalisation) |
| defrost interval / duration / first | 8 h / 20 min / 6 h | common timer-defrost settings |
| compressor / standby / heater power | 100 / 5 / 300 W | typical domestic ranges 60–150 / 2–10 / 200–600 W |

## Observed behaviour (default parameters, seed 42)

From `python -m pc.tools.plot_offline_run` (24 h) and the 7-day test:

| Metric | 24 h run | 7-day test |
|---|---|---|
| compressor duty cycle | 38.6 % | 25–50 % (asserted) |
| compressor starts per hour | 1.38 | 2.74 switches/h (= 1.37 starts/h) |
| mean ON / OFF duration | 16.6 / 26.8 min | ON 3.0–37.2 min, OFF 20.0–43.7 min |
| defrost events | 3 | 21 |
| true temperature range | 2.98–6.43 °C | 2.93–7.51 °C (after the first hour) |
| energy | 1.35 kWh/day | 1.33 kWh/day |

The shortest ON (3.0 min) happens when a defrost falls due right after the compressor
started, so the minimum ON time is held before the defrost. The 20-min OFF minimum is the
defrost itself. Plot: `experiments/results/offline/offline_24h_seed42.png`.

## Limitations

* Single lumped thermal mass. There's no separate air/product temperature, no door openings,
  no load changes, and ambient is constant.
* Defrost is timer-only (no temperature-terminated defrost). The heater effect on the
  compartment is a fixed rate.
* Compressor power is constant (no start-up surge, no efficiency change with temperature).
* Values are realistic in magnitude but are not calibrated to a specific appliance.
