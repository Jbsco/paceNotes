

## D11. Live strip from decoded telemetry (2026-12-17)

While a game sends telemetry, a strip at the top of the page shows gear, speed, engine speed, pedals, stage clock and, where a game gives stage length, progress through the stage. It hides again 3 s after the last value.

Field positions come from public descriptions of each format, and each value is checked against a plausible range. A reading with any value out of range is shown as received but not decoded. Captures are kept raw as D9 decides, so a position can be checked against them later.

## D12. Runs logged from the stage clock (2026-12-17)

Assetto Corsa Rally's stage clock shows where a run starts and ends. It stands at zero before the start. A pause stops it with engine speed at zero. A finish stops it with the engine still running. Leaving a stage removes it. We read these patterns from captures of real drives in two event types.

A follower turns them into runs. A finish becomes a run with its time. Leaving a stage after 30 s or more becomes a run that did not finish. Car and stage come from the event last chosen in the game's save, or from placeholder rows when no choice can be read. When an import later finds a save record of that run, it adds its splits to the run and adds no second one.

Each run keeps a trace: one row for each 5 m driven, with clock, speed, pedals, steering, gear, engine speed and position. Pauses and stops are counted from telemetry and kept with the trace. Counts entered by a person stay separate, as D4 decides.

## D13. Look back at a sitting (2026-12-17)

The page shows the latest sitting with its runs, above the seat time map. `pace-notes lookback` and `GET /api/lookback` give that same document, so a session can read a sitting back to its driver.

Each run is set against the best finished run before it on that stage in that car. A run with a trace also gets figures: top speed, median throttle, share of its rows above 90 % throttle, brake applications, pauses and stops. Where an earlier finished run has a trace too, time lost or gained is given for each 500 m stretch. Stretches compare by distance driven, so another line through a corner moves a stretch's ends by a few metres.

A run belongs to a sitting when it starts between two minutes before that sitting's start and two minutes after its end.

We compute figures from a trace on its first read and keep them in memory, since a stored trace does not change.

## D14. Rally weekends from the save (2026-12-17)

While a rally weekend is under way, Assetto Corsa Rally's save keeps every driver's stage times. On each save write, the importer reads them. It matches each of the player's stages to a logged run by its time and puts those runs in one rally, in leg order. That rally is created when the first stage finds its run.

Beside each stage time the save keeps a time penalty in seconds. Each leg gets that penalty and its place among all drivers on that stage. The rally gets its place by summed times after its latest leg. Places and totals count penalties.

The save drops a weekend when it ends and never keeps standings for its last stage. That stage joins the rally as its last leg once the save stops keeping the weekend, with no place.

`POST /api/runs/ID/rally` puts any logged run in a rally, or takes it out, so a run keeps its trace and splits when it moves. A run put in another rally by hand stays there, and a place entered by hand stays.
