# paceNotes

paceNotes is a local panel for tracking sim driving and for planning practice and training. It logs stage runs, seat time, setup and rig changes, a practice plan and notes, and draws them on one page. Page and JSON API are served on the loopback address. The `pace-notes` command is a client of that API for scripts.

It works with any game that gives a stage or lap time. Games are named in its config.

A [demo with sample data](https://jbsco.github.io/paceNotes/) shows the page as it is on `main`, to look around in.

![The page in a wide window: live strip, seat time, the latest sitting and the practice plan](docs/overview.png)

Pictures in this document show sample data.

## Contents

- [Install](#install)
- [Use](#use)
- [Seat time](#seat-time)
- [Telemetry](#telemetry)
- [Imports](#imports)
- [Config and data](#config-and-data)
- [Gates](#gates)
- [Repository layout](#repository-layout)
- [License](#license)

## Install

paceNotes needs Python 3.11 or later. On Arch Linux, install it from the AUR and start it for your user:

    paru -S pace-notes-bin
    systemctl --user enable --now pace-notes.service

From a checkout, building its shared memory bridge also needs zig:

    ./install-service.sh

That writes the systemd user unit `pace-notes.service` for this checkout, starts it now and at each login, and links `pace-notes` into `~/.local/bin`. `./install-service.sh remove` stops the service and removes the unit and the link. Config and data stay.

Open <http://127.0.0.1:8772/>. [Install and configuration](docs/install.md) has every step, every config key and each game's setup.

A phone, tablet or laptop on the same network can show the page too, read only unless the config allows changes. [Install and configuration](docs/install.md#other-devices) has the steps.

The page shows an "Update to" button when a newer version waits. From a checkout, a click applies it and restarts the service. A package install gets its update command, and restarts by itself once the package is updated.

## Use

On the page, "Log a run" records one stage run: game, car, stage, time, and offs, spins, rolls and hits when counted. Other buttons add seat time, a setup or rig change, a plan step, a rally or a note. A change gets its verdict later: better, worse or same.

A car's whole setup can have a name, a surface, a note and its values. The Setups button beside the changes lists them by car. One setup is in use on a car from a time on, and each run of that car has the setup in use at its time, whether telemetry logged it or a person did. An earlier time can be given, so runs already logged get their setup too. In the runs table, a click on the setup's name under a car sets another one for that run alone.

Setup changes logged for a car add to the values of the setup in use then. "Keep as a new setup" in the change form gives the changed setup a name of its own and leaves the one before as it was. `pace-notes setups`, `setup add`, `setup set`, `setup use` and `run setup` do the same from a terminal.

Where a car drove a stage with two or more setups, Stage progress lists its runs by setup: how many were clean, best and median time, sliding and top speed. "Compare two setups" in the Setups dialog puts two side by side, with the values that differ and each stage driven with both. Runs driven later also have more practice behind them, so a better time alone does not credit the setup. `pace-notes setup compare GAME CAR` prints the same figures.

Each plan step that names a game or a car shows a small calendar of its runs by day. A step can fill its calendar from seat time, from setup or rig changes, or from notes instead, and library items name the one that suits them: seat time for Regular seat time, rig changes for Wheel rotation.

A step's Calendar button sets the source, and for runs which ones count: a stage, every run or only finished or clean ones, runs under a time, and runs since the step was added. A step from the library counts from when it was added, and some count only clean or finished runs. `pace-notes plan runs` sets the same.

Each run names the plan step it was driven for. A new run, from telemetry or logged by hand, names the plan's first active step of runs that fits its game and car. A step whose calendar counts seat time, changes or notes is passed over. Log a run has a Plan step field to choose another or none, and a run's Step button or `pace-notes run step` changes it later. A step without a car counts the runs that name it, once any do, so it gets a calendar of its own.

The plan's Library button opens the included lessons, drills and setup lessons, from first drives to realistic training. They are grouped in categories that fold, with filters for level and kind and a search. Each item says what to do and when to move on, and Add to plan makes it a step. `pace-notes library` lists them, and `pace-notes plan lesson ID` adds one. They are kept in `library.json`, and [Included library](docs/library.md) lists every item and regimen with what it asks.

New item adds one of your own, in any category. Move puts any item in another category, and Put back returns it. Hide keeps an item out of the list until the Hidden box shows it again. `pace-notes library add`, `edit`, `move`, `hide` and `unhide` do the same.

Each item can be marked done. A plan step from the library marks its item done when the step is set to Done, and takes that mark back if the step is set back. The Done button marks an item by hand, and Not done clears its mark. Categories and regimens show how many of their items are done, a filter lists items that are done or not, and Clear done marks clears every mark after a confirmation. `pace-notes library done`, `undone` and `reset --yes` do the same.

The library's Regimens view has sets of steps: included regimens, from a first week to a realistic training week, and your own. Add to plan puts all of a regimen's steps at the end of the plan, for a game and car. Save plan as regimen keeps the plan's steps under a title. Export writes a regimen to a file to share, and Import reads one from a file or pasted text. `pace-notes regimens` lists them, and `pace-notes regimen apply`, `save`, `export` and `import` do the same from a terminal.

The page fills its window, with sections in one to three columns by its width. A Settings dialog at the bottom of the page sets its look and units: light or dark scheme, four sets of colours, colours for red-green and blue-yellow colour vision, and metric or imperial distances, speeds and temperatures. It also sets the order of the page's sections, and shows, collapses or hides each one. A button beside each section's title collapses it too.

![Settings: scheme, colours, colour vision and units](docs/settings.png)

![Practice plan, with a calendar of runs in each step's car](docs/practice-plan.png)

From a terminal:

    pace-notes status
    pace-notes car add acr "Subaru Impreza S3" --drive awd
    pace-notes stage add acr "Hafren North" --location Wales
    pace-notes run add acr impreza hafren 4:12.300 --offs 1 --focus "exits"
    pace-notes run add acr impreza hafren dnf --at 2026-01-31T18:30
    pace-notes change add rig "Wheel rotation" 900 --was 1440 --why "overcorrection"
    pace-notes setup add acr impreza "Tarmac base" --surface tarmac --values "Brake bias: 62 %"
    pace-notes change add setup "Rear anti-roll bar" soft --game acr --car impreza --new-setup "Tarmac, soft rear"
    pace-notes run rally 12 1 --leg 2
    pace-notes run counts 12 --rolls 1 --note "hit a tree near the end"
    pace-notes rally place 1 2 --field 31
    pace-notes rally show 1
    pace-notes rally standings 1 --leg 2

`pace-notes --help` lists every form. `--json` gives one JSON document. Errors read `error: <what>. fix: <what to do>`. Exit codes are 0 for success, 2 for no answer, 3 for a refusal and 4 for not found. `GET /api` describes the HTTP API.

## Seat time

While the service runs, it looks for each game's program by name every 15 s. A sitting opens when a program appears and grows while it runs. It measures time with a game open, menus and loading included. A game that starts again within 120 s continues its sitting.

Earlier sittings come from Steam's process log, as Imports describes. Other time is added by hand, as a dated sitting or an undated total. Steam's play time count for each game is shown beside the panel's.

![Seat time by day over one year](docs/seat-time.png)

## Telemetry

Each game with a `telemetry` entry in config gets a listener on a loopback UDP port. It counts each datagram and keeps it unchanged in gzip files under `~/.local/state/pace-notes/captures`, up to `keep_mb` in all, or the limit set in Storage.

- DiRT Rally 2.0 sends UDP itself. Set `udp enabled="true" extradata="3"` with ip `127.0.0.1` and port `20777` in its `hardware_settings_config.xml`.
- Assetto Corsa titles publish shared memory pages. `bridge/shm_bridge.c` is a small Windows program that sends each page unchanged to port `20778`. `bridge/build.sh` builds it with zig, and `install-service.sh` calls that build.

On Linux, the service starts the bridge when such a game runs under Wine or Proton, with the game's own Wine program and environment. It stops the bridge when the game ends. `bridge.log` in the state folder records each start. A bridge program outside the home folder is first copied into the state folder, because a game's container shares the home folder and has its own `/usr`. On Windows, run the bridge beside the game.

`GET /api/telemetry` and the page's Telemetry line give each game's datagram count, rate and bridge state.

For Assetto Corsa Rally, the service follows the stage clock and logs each run: its time at a finish, or a run that did not finish when a stage is left after 30 s or more. A stage left sooner is a run only when it had an off, a spin, a roll or a hit. On a circuit, each lap is a run of its own. Car and stage come from the game's saved record of that run.

Without a save record, the stage comes from the place that the game's shared memory names, where confirmed runs at that place were all on one stage. A confirmed run is one that a save record joined or a person entered. Next come earlier runs whose traces start and end at the same places, then the last stage named in the save, unless confirmed runs put that stage at other places only. The car comes from the game's shared memory, else the last car named in the save.

Shared memory and the save can name one car differently, such as "FIAT Abarth 124 Rally" and "Fiat 124 Abarth". A run that a save record joined has both names, so the panel knows they are one car. Runs, setups and changes logged under the shared memory name then move to the car the save names. A car that a person renamed stays separate.

Where no save is found, a stage that no earlier run matches is named for the place shared memory gives, such as "Unknown stage at Wales Banc Gwyn". Once renamed, it keeps that place's later runs, and it takes the code of a save record that joins one of them. Until then, its runs move to the stage that confirmed runs put that place on, once there is one.

`POST /api/replay` reads a kept capture again. A run it adds names that capture and takes car and place from it. A run it finds logged already gets its place, and the car name shared memory gave, where it had none.

DiRT Rally 2.0 reports each finish with its time, and the service logs that run with its trace. Time that the game adds on the way, such as 10 s for a jump start or 30 s for a roadside repair, is kept as a penalty apart from the driven time. The game also counts the sectors a car has passed, and a run keeps the driven time at each new sector as its splits.

Its telemetry names no car and no stage. `names_dr2.py` lists the game's stages by length and its cars by engine speeds and gear count, and a run gets its names from that list. Some cars share those figures. The place tells rallycross cars from the others, and wheelspin at full throttle tells which wheels drive the car. Where that leaves more than one car, a run is logged under all their names.

A car or stage that is not listed gets a placeholder name. `pace-notes car rename` and `pace-notes stage rename` give it its name once, and later runs find it.

Each run that telemetry logs also gets its offs, spins and rolls. A roll is a tilt past 70 degrees from upright. A spin is the car pointing over 90 degrees from its direction of travel above 30 km/h. An off is a recovery, when the game puts a stopped car back on the road. A crash counts once: a car that tumbles is one roll, and a spin that ends in a roll is that roll. An off that the car drives back from is not counted.

In Assetto Corsa Rally a run also gets its hits. A hit is a jolt of over 10 g that takes half of the car's speed within half a second, and that the car drives on from. A hit that ends in a spin, a roll or a reset counts as that alone.

Such a run also gets its driving aids. Its gears are automatic where the game's pages say so for the whole run. ABS and traction control are on where that aid acted in the run. An aid that never acted leaves its field empty, since the pages do not say whether it was switched off. What a person entered stays.

Such a run also gets the air temperature at its start, shown with its conditions. The game's pages give no weather and no time of day.

The game's save has both for practice, time attack and each stage of a rally weekend. A finished run of those gets its weather type and the time of day its stage started at, as in `clear 09:00`. The game writes them at START, and the next START of that mode writes over them. So a result gets them only where the panel was running as its stage ended. An event's result gets none, since the save has no weather for an event.

A finished run also gets the length of its stage: the game's distance along the stage at the finish, less that at the start of its clock. A stage with no length takes it from its confirmed runs. `pace-notes stages` and the heading of Stage progress show it. The live strip then shows the share of that stage driven, and a run left early says how far it got of the whole stage.

A run's Counts button, or `pace-notes run counts`, sets counts by hand, and telemetry never changes counts that a person gave.

Telemetry also marks where each of them happened, and the trace gives the seconds each one cost. That is the time the run took from where it slowed for an incident to where it was back at speed, less the time the fastest other run of that stage in that car took over the same stretch. Without such a run, the estimate uses the speed before the incident, which is rougher. The trace shades and labels each stretch, the stage chart marks each run's time without its incidents, and `pace-notes run incidents` prints the costs.

Each run keeps a trace, one row for each 5 m driven, served at `GET /api/runs/ID/trace`. The page draws it under a stage's chart: speed, pedals, steering and gear by distance, a map of its path, and time gained or lost against another run of that stage. A click on a run in that chart shows its trace, and so does the Trace button on a run's row.

A trace also keeps the car's heading against its direction of travel, as a band under gear. Sliding, in the trace's summary and the look back, is the share of the distance with the car over 10 degrees from its travel. A fast time with much sliding points to a car driven sideways on purpose, and a slow one to a car that got away. The map's Sliding switch colours the path by that angle, and All runs marks with a ring each stretch where the typical run slides 10 degrees or more.

In DiRT Rally 2.0 a trace also marks a wheel that stopped turning, as one does once its tyre is gone: under half of the car's speed over 200 m driven above 20 km/h with no brake. Its map has a cross where that wheel stopped, and the summary says how far it dragged. A tyre that looks flat and still rolls gets a cross too, from where that corner of the car sank to where it was repaired or the run ended.

All runs shows the crosses of every run of the stage, so a corner that keeps taking tyres stands out. `pace-notes run incidents` lists them too. Assetto Corsa Rally has none: its pages gave no sign of a lost tyre in any kept capture.

A trace also counts the times the car went backwards: in reverse gear above 2 km/h, or rolling back with its heading over 135 degrees from travel under 30 km/h. The trace's summary gives the count and the distance, and the look back has it as Backwards.

![Stage chart and run trace, with one run set against another](docs/run-trace.png)

With two or more traced runs of a stage in one car, a switch above the trace shows all of them at once. Each 100 m stretch gets a bar for the seconds between its typical time and its best time, and the map is coloured by that figure. `GET /api/heat` gives those figures.

![Every traced run of one stage at once, with seconds to gain in each stretch](docs/all-runs.png)

Where a stage has runs in more than one car, its car list also offers All cars. That shows a table of the stage's cars, fastest first: runs, best and latest time, the gap from the fastest car's best, a line of best times, and seconds lost to incidents. The trace under it then lists the runs of every car, so a run can be set against another car's run. `pace-notes stage cars` prints the table, and `GET /api/stages/ID/cars` gives its figures.

Runs with split times, from Assetto Corsa Rally's save or DiRT Rally 2.0's telemetry, get a Sector times table under the stage chart. It lists each run's sectors against the best time through each one, and what the best sectors add up to. All cars adds each car's best sectors. `pace-notes stage splits` prints the same, and `GET /api/stages/ID/splits` gives its figures.

A section at the top of the page looks back at the latest sitting. Each run is set against the best run before it on that stage in that car, with throttle and brake figures and time lost or gained for each 500 m stretch. `pace-notes lookback` prints it.

While a game sends telemetry, a live strip at the top of the page shows gear, speed, engine speed, pedals and stage clock, and progress through the stage where its length is known. Each value is range checked, and a reading out of range shows as received but not decoded.

The service sends each reading as it arrives, and the strip draws each frame of the display at a value interpolated between the two readings around it. A 144 Hz display then moves on every frame, from a game that sends 100 readings a second.

Where a game gives its position, the strip also draws the course driven so far, coloured by speed against the fastest yet. Its Larger switch opens that course wide below the live values, and each device keeps its own choice. `GET /api/live/stream` gives the readings and the course as an event stream, and `GET /api/live` answers with one reading. `tools/drive.py` sends an invented drive to the service, to see the strip with no game running.

## Imports

Every 60 s by default, the service reads two kinds of file and adds new rows. Each imported row names its source. A deleted import stays deleted.

It finds these files in every Steam library that Steam's `libraryfolders.vdf` names, under native, Flatpak and Snap Steam. Settings lists each one under Game files, with a check mark and what it read, or a cross and why not. A path can be checked and set there, and that path is used in place of the config's.

- Steam's process log (`steam_logs` in config) records a start and an end for each game session. Each session that no seat row of its game overlaps becomes a dated sitting. One undated row per game keeps play time that Steam counts and no dated row covers, so totals match Steam's.
- Assetto Corsa Rally's save (`save` of game `acr`) keeps stage records with split times and a date. Its layout was read from version 0.7, Steam build 26756580, and a save that no longer matches gives no rows. Each new record becomes a run, and its car and stage are added when new. A record also keeps the penalty the game added, which the run shows beside its driven time. Records from an event of the game's list name that event in their note.
- Circuit records in that save have each lap with its splits, and each lap is a run. A lap joins the run that telemetry logged where their times are within 20 ms.
- That save also keeps every driver's stage times while a rally weekend is under way. The player's stages go in one rally as its legs, each with its place on that stage, and the rally shows its place after its latest leg. A weekend's last stage joins without a place, since the save keeps no standings for it. Each leg also shows the tyres the car ran on it, as the save after that stage keeps them.
- Times of the whole field stay with the rally as well. Each leg shows the place in the rally after it, by total time with penalties, and "Cars around" lists the leader and the cars next to the player's with their gaps. `pace-notes rally standings ID` prints the whole field.

## Config and data

Defaults need no config file. `pace-notes init` copies `config.example.json` to `~/.config/pace-notes/config.json`, where port, games and program names can be changed. `python3 pace_notes.py --check` checks an edit. Restart the service after it.

Rows are in one SQLite file, `~/.local/state/pace-notes/pace-notes.db`, readable only by its owner. Intervals set in the page's Settings dialog are kept in `timing.json` beside it. Look and units are kept by each browser.

The Storage button beside Settings shows where each file is, how large the database and the captures are, and how much of the capture limit is in use. Its limit field sets the megabytes of captures kept, in `storage.json` beside the database, in place of `keep_mb` of config. A limit that would remove captures asks first. Each capture downloads from there, on the panel's own machine. `pace-notes storage` and `pace-notes storage limit MB` do the same.

Export backup in the same dialog writes one `.tar.gz` file of the database, the Settings intervals, the keeping settings and the config, with the captures where asked. Import backup takes such a file in place of the panel's rows and settings, and adds its captures that are missing. It keeps the data from before as a backup in `backups/` beside the database first, and leaves the config file as it is. `pace-notes backup [FILE] [--captures]` and `pace-notes restore FILE --yes` do the same.

Captures can be selected and deleted there, and so can backups kept before restores, each after a confirmation that says what goes and how large it is. Runs and traces made from a capture stay. A capture still being written cannot be deleted. `pace-notes storage delete NAME... --yes` does the same, and rows go one at a time with their own Delete buttons.

Its Keeping part sets how long data is kept, and every part starts off. Captures can go once they are a number of days old, as well as past the size limit, and a capture's Keep button keeps it past both. Traces of runs older than a number of days can be thinned to one row every 25 m or 100 m. Personal bests and runs with incidents stay in full unless their boxes are cleared. A thinned trace keeps the figures of its whole rows.

Saving names what goes or is thinned now and asks first, and the service applies the settings a minute after it starts and every six hours. `pace-notes storage age`, `storage keep NAME` and `storage unkeep NAME` do the same.

## Gates

    bash verify.do

`style.do` checks that sources parse, that Python sources pass pyflakes where it is installed, that markdown passes `tools/prose_check.py`, that `DESIGN.md` numbers its entries from D1 without a gap, and that `docs/library.md` matches `library.json`. It also scans tracked files for home folder paths, private network addresses, mail addresses and tokens. `test.do` runs the unit tests. `e2e.do` opens the page in headless Firefox, on a service with sample data and on a static demo site, and is skipped where Node or Firefox is missing. `tools/drive.py` feeds that service live readings meanwhile.

`packaging/release.sh` builds a release tarball, and `packaging/aur.sh` updates a clone of the AUR package to a release. Workflow `Release` publishes a release for each merge to `main` that changes what a release installs, once repository variable `RELEASES` is `on`. Versions start at v0.1.0 and each release raises the last number. Variable `RELEASE_LINE`, such as `0.2`, starts another version line. Workflow `AUR` updates the package named by variable `AUR_PACKAGE` each night when such a release is newer.

`tools/sample.py` builds the sample database: an invented driving history with invented stages and traces. `tools/demo.py` builds a static copy of the page on it, which answers from files and refuses every write. Workflow `End to end` publishes that site to GitHub Pages from `main`, once repository variable `PAGES_DEPLOY` is `true`.

These gates run as workflows `Style`, `Tests` and `End to end` on each pull request and on `main`, on GitHub-hosted runners with Python 3.11 to 3.14. Three repository variables change that. `RUNS_ON` names another runner, such as `["self-hosted", "linux"]`. `PYTHON_VERSIONS` lists other Python versions for `Tests`, and `["system"]` uses the runner's own. A pull request from a fork runs where `RUNS_ON` is not set. Where it is set, such a pull request runs only when `FORK_PULL_REQUESTS` is `run`, since a self-hosted runner would run its code. `FORK_PULL_REQUESTS` set to `skip` skips it anywhere.

## Repository layout

| Path | Content |
|---|---|
| `pace_notes.py` | service: store, seat time watch, HTTP API |
| `telemetry.py` | UDP listeners, capture files, bridge starter |
| `decode.py`, `recorder.py` | live values from telemetry, and runs with traces from the stage clock |
| `imports.py` | past sittings from Steam's log, stage records from saves |
| `names_dr2.py` | DiRT Rally 2.0 stages and cars, matched by stage length and engine figures |
| `update.py` | finds a newer version of this install, and applies it where it can |
| `bridge/` | shared memory bridge for Assetto Corsa titles, in C |
| `pace-notes` | command, a client of the API |
| `index.html`, `app.js`, `app.css`, `look.js` | page, and its palettes |
| `tests/` | unit tests |
| `tools/prose_check.py` | prose gate for markdown |
| `tools/library_doc.py` | writes `docs/library.md` from `library.json` |
| `tools/sample.py`, `tools/demo.py`, `tools/demo.js` | sample database, and a static demo site built on it |
| `library.json` | included lessons, drills, setup lessons and regimens |
| `tools/drive.py` | invented drive sent to the service as telemetry, for the live strip with no game |
| `tools/firefox.mjs`, `tools/check_page.mjs` | headless Firefox, and the page check of the end to end gate |
| `packaging/` | user unit, release tarball script, AUR package files |
| `docs/` | install and configuration, the included library, and pictures of the page for this document |
| `DESIGN.md`, `ROADMAP.md` | design decisions and planned work |

## License

GPL-3.0-or-later. See `LICENSE`. Tables in `names_dr2.py` are from dr2_logger under the MIT licence, with its notice in that file.
