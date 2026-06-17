# WattRouter ECO — Register Map

All offsets are raw byte offsets into the 199-byte response (header byte included). All multi-byte values are **little-endian**. `raw/100` means the value is stored in hundredths — i.e. 10 W per unit for power, 10 Wh per unit for energy. Sign convention matches the WATTconfig display: **+ production / − consumption**.

Confirmed on one unit (WATTconfig ECO 3.1.9.13). **Verify on your own device** — offsets may differ across models/firmware.

## Confirmed fields

| Quantity | Register | Offset | Type | Scale | Evidence |
|---|---|---|---|---|---|
| Power L1 | `1A90` | `0x19` | s16 | kW = raw/100 | SSR1 load on L1: raw −286 = −2.88 kW; otherwise ~ −0.2 |
| Power L2 | `1A40` | `0x91` | s16 | kW = raw/100 | hairdryer on L2: raw −153 = −1.55 kW; otherwise ~ −0.15 |
| Power L3 | `1A40` | `0xB9` | s16 | kW = raw/100 | load on L3: raw −139 = −1.40 kW; otherwise ~ −0.01 |
| SSR1 load power | `0E10` | `0xA5` | s16 | kW = raw/100 | 2 switch-ons: raw 220 = 2.20 kW; daytime auto 0.66–0.88 |
| SSR1 supplied energy | `0E10` | `0xBD` | u16 | kWh = raw/100 | daily; verified across 9 snapshots, midnight reset to 0 |
| SSR1 state | `0E70` | `0xBA` | byte | 0=off / 1=on | 1 during manual/test switch-on; see caveat |

**Layout notes:** SSR1 data is grouped in register `0E10` (load @ `0xA5`, energy @ `0xBD`). Phase powers are split: L1 in `1A90`, L2 and L3 in `1A40`.

## Caveats / unresolved

- **SSR1 state (`0E70:0xBA`)** was confirmed as `1` only during **manual/test** switch-ons (via the TEST ON button in WATTconfig). During **automatic** operation from real PV surplus at noon, this byte read `0`. So it may mean "manual/test on" rather than a universal "SSR active". A second candidate for a broader "SSR active" flag is **`0E80:0xBD`** (it read `1` in one daytime snapshot too). **Unresolved** — if you can capture a snapshot while the heater runs from automatic surplus and re-check both bytes, please report.
- **Power Sum** (L1+L2+L3 as a single native field) was not searched — not needed for this project, and for a no-inter-phase-compensation topology a single sum is misleading. (Compute import/export per phase instead.)

## Known decoys (do NOT mistake these for energy)

- `0180` / `0190` (around offset `0xBD`, u32): a sampling counter at ~800 Hz (16 samples × 50 Hz). Not energy.
- Block `06F0`–`07A0` (u32): an uptime clock ticking exactly 65536/s (1/65536-second ticks).
- `0780` around offset `0x32`: the high bytes of that uptime clock — looks like a slowly rising counter, but it's the clock.
- Large `0950`–`0980` regions: ring buffers / statistics, not cumulative meters.

These all "rise monotonically" and fool naive monotonic scans. Discriminate with a physical anchor (see method).

## How fields were found (method)

1. **Snapshot framework.** Read all registers to per-register `.bin` files, timestamped, with a labeled `reference.csv` (display values noted at capture time).

2. **Energy via the midnight reset.** The daily supplied-energy counter resets to 0 at local midnight. Take a snapshot in the evening (counter high, e.g. 8.49 kWh) and one after midnight (0). Search for a field that drops from a high value to ~0 **and is not a clock** (clocks keep rising across midnight). The (display kWh ↔ raw) pair gives the scale: here 849 raw ↔ 8.49 kWh = exactly 100 units/kWh. Cross-checked against all historical snapshots (raw/100 matched the display each time).

3. **Phases via controlled load.** Switch a large known load onto one phase at a time (≈1.5 kW on L3, a hairdryer on L2, the SSR heater ≈2.2 kW on L1). For each, diff the quiet snapshot vs the loaded one for the expected delta in kW (try scales ×1000 for W and ×100 for 10 W). Then `track` the candidate across **all** snapshots and confirm it moves **only** in the matching snapshot and matches the display. The big isolated signature makes it unambiguous; background noise on the other phases doesn't matter.

4. **SSR load/state via diff.** Compare an SSR-on snapshot vs a quiet SSR-off one, narrowed to the SSR block (`0E10`/`0E70`), ignoring the changing trailing bytes. Confirm candidates with `trackbyte`/`track` across all snapshots against the recorded SSR load column.

**Key lesson:** passive "find a monotonically rising field" produces thousands of false positives (clocks, sampling counters, `0xFF`-fill regions). What cracked it were **controlled experiments with a physical anchor** — the midnight reset for energy, and a known isolated load for phases.
