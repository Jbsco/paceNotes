# Design decision ledger

Each decision is dated and numbered. A reversal gets a new entry, never an edit.

## D1. GPL-3.0-or-later license (2026-12-17)

We chose GPL-3.0-or-later so that a derived panel stays open.

## D2. Scope and non-goals (2026-12-17)

Pace Notes is a log of sim driving practice and a page that draws it. Each row records what was driven, changed or noted, entered on the page or through the API.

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

Telemetry reaches Pace Notes as UDP datagrams on the loopback address. DiRT Rally 2.0 sends them itself. Assetto Corsa titles publish shared memory pages instead, so a small bridge program runs beside such a game and sends each page unchanged behind a 12-byte header.

Pace Notes counts datagrams and keeps each one unchanged in gzip files under its state folder, up to a size limit. Decoders are written against kept captures, where each field can be checked against what was driven.

Under Wine or Proton, the bridge must join its game's own Wine server. Pace Notes reads the game's process for its Wine program and environment, and starts the bridge with those, inside the game's container when it has one. It tries each way in turn and remembers the one that worked.

## D10. Imports from files that games and Steam keep (2026-12-17)

Steam's process log and a game's save already record past sittings and stage results. The service reads them on a timer and adds rows, so less is typed.

- Each imported row names its source and keeps a key to its origin. Deleting such a row keeps its key, so no later import brings it back.
- Logged sessions become sittings only where no seat row of their game overlaps them, so the watch and the log never count one sitting twice.
- Saved stage records are found by a pattern of fields, each one checked: rows numbered in order, rising times, steps that match, two zeros and a plausible date. Candidates that fail a check are skipped.
- Imports never edit or remove a row entered on the page or through the API.
