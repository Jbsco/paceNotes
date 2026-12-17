

## D11. Live strip from decoded telemetry (2026-12-17)

While a game sends telemetry, a strip at the top of the page shows gear, speed, engine speed, pedals, stage clock and, where a game gives stage length, progress through the stage. It hides again 3 s after the last value.

Field positions come from public descriptions of each format, and each value is checked against a plausible range. A reading with any value out of range is shown as received but not decoded. Captures are kept raw as D9 decides, so a position can be checked against them later.
