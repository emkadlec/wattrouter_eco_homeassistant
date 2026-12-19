# Grid-import measurement and optional empirical calibration

## Findings from the December 2026 revision

A comparison of one winter week on a single WattRouter ECO installation against utility meter data showed:

- 671 aligned 15-minute intervals, of which 668 had complete valid phase-power data.
- Grid import from the original WattRouter-derived HA counter was approximately 6.1% lower than the billing meter over the matching study period.
- Integrating the signed phase readings again (left Riemann sum, separately by import direction) reproduced the original HA energy to about 0.001 kWh across the 668 clean intervals. In this recording, the small integration discrepancy could not explain the much larger billing-meter discrepancy.
- At low to moderate loads, the error resembled a roughly additive offset. At higher loads the original value could overestimate import. Errors were also different depending on whether L1 was importing.
- Certain discrepancies coincided with tank-heating periods. Temperature records alone do not identify the electrical load or demonstrate a causal mechanism. The physical cause is unresolved.

These observations are from one device, meter, wiring configuration, season and load mix. The dataset had limited PV generation. They do not establish device accuracy or a correction that applies to all installations.

### Validation within the recorded week

| Method | Mean absolute daily percentage error | Mean absolute error in 15-minute mean power |
|---|---:|---:|
| Original phase-based import | 6.13% | 102.84 W |
| Fitted global multiplier (about 1.065) | 0.75% | 87.96 W |
| Fitted piecewise model with L1 direction | 0.14% | 11.82 W |

For each model assessment, a day was held out and coefficients were fitted on the remaining days. For the piecewise model, the breakpoint was selected within the training days. Daily errors refer to matched valid intervals, including partial days when data was missing. The worst absolute daily percentage error of the piecewise model was about 0.33% within this cross-validation. These are historical validation results on a small dataset, not independent post-installation results or a guarantee of future performance. The shipped coefficients are the rounded fit to all the valid winter intervals.

## Model (example coefficients)

The phase inputs must be expressed in watts, with negative values for grid import. This example assumes the billing meter uses per-phase directional accounting.

```text
P = max(0, -L1) + max(0, -L2) + max(0, -L3)
offset = 124.51 W if L1 < 0, otherwise 55.68 W
weight = min(1, P / 200 W)
excess = max(0, min(P, 8150 W) - 2200 W)
estimated import = P + weight * offset - 0.08 * excess
```

The observed instantaneous import range was 200–8150 W. At lower loads the offset tapers to zero. Above 8150 W the correction itself is clamped. Both are conservative extrapolation choices that need validation. At zero import the estimate is zero. The change at zero L1 is a fitted directional effect, not a phase-meter calibration. No adjustment is made to export or the original house-consumption calculation.

Examples (total importing power and L1 direction):

| Original W | L1 importing? | Estimated W |
|---:|:---:|---:|
| 0 | No | 0.00 |
| 1320 | Yes | 1444.51 |
| 2200 | Yes | 2324.51 |
| 3680 | Yes | 3686.11 |
| 4000 | Yes | 3980.51 |
| 1000 | No | 1055.68 |

## Install only if useful for your own comparison

Choose one method below. Keep the existing raw MQTT, import/export, and energy entities. No change to device control is required.

### Method 1 — HA Helpers

1. Open Settings → Devices & services → Helpers → Create helper → Template → Sensor. Name it `Wattrouter Import Estimated Power`, set unit W, device class Power and state class Measurement. Copy the state template and availability template from [the example package](../homeassistant/import_calibration.yaml).
2. Create an Integral sensor named `Wattrouter Import Estimated Energy`. Use the estimated **power** as its source, Left method, kilo prefix, hours, precision 4 and a maximum sub-interval of 00:01:00. Verify that the result is in kWh. If the interface uses the same display name as the input sensor by default, rename the Integral entity to distinguish it.
3. Create two Utility Meter helpers named `Wattrouter Import Estimated Daily` and `Wattrouter Import Estimated Monthly`. Both use the new cumulative **energy** sensor. Choose Daily / Monthly respectively, offset 0, leave tariffs empty and disable Net consumption, Delta values, Periodically resetting and Sensor always available.

### Method 2 — HA package

Use [import_calibration.yaml](../homeassistant/import_calibration.yaml) as an optional package. If HA already uses `homeassistant: ... packages: !include_dir_named packages`, place it in that directory. Otherwise merge a package include into the existing configuration, following [HA's package documentation](https://www.home-assistant.io/docs/configuration/packages/). Check configuration before reloading/restarting HA. Do not also create the same helpers manually.

For either method, verify the actual entity IDs in Developer Tools → States. With area-based IDs or previously registered names HA may create different IDs. Adjust consumers of those entities accordingly.

### Dashboard comparison

Add a Manual card to a normal dashboard using [import_comparison_card.yaml](../homeassistant/import_comparison_card.yaml). Adapt IDs to match your installation. Set the two initially empty dates at the top of the template to the first full common day and full common month (ISO YYYY-MM-DD). The card suppresses daily/monthly differences until those dates. The original and estimated cumulative energy counters have different starting values; compare energy increments over identical intervals.

## Prospective validation

1. Keep Energy using the original grid-import source. The estimate must remain a separate measurement so the same import is not counted twice.
2. Collect at least 14 new days, including varying loads, and acquire corresponding billing-meter import (A+) data. Validate export (A−) separately.
3. Align time zones and interval boundaries. If the utility reports 15-minute average kW, multiply each interval by its duration in hours to get kWh. If it reports interval kWh directly, sum the energy. Treat start- and end-labelled intervals accordingly and account for DST/partial intervals.
4. Compare the HA daily or other same-period energy increments against the matching billing-meter totals. Exclude invalid or missing intervals from both sides; do not silently replace unavailable readings with zero.
5. Evaluate signed bias, absolute error and relative errors at daily and interval levels. Inspect high-load periods, import/export direction and data gaps. Repeat with substantial PV production before relying on the model year-round.

If the model fails to improve errors consistently, retain the original sources and investigate metering configuration or refit using separate training and validation periods. A fitted model is specific to its calibration data; even another ECO unit or firmware may behave differently. If the estimate does prove useful, plan the Energy source transition carefully to preserve historical statistics and avoid duplicate sources.

## Related implementation changes

Templates now explicitly check the numeric availability of each required input. The bridge publishes offline when a serial read fails, even if the MQTT connection remains active, and online after fresh data is read. These changes protect the distinction between missing data and measured zero; they cannot reconstruct energy during a data outage. Response integrity beyond the currently implemented checks and serial reconnect behavior should still be independently tested on hardware.

## Offline tests

The repository includes smoke tests for the sample templates, dashboard, integral/utility-meter wiring and MQTT availability transitions with a simulated serial device. Install Jinja2 and PyYAML into a Python virtual environment, then run from the repository root:

```bash
python -m pip install Jinja2 PyYAML
python -m unittest discover -s tests -v
```

These tests do not run the Home Assistant application or test serial hardware.
