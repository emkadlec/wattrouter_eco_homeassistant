# Changelog

## 2026-12-19 — Polling interval update

- Changed the default bridge polling period from 5 s to 1 s, matching the configuration used in the winter measurement study.
- Updated the README and systemd service example. Existing explicit `WR_INTERVAL` overrides remain supported; slower serial cycles may take longer than the target interval.
- Added an offline test for the default and override. Calibration coefficients and raw measurement paths are unchanged.

## 2026-12-19 — Import measurement revision

### Added

- Billing-meter comparison and documented cross-validation of the winter import discrepancy in [IMPORT_CALIBRATION.md](docs/IMPORT_CALIBRATION.md).
- Optional empirical grid-import estimate, cumulative kWh, daily and monthly counters, and a comparison card.
- Validation instructions for new data and seasons, with guidance for keeping the two measurements separate.
- Offline smoke tests for templates, comparison card, integration wiring and simulated serial availability.

### Changed

- Clarified when phase-based directional import/export arithmetic applies and why agreement with the WattRouter display does not establish billing-meter accuracy.
- Documented polling limitations and the unresolved physical cause of the discrepancy.
- Added numeric availability checks and bounded integration update intervals to the reference HA configuration.
- Set Utility Meter reset handling for persistent integration sources.
- Marked MQTT data unavailable during serial read failures and before the first successful sample.

### Preserved

- Original phase register locations, scaling, sign convention, MQTT entity identifiers and raw baseline calculations.
- Original import/export and house-consumption measurement paths. The optional estimate does not change device settings or control outputs.

## Earlier revision

- Reverse-engineered the WattRouter ECO read protocol and register map.
- Added MQTT discovery, serial snapshot and analyzer tools, a systemd service, and HA reference configuration.

See the Git history for details of the earlier changes.
