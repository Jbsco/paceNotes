# Design decision ledger

Each decision is dated and numbered. A reversal gets a new entry, never an edit.

## D1. GPL-3.0-or-later license (2026-12-17)

We chose GPL-3.0-or-later so that a derived panel stays open.

## D2. Scope and non-goals (2026-12-17)

paceNotes is a log of sim driving practice and a page that draws it. Each row records what was driven, changed or noted, entered on the page or through the API.

Non-goals:

- No coaching. The page draws what was entered and rates no driving.
- No telemetry capture in this phase. Stage times are typed on the page or sent through the API.
- No game built in. Games and their program names come from config.
- No account, and no listener outside the loopback address.

## D3. One process, standard library only (2026-12-17)

One Python process serves the page, a JSON API and the seat time watch with `http.server` and `sqlite3`. The page is plain HTML, CSS and JavaScript with no build step, and it fetches nothing from a network. We chose this so a checkout runs as it is and can be read in one sitting.

## D4. Rows are what was entered (2026-12-17)

No stored value is computed from another. Offs, spins and rolls left empty are stored as absent, meaning not counted. A clean rate counts only runs with counts. Gaps, bests and totals are computed when read.

Rows cannot be edited, except a change's verdict and a plan step's status and position. A mistake is deleted and entered again. A run that repeats game, car, stage and time within 12 hours is refused unless its sender marks it as a second run, since the page and a script may both record one run.

## D5. Seat time from a process watch (2026-12-17)

A watch reads process names every 15 s and compares them with each game's program names. A match opens a sitting, and each later match adds the time since the one before. A step longer than two watch intervals adds nothing, so a suspended machine adds no time. A program that returns within 120 s continues its sitting.

This measures time with a game open. We chose it because it needs nothing from a game and works for any game. Earlier time is entered as a dated sitting or as an undated total. An undated total counts in sums and has no day on the calendar. Steam's play time count is read from `localconfig.vdf` for display.

## D6. One API, with a command as its client (2026-12-17)

Page and command use one HTTP API, and the command adds no rule of its own. Each write needs the header `X-Pace-Notes: 1`. A request whose Host or Origin is not the panel's own address is refused, so another site's page cannot write. Each row stores who sent it.

The command never prompts. It prints tables, or one JSON document with `--json`. Errors read `error: <what>. fix: <what to do>`, with exit code 2 for no answer, 3 for a refusal and 4 for not found.

## D7. Page rules (2026-12-17)

- Changing values sit in fixed-width slots, so nothing moves when they change.
- Intervals a person may change are in a Timing dialog at page bottom, applied at once and kept by the service.
- Controls show only where they act. A picker with one choice is hidden.
- Faults show in one line at page bottom.
- Both colour schemes follow the system setting.

## D8. Look (2026-12-17)

Its look comes from rally cars of the 1970s to early 1990s: flocked black dashboards with orange illumination, twin trip meters with digit drums, engraved switchgear and three-band stripes. A trip meter of total and seven-day seat time is the page's one bold element.

Orange marks data and the main action only. Calendar squares use one orange ramp of four steps in each colour scheme, checked for step order, step size and contrast against its surface. Fonts are named with fallbacks, and none ships with the page.

## D9. Telemetry kept raw first (2026-12-17)

This entry replaces the telemetry non-goal of D2.

Telemetry reaches paceNotes as UDP datagrams on the loopback address. DiRT Rally 2.0 sends them itself. Assetto Corsa titles publish shared memory pages instead, so a small bridge program runs beside such a game and sends each page unchanged behind a 12-byte header.

paceNotes counts datagrams and keeps each one unchanged in gzip files under its state folder, up to a size limit. Decoders are written against kept captures, where each field can be checked against what was driven.

Under Wine or Proton, the bridge must join its game's own Wine server. paceNotes reads the game's process for its Wine program and environment, and starts the bridge with those, inside the game's container when it has one. It tries each way in turn and remembers the one that worked.

## D10. Imports from files that games and Steam keep (2026-12-17)

Steam's process log and a game's save already record past sittings and stage results. The service reads them on a timer and adds rows, so less is typed.

- Each imported row names its source and keeps a key to its origin. Deleting such a row keeps its key, so no later import brings it back.
- Logged sessions become sittings only where no seat row of their game overlaps them, so the watch and the log never count one sitting twice.
- Saved stage records are found by a pattern of fields, each one checked: rows numbered in order, rising times, steps that match, two zeros and a plausible date. Candidates that fail a check are skipped.
- Imports never edit or remove a row entered on the page or through the API.

## D11. Live strip from decoded telemetry (2026-12-17)

While a game sends telemetry, a strip at the top of the page shows gear, speed, engine speed, pedals, stage clock and, where a game gives stage length, progress through the stage. It hides again 3 s after the last value.

Field positions come from public descriptions of each format, and each value is checked against a plausible range. A reading with any value out of range is shown as received but not decoded. Captures are kept raw as D9 decides, so a position can be checked against them later.

## D12. Runs logged from the stage clock (2026-12-17)

Assetto Corsa Rally's stage clock shows where a run starts and ends. It stands at zero before the start. A pause stops it with engine speed at zero. A finish stops it with the engine still running. Leaving a stage removes it. We read these patterns from captures of real drives in two event types.

A follower turns them into runs. A finish becomes a run with its time. Leaving a stage after 30 s or more becomes a run that did not finish. Car and stage come from the game's save, or from placeholder rows when the save gives none (D38, D58). When an import later finds a save record of that run, it adds its splits to the run and adds no second one.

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

## D15. Fields filled after entry (2026-12-17)

This entry extends D4 and D10.

Some fields of a run are not known when it is logged. An import may fill them while they are empty: splits from a save record of that run, and rally, leg, penalty and place from a weekend's standings. An import never replaces a value that was entered.

A person may put a run in a rally, take it out, and record a rally's place, since no file keeps a weekend's last result. Times, cars and stages of a row still change only by deleting it and entering it again.

## D16. Standing game is no finish (2026-12-17)

This entry extends D12.

A game that hangs in mid-stage also stops its clock with engine speed above zero, and the bridge keeps sending that last page. A finish therefore needs new pages while the clock stands: the page counter of the graphics page must move on. Captures of six real finishes all show it moving.

## D17. Deleted rows keep their imports out (2026-12-17)

This entry extends D10.

Deleting a sitting or a finished run also keeps out what an import would put in its place. For a sitting, that is a Steam log session over its hours. For a run, it is a save record of that run. This applies to rows entered by hand and to sittings logged by the watch. A leg taken out of a rally by hand stays out until it is put back by hand.

## D18. Units are a setting of the page (2026-12-17)

Rows, the API and the command stay metric: metres, kilometres and km/h. The page converts distances and speeds when it draws them, and a control in its header switches between metric and imperial. Metric is its default, and a browser keeps its own choice.

## D19. One Settings dialog (2026-12-17)

This entry replaces the Timing dialog of D7 and the header control of D18.

One Settings dialog at page bottom has every choice a person may change: scheme, colours, colour vision, units and timing. Scheme, colours, colour vision and units are kept by each browser. Timing is kept by the service, since it changes what the service does.

Colours come in three sets, each for a light and a dark scheme: amber, green and blue. Each set has its own accent, ramp of four steps, illumination colour for the live strip and three stripe colours. `look.js` has them in one table and sets them as variables before the page draws.

Colour vision has three modes. Standard uses green and red for gains and losses, throttle and brake. Red-green uses blue and orange, and blue-yellow uses teal and red. In both of those modes a run's line is drawn in ink, so only two hues carry meaning. A test checks every palette: text contrast of 4.5 to 1, ramp order, and separation of each pair under the colour vision its mode is for.

## D20. Fourth colour set and a sample in Settings (2026-12-17)

This entry extends D19.

A fourth set, Tricolore, has a red accent with green, white and red stripes. Its run lines are drawn in ink in every colour vision mode, so red keeps one meaning in its charts.

The Settings dialog shows a sample of the chosen colours: stripes, live strip figures, ramp, run lines with throttle and brake, a gain and a loss. Each choice changes that sample and the page at once.

## D21. Page fills its window (2026-12-17)

The page uses its window's full width. Sections are placed in one, two or three columns. Their order stays fixed, and each column takes a run of neighbouring sections.

Column count comes from window width and from each section's least width, so no table needs sideways scrolling in its column. Sections are split between columns by a fixed nominal height for each, never by a measured height. A new row or an open trace therefore moves no section to another column.

A run's trace keeps its map beside its plots at every width above 440 px, with that map sized as a share of the width. Long text of a run or a change is on a line of its own under that row, and plan steps reflow by their column's width.

## D22. Sections arranged by the person (2026-12-17)

This entry extends D19 and D21.

Each titled section has a button beside its title that collapses it to that title. The Settings dialog lists every section with its place in the order and one of three states: shown, collapsed or hidden. Order, collapsed sections and hidden sections are kept by each browser.

Hidden sections leave the column split of D21, and the rest are split again. A collapsed section keeps its place in its column, so collapsing one moves no other section to another column.

## D23. Service runs from a system folder (2026-12-17)

Service, page and command read their files from their own folder and write only under the config and state folders. They run unchanged from a checkout or from a system folder such as `/usr/lib/pace-notes`.

Steam runs a game inside a container that shares the home folder and has its own `/usr`. A bridge program outside the home folder is copied into the state folder at service start, and that copy is started. A copy is made again when its source's size or time differs.

A release has a `VERSION` file beside the service. Its text is in `GET /api/state` and in the page's footer. A checkout has no such file and shows no version.

## D24. Releases and an AUR package (2026-12-17)

A release is one tarball built by `packaging/release.sh`: service, page, command and example config in one folder, the bridge program built with zig, the user unit, the install document and the licence. `packaging/files.sh` lists those files once, for that script and for `packaging/changed.sh`. A test compares that list with the files the service serves and imports.

Workflow `Release` tags and publishes a release for a merge to `main` only when a listed file changed since the last release. A change to documents, tests or workflows makes no release. Versions start at v0.1.0 and each release raises the last number.

The AUR package `pace-notes-bin` installs that tarball under `/usr/lib/pace-notes`, with the command in `/usr/bin` and a systemd user unit. It builds nothing, so it needs Python alone. Workflow `AUR` updates it each night when the latest release is newer than the packaged one and a listed file changed between them.

Both workflows do nothing until a repository variable turns each on.

## D25. Hosted runners by default (2026-12-17)

Workflows `Style` and `Tests` run on GitHub-hosted runners with Python 3.11 to 3.14, and run a pull request from a fork. Three repository variables change those defaults: `RUNS_ON` for another runner, `PYTHON_VERSIONS` for other versions or the runner's own Python, and `FORK_PULL_REQUESTS` set to `skip` to leave fork pull requests out.

A repository that uses a self-hosted runner sets those variables. With none set, no file here names such a runner.

## D26. Release line set by a variable (2026-12-17)

This entry extends D24.

`packaging/next-version.sh` gives each release its version. Repository variable `RELEASE_LINE`, such as `0.2` or `1.0`, names the version line of the next releases. Its first release is v0.2.0 or v1.0.0, and each later one raises the last number. With no such variable, the line of the highest tag goes on.

## D27. Update from the page (2026-12-17)

The service looks for a newer version every 6 h by default, and the page shows a button when one waits. That interval is a timing setting, and 0 turns every such request off. No offer shows while a game runs, and no restart happens then.

A checkout is compared with `main` of its origin after a fetch. A click moves it forward to the offered commit and no other, checks that the new code compiles, and takes that move back when it does not. Then the service runs again in place. Only the page may ask for this, and a checkout that cannot move forward gets the command to run by hand.

A package install cannot replace its own files, since that needs root. Its package writes a `SOURCE` file that names it, and the service asks the AUR for that package's version. The page shows the update command. Once the files on disk have another version than the running service, it runs again in place.

The state document has the service's start time. An open page loads again when that time changes, so page and service stay one version.

## D28. Every run of a stage at once (2026-12-17)

The trace frame has a switch between one run and all runs. All runs means every traced run of that stage in that car, since times in another car say little about a line.

The stage is cut into 100 m stretches. Each stretch has its best time over those runs and its typical time, which is their median. A median leaves one crash out, so a tall bar marks a stretch that costs time run after run. Runs that did not finish count for each stretch they reached.

The best times of every stretch add up to a time that no run has set yet. The frame shows it beside the best run's time, with the three stretches that have most to gain.

## D29. Runs from DiRT Rally 2.0 (2026-12-17)

DiRT Rally 2.0 says in its own datagrams when a stage is done and what its time was. The service takes that time as the game shows it, cut to whole milliseconds, and needs no rule of its own for a finish. A stage that is left, or started again, becomes a run that did not finish.

The game adds penalty time to its stage clock in one step, such as 10 s for a jump start. A step of the clock larger than the time between two datagrams is kept as a penalty. A run's time is its driven time, and its trace has no such step, so stretches of one run compare with those of another.

A roadside repair adds 30 s, and the game sends nothing for about 1.6 s while it does. So a step counts at any time between its two datagrams. Datagrams lost on the way add nothing, since the clock then moves by that same time. Reading a kept capture again corrects a run that was logged with a penalty in its driven time.

Those datagrams name no car and no stage. A car is known by its top engine speed, idle speed and gear count, and a stage by its length. Each gets a placeholder name at its first run, and a person names it once. That name stays with those figures, so later runs join it.

Position is in every datagram, so a run's trace has its map.

## D30. Names for DiRT Rally 2.0 from a list (2026-12-17)

This entry extends D29.

`names_dr2.py` lists that game's stages by length and start position, and its cars by top engine speed, idle speed and gear count. Both tables are from dr2_logger under the MIT licence, whose notice is in that file. A run takes its stage and car names from that list, so a person names nothing for listed content.

Some cars share one engine and gear count. Such a run is named for all of them, joined by "or", and a person may rename it. Content that is not listed keeps the placeholder of D29.

Those tables give engine speed in radians a second. The live strip and each trace now show it in revolutions a minute.

## D31. Sample data, a demo site and an end to end gate (2026-12-17)

`tools/sample.py` builds a database of invented driving: eleven months of sittings, runs that get quicker, rallies, a plan, changes and notes. Its stages are invented roads, and each trace is a run of such a road at a speed its bends allow. One seed gives one history, whatever the day of the week, and its dates end on the day of the build.

That database has two uses. The end to end gate starts the service on it and opens the page in headless Firefox: sections, a trace, the all runs view, a collapsed section, Settings and a write. `tools/demo.py` builds a static site from it: the page's own files, each answer the page asks for as a file, and a script that gives the page those answers.

The static site only looks. Its state says read only, and the page then hides each control that writes. The same switch serves any reader that may not write. The site shifts its dates to the day it is opened, and plays a live strip from one trace.

The gate checks that static site too, so a release publishes a site that was opened and used in a browser first.

## D32. Fork pull requests and a self-hosted runner (2026-12-17)

This entry extends D25.

A pull request from a fork runs its own workflow files and scripts. Where repository variable `RUNS_ON` names a runner, that runner may be a person's own machine. Gates then skip such a pull request unless `FORK_PULL_REQUESTS` is `run`. With no `RUNS_ON`, gates run on GitHub-hosted runners and fork pull requests run too.

## D33. Fourth review (2026-12-17)

A fourth independent review read pull requests 48 to 64 and named ten faults. Each was confirmed in code and has a test.

- DiRT Rally 2.0: a run ends as not finished when stage or car changes, and a race of several laps is not followed. A run also ends 15 s after its game closes, or after 10 min with no datagram.
- All runs view: runs are lined up by nearest point on the best run's path, so time spent going back stays in its own stretch. A trace counts only for stretches it covers from start to end, and the time to gain sums the best run's own time over best time stretch by stretch. Stretches run to the end of the longest trace, so a run left after 0.7 km does not cut the view of a finished 10 km run. Stretches one trace covers show the best run's speed and no heat.
- Names: a car or stage first known by its figures takes the code of a list entry found for it later. A name a person gave stays.
- Page files are read at start, so a page and its service are one version. A failed All runs view goes back to one run.
- Updates: one that runs out of time in its compile check takes its move back. An error in a check no longer ends later checks.
- Gates skip fork pull requests where a runner variable is set, as D32 says.

A capture that ends with a run open is not closed on replay. A capture file ends after 10 s of silence, so such a run may go on in the next file.

## D34. Demo site from main (2026-12-17)

This entry changes D31.

Workflow `End to end` publishes the demo site to GitHub Pages after each run on `main` that passed. That site is the one the gate opened in a browser, kept as the run's artifact. A release is not needed to show the page. The site's footer names the commit or release it was built from.

## D35. Other devices on the network (2026-12-17)

The service listens on a second address when the config names one: this machine's address on its local network. It never listens on every interface. A machine with a VPN then serves only its own network, and an address that is not this machine's leaves the panel on loopback with a fault in Settings.

That listener checks each request's Host header against its address and named host names, as the loopback listener does for its own. Its page is read only by default, and its state says so, so the page hides each control that writes, as D31's demo site does. `lan.writes` lets other devices change rows. Updates are applied on the machine itself only.

Other devices are often phones on a busy network. Answers over 1 kB go gzip compressed to a client that accepts it. A pairing code was left out: rows here are practice records, and the host is where they are kept.

## D36. Live strip at its display's rate (2026-12-18)

The page asked for live values every 100 ms. On a 144 Hz display, 7 % of frames then showed a new value, and the strip trailed its game by about 62 ms. Each figure here is from headless Firefox at 144 Hz, on a capture of Assetto Corsa Rally replayed at its recorded pace.

The service now sends each reading as it arrives, on one event stream at `GET /api/live/stream`. Assetto Corsa Rally gives speed, engine speed, pedals and gear about 100 times a second, and its clock 20 times a second. DiRT Rally 2.0 gave all of them about 87 times a second. A clock reading waits up to 20 ms for the next fast reading, so both leave in one packet.

Each animation frame draws a moment shortly before now, on a line between the two readings around it. That moment trails by the widest recent gap between readings, how late readings have lately come, and 2 ms. A display faster than its game then still moves on every frame. Under that replay, 98 % of frames showed a new value, and the strip trailed by about 20 ms. With each event delayed at random by up to 30 ms, motion stayed as smooth and the strip trailed by about 50 ms.

A clock that stands, steps back or jumps ahead is drawn as sent. Times between a penalty's two clock readings are times its game never showed. Bars are scaled by a transform, which needs no layout. Engine speed is written to 10 rpm, since nobody reads a last digit that changes every frame.

A stream of 100 readings a second is about 4.9 kB/s in 99 packets. An answer to the old request was about 0.7 kB, ten times a second. An open page costs the service about 0.2 % of one core in both forms. Each reading is about 40 bytes of text inside 66 bytes of Ethernet, IP and TCP headers, so a shorter encoding would save little. Timing "Live values" caps readings a second for every page, which is what lowers a slow network's load.

We chose an event stream over a WebSocket because the page's content policy and each listener's Host check cover it unchanged, and `curl -N` reads it. The demo site plays a drive of 100 readings a second through that same drawing code. `tools/drive.py` sends that drive to a service as telemetry, and the end to end gate checks the strip with it.

## D37. Course so far in the live strip (2026-12-18)

Both games give the car's position: x and z of each DiRT Rally 2.0 packet, and of each Assetto Corsa Rally graphics page. The service keeps one course per game from it, a row of x, z and km/h for each 5 m. A jump of over 50 m or a clock that steps back starts another course, as a restart or a new stage gives one. A course at 8000 rows, 40 km, goes on with its later half.

Each stream sends new rows as they are added, and its first event of a course has every row so far. A page opened mid-stage then draws the whole course at once. Readings carry the car's place about 20 times a second, and the page draws it between its two latest samples, as D36 does for other values. On a replayed capture of each game, a stream grew from about 4.9 kB/s to 5.4 kB/s for DiRT Rally 2.0 and 5.5 kB/s for Assetto Corsa Rally.

The page draws the course on a canvas. Each stretch takes one of four strip colours by its speed against the fastest so far, as the run trace's map does. Drawn stretches stay on a second canvas, so each frame copies that canvas and draws the newest stretch and the car over it.

The view moves only once the course leaves 94 % of it, and then gives the course 35 % more room. In headless Firefox at 144 Hz, a frame took 0.04 to 0.08 ms with 200, 3200 or 8200 rows. While the view moves, for about a second, each frame draws the whole course again: 1.4 ms with 3200 rows.

The course sits beside the live values, which stand in two rows. Larger opens it wide below them, at 320 px high, and the browser keeps that choice for each device.

## D38. Stage of an Assetto Corsa Rally run (2026-12-18)

A run on Hafren South was logged twice: by telemetry as Hafren North and by the save import as Hafren South, with one time. Telemetry had named it from the last stage and car named in the game's save, which the game had not changed. The save import found no run of that car, stage and time, so it added one.

The save keeps a record of each free practice run with its stage, car, time and start. A run that telemetry ends now takes car and stage from that record where the save has it. Where it does not, the stage comes from earlier finished runs whose traces start and end within 30 m of this one's, with lengths within a tenth. Those runs must all name one stage.

The last stage named in the save is used only when neither gives a stage. A save record that comes later, with the time and start of a telemetry run, sets that run's car and stage and adds no run.

## D39. Offs, spins and rolls from telemetry (2026-12-18)

Both games give the car's attitude. Assetto Corsa Rally's physics page has heading, pitch and roll in Assetto Corsa's layout, and velocity in world axes. DiRT Rally 2.0 gives the car's right and forward directions as unit vectors, with its velocity. Each reading now has a slip angle, between where the car points and where it travels, and a tilt from upright.

On one Assetto Corsa Rally stage, slip read 2.8 degrees at the median and 7.4 at the 90th percentile above 40 km/h. Velocity pointed along the travel between positions, within 0.2 degrees at the median. On one DiRT Rally 2.0 stage, slip read 4.6 degrees at the median and tilt stayed under 15 degrees. The physics page's count of tyres off the track stayed at zero in Assetto Corsa Rally.

The follower counts a roll when tilt passes 70 degrees, and again only after the car is back under 30. It counts a spin when slip passes 90 degrees above 30 km/h. It counts an off when the car moves over 10 m between readings while under 5 km/h, as a game's recovery does. That jump is no distance driven. Incidents within 3 s of each other count once.

One stage had a roll near its start and a tree near its end. Tilt reached 109 degrees and came back, and the follower counts one roll. At the tree, speed fell from 94 to 15 km/h in one 54 ms step, tilt stayed under 24 degrees, and slip reached 163 degrees under 30 km/h. A recovery then moved the car 40 m. The follower counts one off and no spin there.

Offs that the car drives back from leave no mark in either game. A run's counts can be set by hand from its Counts button or `pace-notes run counts`, and telemetry only fills counts that no person gave.

## D40. Heading against travel (2026-12-18)

D39 gave each reading a slip angle for spins. Each trace row now keeps it too, as its eleventh column, rounded to 0.1 degree, or empty below 2 m/s. A row with a slip angle and no place keeps empty places, so the column stays eleventh. Traces from before have ten columns or fewer and show no such band.

Sliding is the share of a trace's rows over 10 degrees. Rows lie 5 m apart, so that is the share of the distance. On one Assetto Corsa Rally stage driven with no handbrake, slip read 2.8 degrees at the median, and its Sliding was low. We chose a share over 10 degrees in place of a mean, because a mean hides a few hard slides among many straight metres.

For All runs, each stretch gets its typical slip: each run's mean slip through that stretch, then the median over runs, as typical times are. A median over all rows of all runs read lower, because a slide that covers half a stretch is fewer than half its rows.

Rings mark stretches of 10 degrees or more on the map, over the colours of time to gain, so a ring on a dark stretch is time lost while sliding. We kept rings apart from colours because one path cannot show two values in one colour scale, and a second axis on the stretch chart would mislead.

The sample data gives each trace a slip that grows with cornering load, and more at the trouble spots of slower runs. Its demo then shows rings where its runs lose time.

## D41. Library of lessons and drills (2026-12-18)

The panel includes a library of lessons, drills and setup lessons in `library.json`, beside the program. Each item has an id, a kind, a category and subcategory, a level from 1 (first drives) to 5 (realistic training), a title, what to do, and a rule for when to move on. Some name the drive types they suit.

We wrote each rule as something the panel can show where it could: clean runs, a time within a share of the best, coasting or Sliding in a trace, brake applications at a marker, a change with a verdict. Setup lessons say which way a change moves a car and ask for one change at a time, since games differ in what they let a driver change. Driving items follow common rally technique: threshold and trail braking, left-foot braking, weight transfer, pace notes and stage risk.

The service reads the library at start and checks each item, and `GET /api/library` serves it. A plan step from the library keeps that item's id in `plan.lesson` and takes its title, drill and rule unless the request gives its own. The page opens it in a dialog with categories that fold, filters for level and kind, and a search. Read only devices and the demo site can read it and add nothing.

## D42. Regimens (2026-12-18)

A regimen is a titled list of plan steps. Some are included, in `library.json`, each naming library items in order with a level and, for drive-type courses, the drive types it suits. A person saves others from the plan, kept in table `regimens` with each step's lesson id, title, drill and rule.

Applying a regimen adds its steps to the end of the plan, for a game and car when given, as library steps where they name a library item. We chose adding over replacing the plan, so a regimen never removes a step a person wrote.

Export writes a document with `"paceNotes": "regimen"` and `"version": 1`, a title, a text and the steps. The page builds it in the browser, so the demo site and other devices can export too, and `GET /api/regimens/ID/export` gives the same document. Import takes that document as a file, as pasted text or through `POST /api/regimens/import`. It checks each step, keeps library ids that this panel knows, and drops others while keeping the step's own text. Sharing is by file: the panel has no account or server to share through.

## D43. Which runs fill a plan step (2026-12-18)

A plan step's calendar showed every run of its car. It now shows the runs its setting picks, kept in `plan.which`: its game and car, then a stage, every run or only finished or clean ones, runs under a stage time, and runs since the step was added. Clean means finished with no offs, spins or rolls counted, as the panel's lamps count it. A step that names a game but no car shows that game's runs.

A step from the library counts runs from when it was added, so its calendar shows practice for that step alone. Library items where a clean or finished run is the point say so in their own `which`, and the step takes it. A regimen keeps each step's setting without its stage, since stage numbers belong to one panel.

The page picks the runs from its state, so a change shows at once on every device. The Runs button on each step edits it, and `pace-notes plan runs` and `POST /api/plan/ID` with `which` do the same.

## D44. A library a person arranges (2026-12-18)

Items of a person's own are kept in table `lessons`, with the fields of a shipped item, and served as items with id `own-N`. A person edits and deletes only their own. Shipped items stay as `library.json` has them, so a release can change their text.

Table `placements` keeps, for any item, another category and subcategory, and whether it is hidden. `GET /api/library` gives each item in the category it shows in, marked `moved` or `hidden`. Moving an item back with empty names removes its new category. A hidden item keeps its place, and the page leaves it out until its Hidden box is ticked.

Plan steps and regimens take `own-N` ids as they take shipped ones. A regimen exported with an item of a person's own keeps its text, and a panel that does not know that id keeps the step without it.

## D45. Time lost to incidents (2026-12-18)

The follower now marks each incident it counts with its stage clock, its kind and the distance driven, and the trace keeps those marks in `traces.incidents`. Marks are found in a trace by clock, not by distance, because a trip off the road adds distance that is not part of the stage. A capture read back fills the marks of a run that has none, and never changes marks already kept.

An incident's stretch starts where the car fell below 85 % of the usual speed before it, and ends where the car is back at 90 % of it, at most 500 m or 60 s after.

Its cost is the time the run took through that stretch less the usual time. Usual speed and time come from the fastest other finished run of that stage in that car with a trace, followed along its path, as All runs does. Without such a run they come from the run's median speed 200 m to 30 m before the incident. Incidents whose stretches meet count once. A roll or a spin can be marked while the car is still at speed, and then has no stretch of its own. It counts with a next incident within 100 m.

We chose a reference run over a run's own speed where one exists, because a run's speed before an incident says nothing of the corner after it. On two runs of one stage, one clean and one with a roll and an off, the gap between them stepped by 4.8 s at the roll and 17.8 s at the off. The stretches found the same figures, and moving both shares by 0.05 changed them by under 0.6 s. The run's own speed gave 6.8 s and 13.9 s.

The trace's summary gives each cost, the trace shades each stretch and labels it, and the map rings each place. The stage chart draws a dashed line from a run's time down to its time without incidents. `pace-notes run incidents` prints the same.

The sample data gives some of its runs an off or a spin that nearly stops the car, costing no more than that run's gap to its best, so its demo shows the costs.

## D46. One stage across cars (2026-12-18)

A stage's car list offers All cars once the stage has runs in two or more cars. In place of the stage chart, a table lists each car, fastest first, with its runs, best and latest time, gap from the fastest car's best, and seconds lost to incidents. A bar in the gap column is scaled to the slowest car's gap, and a small line shows each car's best time after each finished run, faster lower as on the stage chart. Each row's Chart button opens that car's own stage chart.

We chose a table with one small line per car over one chart with a line per car. Each palette has one series colour, and a colour for each car would need a categorical set checked for every palette, scheme and colour vision setting. A row per car also reads the same with two cars or nine.

The trace under the table lists the runs of every car with the car's name, and starts with the fastest car's best traced run against the next car's. Its gap band then shows where one car gains on the other along the stage.

The page builds the table from the state it already has. `GET /api/stages/ID/cars` gives the same figures for commands, and `pace-notes stage cars` prints them.

The sample data gives the Alpine A110 traces on the Lancia Fulvia's stage, on the same road and with more grip and power, so its demo can set one car's run against the other's.

## D47. Sector times (2026-12-18)

Assetto Corsa Rally's save keeps the split times of each stage record, and the panel has stored them since its first import. DiRT Rally 2.0 sends a sector count as float 48 of its packet. On one 11.5 km stage it stepped from 1 to 7 at each eighth of the stage's length and went back to 0 after the finish. Floats 49 and 50 held the times of the first two sectors only.

The lap follower now keeps the driven time at each step of that count as a run's splits, so every sector has a time. A capture read back fills the splits of a run that has none.

A stage's sector times come from its finished runs with splits. Runs count only with the number of splits that most of the stage's runs have, since a run joined mid-stage or a save from another layout would not line up. Each sector is the time between two splits, with the start and finish as the outer ones.

The table under a car's stage chart lists its latest runs with each sector as the seconds over the best time through it, and the best in full. A row of best sectors adds them up, and the line under it gives how far under the best run that sum is. We chose seconds over the best because the question a driver asks of a sector table is where time went, and a column of full times hides a 0.4 s loss.

All cars adds each car's best sectors, set against the best of all cars in each sector, so a car's strong and weak parts of the stage stand out.

`GET /api/stages/ID/splits` gives the same figures for one car or all, and `pace-notes stage splits` prints them. The sample data gives each finished run splits: from its trace where it has one, and from its stage's traced profile with a little noise where it has none.

## D48. Done marks in the library (2026-12-18)

Table `completions` keeps one done mark per library item, with its time and the plan step that set it, if one did. A plan step from the library marks its item done when the step becomes done. When that step stops being done, the mark it set goes, and a mark set by hand stays. We chose this so that a step marked done by mistake leaves no mark behind, while a person's own word on an item is never undone by the plan.

The library view ticks each item that is done and gives the day, with "with its plan step" where a step set it. Its Done and Not done buttons set and clear a mark by hand. Each category and subcategory counts its done items, regimens count their done steps, and a filter shows items that are done or not done. Read only devices and the demo show the marks with no buttons.

Clearing every mark takes a confirmation in each place: the page asks in a dialog that says how many items are marked, `POST /api/library/reset` needs `confirm` set to `reset`, and `pace-notes library reset` needs `--yes`. Plan steps keep their status. Deleting an item of a person's own deletes its mark.

The page fetches the library again whenever the panel's data changed since its last fetch, so a step set to done in the plan shows in the library at its next opening.

## D49. Going backwards (2026-12-18)

A trace row counts as going backwards when the car moves at 2 km/h or more in reverse gear, or rolls with its heading over 135 degrees from its travel under 30 km/h. The second case catches a car rolling back after a spin with a forward gear still in. Above 30 km/h such a heading is a spin, as D39 counts it. A stretch of such rows counts once, and its distance is the distance between those rows.

In ten Assetto Corsa Rally captures, reverse gear came up only with the car standing still, in menus and at the start, so the panel's runs so far count none. Traces from before D40 have no heading, so only reverse gear counts for them.

The trace's summary says how often and how far the car went backwards, where it did. The look back has a Backwards column, and `pace-notes lookback` prints it. The sample data backs each car out of its offs in reverse gear, so the demo shows the count.

## D50. Runs name their plan step (2026-12-18)

Each run keeps the plan step it was driven for in `runs.step`. A new run from telemetry, or one logged by hand with no step given, names the plan's first active step whose game and car fit it, or a step that names neither. A run read back from a capture names none, since it was driven before. A person chooses another step or none in Log a run, with a run's Step button or with `pace-notes run step`. Deleting a step leaves its runs with none.

A step without a car or stage counted every run of its game before, so a drill for any car had no calendar of its own. Once any run names such a step, its calendar counts only the runs that name it. Steps with a car or a stage count their runs as before, and runs that name them too. We chose this so a general drill gains a calendar as soon as runs are driven for it, with no change to the calendars of steps that name a car.

## D51. Storage view (2026-12-18)

A Storage button beside Settings opens a dialog that lists each place the panel keeps data: the database, the captures folder, the Settings intervals, the config and the capture limit. Each has its path, its size and a button that copies the path. It gives the database's rows by table, and a bar for the share of the capture limit in use. `GET /api/storage` gives the same figures.

The capture limit set there goes in `storage.json` beside the database and replaces `keep_mb` of config while that file is there. We kept it out of the config file, since that file is a person's own and the page writes nothing into it. A new limit removes the oldest captures above it at once, never a file still being written. Where a lower limit would remove captures, the page names how many and how large they are and asks first.

Captures download one at a time from the dialog, as files. A device on the network that may only look sees the sizes and paths with no download links, and the service refuses it a download, as it refuses that device every change.

## D52. Backups (2026-12-18)

A backup is one `.tar.gz` file with a `manifest.json` of `"paceNotes": "backup"` and `"version": 1`, a copy of the database made with SQLite's online backup, `timing.json`, `storage.json` and the config where they exist, and the captures under `captures/` where asked. Captures are optional because they are most of the panel's size, about 125 MB against a 0.4 MB database on one panel. A capture still being written is left out.

Import checks the file before it changes anything. Every member must be one of those names, the manifest must be there, and the database must pass SQLite's integrity check and have a runs table.

Only then does the panel write a backup of its data from before into `backups/`, copy the new database over the open one with SQLite's backup, and add the tables and columns this version has. Settings intervals and the capture limit come from the file. Captures are added where this panel lacks them, and none are removed. The config file stays as it is, since it names this machine's paths and games.

The page asks before an import, with the file's name and size and where the data from before goes. `POST /api/storage/restore` takes the file as its body, up to 20 GB, and the service writes it to the state folder in pieces as it comes. Backups kept before a restore download from the dialog. A device that may only look gets neither export nor import.

## D53. Deleting stored files (2026-12-18)

The Storage dialog deletes captures and backups kept before restores. Captures get a box each and one Delete button for those selected, and each kept backup gets its own Delete. Both ask first, with how many files go and how large they are. `POST /api/storage/delete` takes their names, refuses a capture still being written, and deletes nothing when any name is refused.

Rows already go one at a time with their own Delete buttons, and those ask too. We left out removing old traces, since on one panel the database is 0.4 MB against 125 MB of captures, so traces are not where the space is. Runs and traces made from a deleted capture stay, as they are kept in the database and not read from captures.

## D54. Calendars of seat time, changes and notes (2026-12-18)

A plan step's calendar counted runs only, so a step about seat time, the rig or setup had none, or one of runs that measured nothing it asked for. Its `which` now takes `fill`: runs, seat, changes or notes, with `kind` setup or rig for changes. Runs stays the default, so steps saved before keep their calendars.

Library items name their source in the `which` they already pass to a step. Regular seat time, Breaks between runs and Structure of a sitting count seat time. Force feedback, wheel rotation and brake pedal count rig changes, most setup lessons count setup changes, One change at a time counts both, and drill blocks and weekly reviews count notes. `docs/library.md` names each source.

Seat time is drawn in minutes a day with the steps of the seat time calendar of the page, and changes and notes by their count a day. Each calendar keeps to the step's game and car where a row names one, and to the days since the step was added where it says so. The summary line under a step gives the time in the seat and the sittings, or the changes and how many have a verdict, or the notes. The Calendar button sets the source, and `pace-notes plan runs --fill` does the same.

A new run names only a step of runs, so an active step of seat time with no car does not collect the runs of every car.

## D55. Memory over many runs (2026-12-18)

Each page state used to ask every traced run for the seconds its incidents cost, and that unpacked every trace and kept it in memory for good. An unpacked trace takes about 520 kB. With 1,014 traced runs, made by copying the sample's, the service held 598 MB, and its first state after a start took 4.1 s.

Now only traces with incident marks are costed, found by their `incidents` column. Each result is kept in `traces.costs` with the reference run and the marks it was worked out for, and is worked out again only when either changes. Writing it raises no revision, since nothing a person sees changed. The latest 48 unpacked traces stay in memory, and All runs keeps its aligned traces for the latest 4 stages and cars.

With the same 1,014 runs the service keeps 40 MB in use. A state takes 0.03 s, also right after a start. The first state after this change costs every marked run once, which took 14 s for about 120 of them under Python's memory tracer, and is then never repeated.

## D56. How long data is kept (2026-12-18)

On one panel, captures came to 36 MB per hour of game traffic and about 110 MB per hour of stage driving, while traces came to 4.1 kB per km, about 306 kB per hour of stage time. The capture size limit already keeps captures to a window, about 55 hours of play at 2000 MB. Traces are the part that grows for good, by about 300 MB per thousand hours of stage time.

The Storage dialog's Keeping part adds two limits, both off until a person sets them. Captures go once they are a number of days old. A capture marked Keep stays past both the age and the size limit, and still counts toward the size. Traces of runs older than a number of days are thinned to one row every 25 m or 100 m, about 5 or 20 times smaller.

A stage and car's fastest run keeps its whole trace, since All runs and the costs of incidents measure against it. Runs with incident marks keep theirs too, so their costs stay as measured. Either box can be cleared. Before a trace is thinned, the figures of its whole rows go in `traces.figures`, so its summary and the look back stay as they were. Its kept costs are cleared, to be worked out again from what is left.

Saving shows how many captures go and how many traces are thinned now, with their sizes, and asks first. Thinning cannot be undone. The settings go in `storage.json` with the size limit and the kept captures, a backup includes them, and the service applies them a minute after it starts and every six hours.

## D57. Game files in any Steam library (2026-12-18)

The AC Rally save, Steam's process logs and its play time file were read at fixed paths under `~/.local/share/Steam`. A game in a second library folder, often on another drive, or Steam installed from Flatpak or Snap, left them unread with no sign of why.

The service now looks for each file in order: a path set on the page, then the config's path where it finds a file. After those come every Steam folder under the home folder (native, Flatpak and Snap) and every library listed in its `libraryfolders.vdf`. The save comes from the library that has the game, the newest where several do.

A path set on the page is used whether or not it reads, so a wrong one shows as wrong in place of being passed over. An empty `steam_logs` or `steam_localconfig` in config turns that file off, and the search with it.

Settings lists each file under Game files with a check mark or a cross, where its path came from, and what was read: stage records with the latest date, log files with sittings, or games with play time. A save must begin with Unreal's `GVAS` header to count. A path can be checked before it is used, and Find it again goes back to the search. Paths set there go in `sources.json` beside the database, since the page writes nothing into the config file. `GET` and `POST /api/sources` and `pace-notes sources` do the same.

Only the running service searches the home folder. Panels made in tests search nothing unless a test gives them a folder, so no test reads a person's own files.

## D58. Car and place from shared memory (2026-12-18)

AC Rally's static shared memory page names the car driven and a place on the stage, such as "Mini Cooper S 1275" and "Wales Banc Gwyn". The place has no layout or direction in it, so it cannot name a stage alone. Seven captured runs over five layouts gave one place per layout, and no two layouts shared one.

A run that no save record names takes its car from that page. It matches a car row by name or code, with case and spaces ignored, and is added when new. The last car named in the save is used only when the page names none.

Where no save is found and no earlier course matches, the stage is a placeholder named for the place and coded by it. A name given to that row keeps the place's later runs. A run read back from a capture takes its names from the capture the same way.

## D59. Stage by place (2026-12-18)

A run that no save record names, such as one left before the finish, took the save's last stage when no earlier course matched. That stage can be out of date, as in the run logged as Hafren North on Hafren South (D38).

Each telemetry run now keeps the place from shared memory (D58). Runs that a save record joined, or that a person entered, show which stage a place belongs to. Others do not count, since their stage may itself be the guess.

For a run that no save record names, a place confirmed on one stage gives that stage. A course that matches several stages is narrowed to those its place was confirmed on. The save's last stage is passed over when confirmed runs put it at other places only, and the run goes to a placeholder for its place. A place shared by layouts gives no stage by itself.

Reading a kept capture again fills the place of a run that has none, so earlier runs become evidence.

## D60. Restart at zero (2026-12-18)

A restart of the same stage set the game's clock from 42.785 s back to 0.000. The follower closed the run as not finished and opened another at once, at zero. That clock stood still with the engine running, which reads as a finish, and a finished run of 0:00.000 was logged. A restart now opens no run until the clock moves above zero.

## D61. Reset after a roll (2026-12-18)

A roll can stay on the course, or it can kick the car off the road, often at speed off a bump at the edge. A roll that stays on the course needs no reset and counts as a roll only. When the game puts the car back after a roll, the car was off the course, and the follower counts a roll and an off.

## D62. Tyres of each rally leg (2026-12-18)

AC Rally publishes no tyre compound through shared memory. During a rally weekend the save keeps the player's tyre set: each tyre by compound and number, the tyre on each of the four wheels, and the spares. The game writes the save when a stage's result is left, before any service, and drops that state when the weekend ends.

The first save after leg N gives leg N's tyres, and later saves change none. The last leg has no save of its own with its result. The last save that kept the weekend gives its tyres, where that save was written after the last leg began. A save from before then could only show the tyres of the leg before it.

Car condition and repairs are in that save as well, and the panel leaves them out.

## D63. Laps of a circuit (2026-12-18)

AC Rally publishes no lap count, lap time or session type through shared memory. On the Livigno circuit the stage clock went from about 60 s back to under 0.05 s at each lap line, with the car going on at 52 to 58 km/h and moving its usual 0.8 m between readings. The follower read each lap line as a restart, so four laps were logged as four runs that left the stage.

A clock back under 1 s while the car goes on above 20 km/h, less than 10 m from its last place, now ends a lap. The lap is a finished run, and the next lap starts at once. Its time is the last clock read plus the time to the lap line, estimated from the time between readings. A restart puts the car back at the start and keeps the clock at zero, so it still ends a run that did not finish.

A finished telemetry run is the same run as another only when the two start within 5 s. Laps of almost one time, a minute apart, are separate runs.

## D64. Stages named by hand and by the save (2026-12-18)

A stage typed on the page has no code. When the save later named that stage, its name was taken, so the panel added a second row under the name and code. A row without a code now takes the code where its name is the one the code reads as.

## D65. Placeholder runs moved once their place is confirmed (2026-12-18)

A run left after 33 s went to "Unknown stage at Wales Fedw Fain", since no confirmed run had that place yet. A minute later a finished run on Hafren North (cut 1, reverse), joined by its save record, confirmed the place.

After each logged run and each changed save, every placeholder still under its own name is checked. Where confirmed runs put its place on one stage, its runs and notes move to that stage and the empty placeholder is deleted. A placeholder a person renamed stays, since that name is a choice, and so does one whose place confirmed runs put on two stages.

## D66. Penalties of AC Rally runs (2026-12-21)

AC Rally's stage clock counts driven time only and never jumps for a penalty. Each stage record in the save keeps a float right after its split marks, the same place the weekend standings keep a penalty. On three runs it matched the penalties the driver saw: 4.0 s, 43.0 s, and 34.0 s on a Wales stage reported two days before.

That float is now read with each record as the run's penalty, apart from the driven time. A run the import adds or joins takes it, and a run joined before gets it on the next read. A value that is not a finite number of seconds under 10 hours reads as no penalty and keeps its record. Run tables show the penalty beside the time.


## D67. Every reset is an off (2026-12-22)

Kept captures of AC Rally show the game putting the car back 17 times. D39's rule counted 5 of them. It wanted a move of over 10 m, and 3 s since the last tilted or spinning reading. A car put back from its roof was tilted one reading earlier, so 6 of 7 resets after a roll went uncounted, against D61. Resets after a slide into a bank moved the car as little as 1.5 m.

Each reset has one sign in those captures. From one reading to the next, within a second of stage clock, the car stands in neutral under 0.5 km/h. In that step it moved over 2 m more than its speed allows, turned over 20 degrees or lost over 20 degrees of tilt. This rule finds all 17 and nothing else. D39's jump of over 10 m under 5 km/h stays beside it, since no capture of DiRT Rally 2.0 has a recovery to measure.

Each reset counts as an off, whatever came before it, and two in a row count as two. A reset in place counts too, such as one after a spin that left the car across the road. No reset's move is distance driven.

This entry replaces the off rule of D39 and extends D61.

## D68. One mark for each crash (2026-12-22)

D39 says that incidents within 3 s of each other count once. The follower applied that to spins and offs. A car that tumbled counted a roll each time it came back past 70 degrees, and a spin just before a roll counted beside it. A replay of the captures of D67 counted 22 rolls and 8 spins.

A crash now gets one mark, where it begins. It begins with a spin or a roll, and it goes on until 3 s have passed with the car upright again, pointing along its travel and not put back. A crash with a spin and a roll counts as a roll. A reset ends the crash and counts as an off of its own, as in D67. The same replay counts 13 rolls and 7 spins.

This entry replaces the counting rule of D39.

## D69. Blank pages of a paused game (2026-12-22)

While AC Rally is paused in its menu, its physics page is all zeros after its packet count. In one kept capture the graphics page then showed a stage clock of 0:00.000 and the start line for 1.6 s, and went back to the clock and place of the paused run. The follower took that zero for a restart, closed the run and opened another at 33.6 s. The log kept one row only because both starts lay within 5 s of each other.

Every restart and every change of stage in the kept captures shows its zero clock on a live physics page. A zero clock on a blank page now ends no run in its first 60 s. The run goes on when its clock comes back, and it ends as left where the zero stays. A blank page also gives no heading, slip or tilt, so a car paused on its roof does not read as upright.

This entry extends D12.

## D70. Short attempts that had an incident (2026-12-22)

D12 keeps no row for a stage left before 30 s, so that restarts at the start line leave the log alone. Two such attempts in the kept captures ended in a crash. One was a roll and a reset 16 s into the first drive after a setup change, and the panel had no sign of it.

A stage left before 30 s now keeps its row when the follower counted an off, a spin or a roll in it. An attempt with none of them still leaves no row.

This entry extends D12.

## D71. Hard hits (2026-12-22)

D39 left out offs that the car drives back from, since they "leave no mark in either game". AC Rally marks the hard ones: its physics page has the car's acceleration in g. In the kept captures, five runs that the log showed with no incident had a jolt of 17 to 41 g, and each lost 4 to 11 s there.

The follower keeps the largest acceleration of the physics pages between two readings. A hit is over 10 g from 15 km/h or more, with half of that speed gone half a second later. It is marked at its jolt. It counts once for a crash, as D68 decides: a hit that ends in a spin or a roll counts as that.

A reset under 50 m on from a hit is an off alone, since the car did not drive on. In the captures the car drove 2 to 13 m between such a hit and its reset, and over 500 m after each other hit.

Hits are a fourth count beside offs, spins and rolls, kept in `runs.hits`, and a clean run has none. A replay of the captures counts 9 of them. DiRT Rally 2.0 runs get no count of hits.

This entry replaces the last paragraph of D39 for AC Rally.

## D72. Laps of a circuit in the save (2026-12-22)

D63 made each lap of a circuit a run. The save's entry for that drive was not read: its code has no stage number, and it has several results under one date. Four laps of the Livigno circuit stayed without splits, and a penalty of 12.9 s on one of them was not shown.

A code such as `LivignoTestTrack01FullReverse` is now a stage code. An entry that counts several results gives a record for each lap, in order, with its lap number. Each lap's time of day is the entry's date plus the time of the laps before it.

Telemetry estimates a lap's time from the readings on each side of the lap line, and the four laps differ from the save by 1 to 3 ms. A lap record joins a telemetry run within 20 ms, where a stage record needs 2 ms. A run that a save record joined is not offered to another record, so laps of almost one time join in order. The run keeps the time that telemetry gave, since a capture read again finds its run by that time.

A circuit's code names no layout a person would know, and the game shows another name. A placeholder that a person renamed now takes the code of a save record that joins one of its runs, and keeps its name. A placeholder under its own name is still settled as D65 decides.

## D73. Event names of the save (2026-12-22)

An event's name is a text in front of its results, with their count. The reader looked for that name in the bytes before each result, and only for names with `_Event_` in them. It now reads the text and its count, so each result of an event has that name. The game's own modes, whose names start with `Default`, give none.

## D74. Aids and gears from telemetry (2026-12-22)

ABS, traction control and gears of a run were fields that only a person filled, and logged runs had them empty.

AC Rally's physics page has three values for them, at the places Assetto Corsa's shared memory documents: whether automatic gears are on, and whether traction control and ABS act. In the kept captures the gear value is 1 on every live page, and all of those runs had automatic gears. Each of the other two is 0 or 1. Traction control was 1 on 1 to 8 % of pages with throttle above 20 km/h, and ABS on 16 to 73 % of pages with brake.

The follower collects these from every physics page of a run. A run's gears are automatic where the pages said so and never said otherwise. An aid is on where it acted in the run. An aid that never acted leaves its field empty: the pages do not separate an aid that is off from one that was not needed. Gears that the pages give as not automatic also leave the field empty, since they do not say which kind.

These values fill empty fields only, so a person's entry stays. DiRT Rally 2.0 gives none of them.

## D75. Air temperature at the start of a run (2026-12-22)

A run had no record of its weather unless a person typed one. AC Rally's pages give no weather, no time of day and no value that runs like a clock.

Its physics page has the air temperature, in kelvin, where Assetto Corsa's shared memory has it. A run keeps the first one read after its clock starts, in degrees Celsius. In the kept captures that value is within 0.14 K of the one read as the stage loads. The panel knows a load by a new place name, and a second run at one place brings none, so a value read at load would miss that run.

Air temperature changes with height along a stage, by up to 6.6 K in those captures. The value at the start is read at one place for every run of a stage, so those runs can be compared. One run driven in snow started at -4.8 degrees. Two earlier runs of that stage on that day started at 10.5 and 10.4.

The page shows it with a run's conditions, in the units of its Settings dialog. It fills an empty field only, so a capture read again gives it to runs logged before this. DiRT Rally 2.0 gives none.

## D76. Tables in narrow columns (2026-12-22)

This entry extends D21.

Last sitting and the runs table had gained columns since D21, and both scrolled sideways in their column. In a window of 1920 px they were 110 and 123 px too wide. Both now fit from the narrowest column that the page makes.

After it draws a table, the page measures it. A table wider than its column gets tighter cells, in two steps, and one that fits keeps its plain cells. A fixed column width would not do, since text is wider on a computer without the page's first font.

In the first step cells have less padding. A run's car and stage take two lines, and its buttons stand in pairs. In Last sitting, a run's time and its gap to the best before can take two lines. In the second step text is one size smaller, and dates can take two lines in every table. Every value stays shown. A date keeps its day and month together, and it has its year once that year has passed, which needs the most room.

The page check opens the page at three widths with a year in every date, in its first font and in Arial, and fails where a table scrolls.

## D77. Named setups (2026-12-22)

Setup changes were single rows, each with one area, and no run said which setup it was driven with.

A setup belongs to one car. It has a name, a surface, a note and values, each value an area and its text. Neither game keeps its setups in a form that the panel can read, so a person enters them.

A car has a setup in use from a time on, kept as rows of time and setup. A run's setup is worked out from its time when the page asks. Runs from telemetry and from a save need no change, and a setup entered with an earlier time reaches runs already logged. A run can name another setup, or none, for itself. That choice stays when the rows of time change.

Values are those a person typed, then each setup change of that car made later while that setup was in use. Typing values again starts from them. A change can also be kept as a new setup. It starts with the values in use and that change, and goes in use at the change's time, so runs before it keep the setup they had.

Deleting a setup leaves its runs and its times in use without a named setup. The setup used before does not take its place, since those runs were not driven with it.

## D78. Runs by setup (2026-12-22)

This entry extends D77.

Runs name their setup, so a stage driven by one car with two or more setups can be read setup by setup. Each setup gets its runs, its clean runs among those counted, best and median time, top speed, and the median of its runs' sliding shares. Runs from before a car's first named setup count as one setup without a name.

The median stands beside the best, since one good run says little about a setup. Clean runs and sliding say how the car behaved, where times also say how well the stage was known.

A setup used later has more practice behind it. The page lists setups in the order they were first driven, says so under each comparison, and marks no setup as better. A person gives that verdict on the change.

Comparing two setups shows only the values that differ between them. It lists each stage driven with both, since a median over different stages would compare the stages.

## D79. Place in a rally after each leg (2026-12-23)

A rally weekend's save has every driver's stage times with penalties while that weekend is under way. A place on one stage says little about a rally, where total time decides. The game drops those times from its save when the weekend ends.

The rally row keeps them as the save gave them. From them the panel works out the place after each leg by total time with penalties, the gap to the leader, and the gaps to the cars ahead and behind. A driver counts after a leg once that driver has a time for every leg up to it. Equal totals share a place.

The page shows the place after each leg in the legs table. Under it, a fold lists the leader and two cars on each side of the player's after the latest leg kept. The whole field is in the API and the command.

The save has no times of the field after a weekend's last stage, so that leg gets no place of this kind. A place typed for the rally stays as typed.

## D80. Weather and time of day from the save (2026-12-24)

Air temperature was a run's only record of its conditions (D75). AC Rally's save has a settings part for practice, for time attack and for a rally weekend. Each has a block of 42 bytes: a weather type, a start time in seconds after midnight, wetness, snow and grip at the start, a time speed, a switch for random weather and a seed. A weekend's part has one more such block for each stage of its calendar.

The game writes a mode's block at START, before its stage loads. After the stage it writes the result and leaves that block as it was. In kept saves of one evening, each START write was followed by its result's write in that way, for practice, time attack and three weekend stages.

A next START of that mode draws its block again, with a new seed, and a save has results from long before. So the importer gives a result its block only where the save read before had an equal block and the result's stage started after that save was written. A result that is in the save at the importer's first read gets none. A result that arrives together with a block drawn again gets none.

The START of a weekend's stage makes that stage's calendar block the weekend's own, seed included. A weekend's result gets that block only where the calendar has it for that result's stage and for no other. A stage driven twice in one weekend has a block for each leg, each with its own seed.

A result names its mode by its key. An event's results have that event's name as their key, and the save has no settings for an event, so those runs get none. A single stage leaves no result, and neither does a run that was not finished.

Weather types are named in the order of the game's own list, from clear to blizzard. Only clear is confirmed by a second text of the save, its best-time table. Where a block says that the game drew its weather by itself, the page says random weather and names no type, since what the type field then means is not known. A second weather type and a switch after it are not read: what they mean is not settled.

A run keeps its block's values as JSON in `runs.weather`. The page shows type and time with a run's conditions, and `pace-notes runs` has them in a column. Wetness, snow, grip and time speed are in the API only. An empty field is filled and nothing else, so what a run has stays.

## D81. Stage length from the game's distance (2026-12-24)

AC Rally names no stage length. Its stages had none unless a person typed one, and the live strip showed no progress for that game (D11).

Its graphics page has the car's distance along the stage. That distance is above zero where the clock starts, and it differs from stage to stage. A run's length is the distance at its finish less the distance at the start of its clock. In kept captures, runs of one stage agreed within 2 m on stages of 4.6 to 11.6 km. One of them had a driven path about 150 m longer than its stage.

A reset moves that distance back by tens of metres, and the distance at the finish stays as it would be. A circuit's distance starts again each lap, so a lap gets no length. Neither does a run that was not finished, a run joined after its first second, a run under 500 m, or one whose length is over a tenth away from its driven path.

A finished run keeps its length in `runs.length_m`. A stage with no length takes the median length of its finished runs that a save record confirmed or a person entered, in `stages.km`. A length that a stage has stays.

While a run is open, the strip shows the share of its stage: distance since the start of its clock over the stage's length. The stage is the one that confirmed runs put at the place the game names. A place with no such stage, or with several, shows no share.

A run that was not finished says in its note how far it got of the whole stage. The page shows a stage's length in the heading of Stage progress.

## D82. One car under two names (2026-12-31)

This entry extends D58.

AC Rally's shared memory names some cars differently from its save: "FIAT Abarth 124 Rally" is `Fiat124Abarth` there, and "Lancia Fulvia Coupé HF 1.6" is `LanciaFulviaHF`. D58 matches names by spelling, so runs of an event, which leave no save record, went to a second row of the same car. That car's best times, setups and changes were split over both rows.

A run now keeps the car name that shared memory gave, in `runs.heard`. A run that a save record joined has both names, so it shows which car that name belongs to. After each logged run and each changed save, a row that telemetry added is joined to the one car confirmed under its name. Everything that names the row moves, and the row is deleted. Later runs under that name go to that car at once.

Only a save record confirms a car here. A person can pick the wrong car for a typed run, and a join cannot be taken back. A row a person renamed stays, as in D65, and so does one whose name save records put on two cars.

Runs logged before this have no such name. Reading a kept capture again gives it to them, which joins rows made earlier.

## D83. Wheels that stop turning (2026-12-31)

A run that lost a tyre showed only the spin at that spot. What it cost came later, over the rest of the stage, and nothing said so.

DiRT Rally 2.0 sends the speed of each wheel. In a kept capture of a front-wheel-drive car, a rear wheel turned at 99 % of the car's speed until a crash, then mostly at 5 to 20 % for the 9.8 km to the finish.

The follower marks a wheel that turns under half of the car's speed over 200 m driven above 20 km/h with no brake. A wheel that turns again for 50 m ends its mark, and one that stops again within 500 m goes on with it. Over the 13 kept captures of that game this gave that one mark and no other.

A driven wheel gives no such clear sign. The same run lost a front tyre too, and that wheel went on turning, a little slower than the one across from it. Wheelspin and a differential do the same, so it gets no mark.

Marks are kept in `traces.wheels`, apart from incidents, since a stopped wheel has no stretch whose cost ends. Empty means that telemetry had wheel speeds and none stopped, and null means that it had none. Reading a kept capture again fills them for a run logged before.

AC Rally's physics page has fields for tyre pressure and car damage. In kept captures its damage fields stayed at zero, and tyre pressure never fell on a stage, so that game gets no marks.

## D84. Flat tyres (2027-01-01)

A flat tyre that still rolls left no mark (D83), and its wheel speed alone is no clear sign. On one run a front tyre went flat after a spin and was changed 2.4 km later. In between, that wheel turned about a fifth faster than before. On a run that had lost a rear tyre, a sound front wheel turned faster too, as it had less weight on it.

Suspension tells it better. A corner that stands lower takes weight off its own wheel and off the one diagonally across from it, and puts it on the other two. So the twist, front left and rear right against front right and rear left, moves away from zero and stays there. Cornering and braking give little of it.

Over each 100 m driven above 20 km/h, twist was 2 to 4 mm at the median on sound runs, and seldom over 15 mm. With a flat or lost tyre it was mostly 30 to 60 mm, until the repair. A mark needs 25 mm on average over 500 m, and it ends where twist stays under 15 mm for 200 m. Any limit from 20 to 35 mm gave the same marks over the kept captures of that game.

Two corners give the same twist. The mark names the one whose suspension moves more against the other side of its axle, since a flat tyre takes up fewer bumps. On the run with a known lost tyre this named the right wheel.

A bent suspension may give the same twist, so the page says that a tyre looked flat. A lost tyre gives it as well, so a mark ends where a wheel stopped turning. Marks are kept in `traces.flats`, in the form of `traces.wheels`. AC Rally gets none.

## D85. Cars that share an engine (2027-01-01)

This entry extends D30.

DiRT Rally 2.0 names no car. Its telemetry gives top and idle engine speed and a gear count, and a list names a car by these three. Eleven sets of two or three cars share them, and a run of such a car was logged under all their names at once.

Two more facts tell most of them apart. Cars of the rallycross classes race on rallycross circuits and the others on stages, so the place leaves one group. DirtFish takes every class, so nothing is left out there.

The other fact is which wheels drive the car. At full throttle a driven axle turns faster than the car goes. Over the kept captures of five cars, driven axles turned over 5 % faster in 86 to 100 % of readings at full throttle from 20 to 100 km/h, and axles not driven in under 1 %. The follower decides from the first 500 such readings, which came 10 to 63 s into a stage. It decides once, since a lost tyre later in a stage gives a false sign.

Two cars of one class and one drive stay under both names, such as Mitsubishi Lancer Evo X and Peugeot 208 T16.

Reading a kept capture again moves its run from a row of several cars to the one car now found. That row is deleted once nothing names it. A row that a person renamed to the car now found becomes that car's row.

## D86. Start of a run at the start of its clock (2027-01-02)

This entry extends D67.

DiRT Rally 2.0 sends readings before a stage's clock runs. Before the first stage of an event, a car waits about 18 m behind the start line, and the game places it on that line as the clock starts. The follower kept the car's first place, so that move looked like a reset and counted as an off at 0 m.

Of 28 starts in the kept captures, six waited behind the line and each got that off. The other 22 waited on the line and got none. One more run got it where another stage had loaded just before.

A run now takes its place from the first reading with a running clock. That place also tells two stages of one length apart. A move after that is a reset as before.

Runs logged before keep their count. `pace-notes run counts` sets it by hand.
