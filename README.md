# WattRouter ECO → Home Assistant

Community reverse-engineering of the **WattRouter ECO** (SOLAR controls) serial protocol, plus a complete **Home Assistant** integration: live per-phase power, SSR1 (water heater) state/power, and daily supplied energy — without any official API.

> **Disclaimer**
> These are **unofficial, community-discovered** findings obtained by reverse-engineering my **own device** for interoperability with my **own** system. They are **not** verified or supported by the manufacturer. Use at your own risk. Register offsets and values may differ across models and firmware versions — treat them as a starting point, not a guarantee. If your model has an official interface (newer units may offer Modbus / a documented API), prefer that.

---

## December 2026 measurement update

Comparing a winter week of Home Assistant readings against a utility billing meter revealed a systematic import-energy discrepancy on the test installation. The original phase-based calculation and register mapping remain the baseline. An **optional, site-specific empirical correction** is now available in [docs/IMPORT_CALIBRATION.md](docs/IMPORT_CALIBRATION.md), together with a separate HA package and comparison dashboard. It should be evaluated against new meter data before use in Energy.

See [CHANGELOG.md](CHANGELOG.md) for the revision history.

---

## Why

I wanted reliable whole-house consumption/production monitoring in Home Assistant to get hard data for PV decisions (adding panels, storage, shifting loads). The WattRouter measures the main-feed currents and routes PV surplus to the water heater, so it's an ideal data source — but my model has no convenient official HA integration, so I worked out the protocol myself.

My setup (for context):
- **WattRouter ECO** (WATTconfig ECO 3.1.9.13)
- single-phase PV (Solax X1-3.6-T-D), production on **L1**
- water heater on SSR1, configured for PV-surplus diversion
- connected via USB-serial, `/dev/ttyUSB0`

---

## What's here

```
docs/PROTOCOL.md         Serial protocol details (framing, CRC, quirks)
docs/REGISTER_MAP.md     Confirmed register map + how it was found
tools/snapshot.py        Register snapshotter (dumps raw responses)
tools/wr_analyze.py      Analyzer (diff / find / track / trackbyte ...)
tools/wr_mqtt.py         MQTT bridge daemon (HA autodiscovery)
homeassistant/configuration.yaml   HA template/integration/utility_meter block
systemd/wattrouter-mqtt.service     systemd unit for the daemon
docs/IMPORT_CALIBRATION.md          Billing-meter comparison and validation method
homeassistant/import_calibration.yaml  Optional parallel estimate (HA package)
homeassistant/import_comparison_card.yaml  Optional dashboard comparison card
CHANGELOG.md                       Revision history
tests/test_examples.py             Offline template and bridge smoke tests
```

---

## Quick protocol summary

- **38400 baud, 8N1**
- A **login frame** opens the session, then you poll registers.
- Checksum is **CRC-CCITT** (init `0x8000`, poly `0x1021`). Modbus CRC (`0xFFFF`/`0xA001`) does **not** work.
- Each response is **199 bytes** (firmware register `0x0920` is 119). Read exactly that many bytes — waiting for more (e.g. 512) burns the full timeout on every read.
- The last ~3 bytes of each response change on every read (looks like a checksum) — ignore them when diffing.

See [`docs/PROTOCOL.md`](docs/PROTOCOL.md) for full framing.

## Confirmed register map

All little-endian. `raw/100` = value is in hundredths (10 W or 10 Wh per unit). Sign: **+ production / − consumption**.

| Quantity | Register | Offset | Type | Scale | Notes |
|---|---|---|---|---|---|
| Power L1 | `1A90` | `0x19` | s16 | kW = raw/100 | +prod/−cons |
| Power L2 | `1A40` | `0x91` | s16 | kW = raw/100 | |
| Power L3 | `1A40` | `0xB9` | s16 | kW = raw/100 | |
| SSR1 load power | `0E10` | `0xA5` | s16 | kW = raw/100 | heater power |
| SSR1 supplied energy | `0E10` | `0xBD` | u16 | kWh = raw/100 | **daily, resets at midnight** |
| SSR1 state | `0E70` | `0xBA` | byte | 0 = off, 1 = on | see caveat in REGISTER_MAP.md |

Full details, decoys to avoid, and the discovery method: [`docs/REGISTER_MAP.md`](docs/REGISTER_MAP.md).

---

## Home Assistant integration

Architecture:

- A small **Python daemon** runs on the same host as the serial port. It targets a **1 s polling interval** by default and publishes the register readings over **MQTT** (with HA autodiscovery, so entities appear automatically). It runs as a **systemd service** (survives reboot, auto-restarts).
- In HA, **per-phase import/export** is derived from the phase powers. For a single-phase-PV topology with **per-phase directional metering** (no inter-phase netting), the calculation is:
  - **export** = positive part of L1 only: `max(0, L1)`
  - **import** = sum of negative parts of all phases: `max(0,−L1) + max(0,−L2) + max(0,−L3)`
  - **house consumption** = PV_production + import − export

  For other installations, sum the positive parts of all exporting phases. Confirm how the billing meter aggregates phases: a meter that nets phases first requires a different import/export calculation. Matching the topology and sign convention is necessary for a useful comparison; the register values themselves may still have measurement bias.
- **Riemann integration** turns power into kWh, **utility_meter** does daily/monthly/yearly cycles, and it all feeds the **Energy dashboard** (production from your inverter integration, import/export from the WattRouter, heater as an individual device).

### Setup

1. **Wire up the daemon.** Copy `tools/wr_mqtt.py` to the machine with the serial port, edit the config constants at the top (MQTT host/port/user/pass, serial port) — or pass them as environment variables (see the service file). Install deps:
   ```bash
   pip3 install pyserial paho-mqtt
   ```
   > **Important — install for the right Python.** The systemd service runs under the *system* Python (`/usr/bin/python3`), not your user environment. If you only install the packages for your user, the service will fail at startup with `ModuleNotFoundError: No module named 'paho'`. Install them for the system interpreter that the service uses:
   > ```bash
   > sudo /usr/bin/python3 -m pip install pyserial paho-mqtt --break-system-packages
   > ```
   > (Alternatively, use a virtualenv and point `ExecStart` at its Python.)

   Test it:
   ```bash
   python3 wr_mqtt.py
   ```
   The device "WattRouter ECO" with its sensors should appear in HA under Settings → Devices & Services → MQTT.

2. **Add the HA config.** Merge the contents of `homeassistant/configuration.yaml` into your HA `configuration.yaml`. Existing installations should merge changes into their existing entities rather than duplicating them. Replace the inverter production entity placeholder with your own (e.g. a Solax Cloud sensor). Check config and restart HA.

3. **Run as a service.** Install `systemd/wattrouter-mqtt.service` (adjust `User=` and the script path), then:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now wattrouter-mqtt.service
   ```
   Make sure the service user is in the `dialout` group for serial access.

4. **Energy dashboard.** Settings → Energy:
   - Grid consumption → `sensor.house_import_energy`
   - Return to grid → `sensor.house_export_energy`
   - Solar production → your inverter's cumulative production sensor
   - Individual device → `sensor.wattrouter_eco_ssr1_supplied_energy` (the heater)

### Polling interval and accuracy

The bridge now targets **1 s between polling cycles** by default (previously 5 s), matching the configuration used during the winter billing-meter comparison. This can improve capture of rapidly changing loads, with higher serial traffic and potentially more HA recorder writes. A cycle that takes longer than one second cannot maintain this rate.

Set `WR_INTERVAL` (seconds) to override the default if your device or host needs a slower rate. For example, `WR_INTERVAL=5.0 python3 wr_mqtt.py` runs the bridge with the previous target interval; for a systemd installation, set `Environment=WR_INTERVAL=5.0` in the service or an override and reload/restart the service. Existing explicit `WR_INTERVAL` settings continue to take precedence.

Reintegrating the recorded phase values reproduced the original HA grid import closely, so changing HA's integration method alone would not have resolved the discrepancy in that dataset. The shorter polling interval does not correct systematic measurement bias. This result is not a controlled 1 s versus 5 s comparison.

### Optional: compare an estimated import with the original

Follow [the calibration guide](docs/IMPORT_CALIBRATION.md). Keep the original import/export and house-consumption sensors in place; collect the estimate in parallel. Do not select both the original and the estimate as grid consumption sources in Energy, because they represent the same flow.

### Optional: alert when the daemon dies

The daemon publishes an MQTT availability topic with a Last Will. It marks the device offline when a serial read fails, and online again after a successful read. The template configuration also marks derived sensors unavailable when required inputs are missing. You can alert on that. Example automation (add to `automations.yaml`, then Reload Automations):

```yaml
- id: wattrouter_daemon_down
  alias: "WattRouter daemon down alert"
  trigger:
    - platform: state
      entity_id: sensor.wattrouter_eco_power_l1
      to: "unavailable"
      for:
        minutes: 5
  action:
    - service: persistent_notification.create
      data:
        title: "WattRouter daemon down"
        message: "Sensor unavailable >5 min. Check: sudo systemctl status wattrouter-mqtt.service"
  mode: single

- id: wattrouter_daemon_recovered
  alias: "WattRouter daemon recovered"
  trigger:
    - platform: state
      entity_id: sensor.wattrouter_eco_power_l1
      from: "unavailable"
      for:
        seconds: 30
  action:
    - service: persistent_notification.dismiss
      data:
        notification_id: wattrouter_daemon_down
  mode: single
```

Swap `persistent_notification.create` for `notify.mobile_app_xxx` to get a push notification instead.

---

## Troubleshooting

**Sensors stopped updating / no consumption in HA.** Check the daemon, in this order:

```bash
# 1. is the service running?
sudo systemctl status wattrouter-mqtt.service
sudo journalctl -u wattrouter-mqtt.service -n 40

# 2. does the serial port exist and is it free?
ls -la /dev/ttyUSB*
sudo lsof /dev/ttyUSB0      # exactly one holder (the daemon), or none if stopped
```

Common causes:
- `ModuleNotFoundError: No module named 'paho'` → deps not installed for the system Python (see the Important note in Setup).
- `could not open port /dev/ttyUSB0` → the USB adapter was renumbered after a reboot (became `ttyUSB1`) or unplugged. Consider a stable `by-id` udev symlink and point `WR_PORT` at it.
- Port busy → another process (a snapshot/analysis script) holds the serial port. Only one process can own it.
- MQTT `Connection refused` → wrong broker host/port, or broker requires auth and credentials are unset.

**Energy dashboard has a gap.** The integration cannot reconstruct the load during an unrecorded interval. Check both raw sensor history and the service logs before interpreting a gap. Derived templates should report unavailable if required inputs are invalid; any energy recorded across an outage should be treated as uncertain.

---

## How the registers were found (method)

Possibly more useful than the results, because the same method finds more fields:

1. **Snapshot** all registers to files, timestamped.
2. **Energy via midnight reset.** The daily supplied-energy counter resets to 0 at midnight. A snapshot in the evening (high value) + one after midnight (0) → find the field that drops high→0 and is *not* a clock. The display-kWh ↔ raw pair gives the scale (here exactly 100 units/kWh).
3. **Phases via controlled load.** Switch a large known load onto one phase at a time and find the field that changes *only* in that snapshot and matches the display. A big isolated signature makes it unambiguous.
4. **SSR via diff.** Compare SSR-on vs SSR-off snapshots, narrowed to the SSR block, ignoring the changing trailing bytes.

Lesson: passively "find a monotonically rising field" yields tons of false positives (clocks, sampling counters, `0xFF` fill). What worked were **controlled experiments with a physical anchor** (reset, known load).

---

## Contributing

Values are from **one specific unit and firmware** — offsets may differ elsewhere. Verify on your own device with the same method (controlled load + known display value).

Wanted:
- **Power Sum** as a standalone field
- additional SSR / relay outputs
- resolving the SSR1 state ambiguity under **automatic** (surplus) operation — see `docs/REGISTER_MAP.md`
- confirmations on other models/firmware
- independent billing-meter comparisons, including strong PV generation and different load patterns

PRs and issues welcome. If anyone from **SOLAR controls** wants to chime in with corrections or a blessing, even better — the goal is a useful community integration.

---

## License

[MIT](LICENSE) — code and docs free to use, modify, and share.

The register map and protocol description are factual findings about device behavior. The code in `tools/` and the HA config are original work, MIT-licensed.
