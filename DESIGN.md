

## D11. Live strip from decoded telemetry (2026-12-17)

While a game sends telemetry, a strip at the top of the page shows gear, speed, engine speed, pedals, stage clock and, where a game gives stage length, progress through the stage. It hides again 3 s after the last value.

Field positions come from public descriptions of each format, and each value is checked against a plausible range. A reading with any value out of range is shown as received but not decoded. Captures are kept raw as D9 decides, so a position can be checked against them later.

## D12. Runs logged from the stage clock (2026-12-17)

Assetto Corsa Rally's stage clock shows where a run starts and ends. It stands at zero before the start. A pause stops it with engine speed at zero. A finish stops it with the engine still running. Leaving a stage removes it. We read these patterns from captures of real drives in two event types.

A follower turns them into runs. A finish becomes a run with its time. Leaving a stage after 30 s or more becomes a run that did not finish. Car and stage come from the event last chosen in the game's save, or from placeholder rows when no choice can be read. When an import later finds a save record of that run, it adds its splits to the run and adds no second one.

Each run keeps a trace: one row for each 5 m driven, with clock, speed, pedals, steering, gear, engine speed and position. Pauses and stops are counted from telemetry and kept with the trace. Counts entered by a person stay separate, as D4 decides.
