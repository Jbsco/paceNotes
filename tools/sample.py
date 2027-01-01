#!/usr/bin/env python3
"""Builds a sample panel database: an invented driving history with invented stages, traces, split times and done marks.

    tools/sample.py OUT.db

Every figure comes from a fixed seed, and dates end today, so each day's build has the same history, counted back from that day.
"""
import datetime
import json
import math
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pace_notes  # noqa: E402
import recorder  # noqa: E402

STEP = 5.0
CARS = (("acr", "Mini Cooper S 1275", "fwd"), ("acr", "Lancia Fulvia HF", "fwd"), ("acr", "Alfa Romeo GTA 1300 Junior", "rwd"),
        ("acr", "Fiat 124 Abarth", "rwd"), ("acr", "Alpine A110", "rwd"), ("acr", "Fiat 131 Abarth", "rwd"),
        ("dr2", "Ford Escort Mk II", "rwd"), ("dr2", "Lancia Stratos", "rwd"), ("dr2", "Subaru Impreza 1995", "awd"))
STAGES = (("acr", "Forest North (short, forward)", "Wales", 5.4), ("acr", "Forest North (short, reverse)", "Wales", 5.4),
          ("acr", "Forest North (full, forward)", "Wales", 11.6), ("acr", "Forest South (full, forward)", "Wales", 5.0),
          ("acr", "Vineyard Road (full, reverse)", "Alsace", 9.8), ("acr", "Olive Hill (full, forward)", "Greece", 10.4),
          ("dr2", "Sweet Lamb", "Powys, United Kingdom", 9.9), ("dr2", "Dyffryn Afon", "Powys, United Kingdom", 5.7),
          ("dr2", "Fferm Wynt", "Powys, United Kingdom", 5.7))


def road(rng, metres):
    """An invented stage as distance, x, z and curvature for each 5 m: long sweeps, short bends and a few hairpins."""
    waves = [(rng.uniform(40, 420), rng.uniform(0, 6.28), rng.uniform(0.002, 0.011)) for _ in range(7)]
    tight = [(rng.uniform(300, metres - 200), rng.choice((-1, 1)) * rng.uniform(0.05, 0.085)) for _ in range(max(2, int(metres / 1400)))]
    heading, x, z, rows = rng.uniform(0, 6.28), 0.0, 0.0, []
    for i in range(int(metres / STEP) + 1):
        s = i * STEP
        bend = sum(size * math.sin(s / length + phase) for length, phase, size in waves)
        bend += sum(size * math.exp(-((s - at) / 18.0) ** 2) for at, size in tight)
        heading += bend * STEP
        x, z = x + STEP * math.cos(heading), z + STEP * math.sin(heading)
        rows.append((s, x, z, bend))
    return rows


def pace(path, top=36.0, grip=5.5, drive=3.0, brakes=6.5):
    """Speed in m/s at each point of a stage: held by its bends, then by what the car can gain and shed in 5 m."""
    speed = [min(top, math.sqrt(grip / max(abs(bend), 1e-4))) for _, _, _, bend in path]
    speed[0] = 0.5
    for i in range(1, len(speed)):
        speed[i] = min(speed[i], math.sqrt(speed[i - 1] ** 2 + 2 * drive * (1 - 0.7 * speed[i - 1] / top) * STEP))
    for i in range(len(speed) - 2, -1, -1):
        speed[i] = min(speed[i], math.sqrt(speed[i + 1] ** 2 + 2 * brakes * STEP))
    return speed


def trace(path, speed, seconds, rng, trouble=(), crashes=()):
    """One run of a stage in a given time, as trace rows. Trouble spots each cost about their seconds on this run.

    Each crash is a place, seconds and a kind: an off or a spin that nearly stops the car there. After an off the
    car backs out of it in reverse gear. Heading against
    travel grows with cornering load, more at this run's trouble spots, and far more in a spin.
    """
    waves = [(rng.uniform(400, 1900), rng.uniform(0, 6.28), rng.uniform(0.004, 0.012)) for _ in range(4)]
    lost = [(at, max(0.0, rng.gauss(mean, mean * 0.45))) for at, mean in trouble]
    steps, extra = [], []
    for (s, _, _, _), a, b in zip(path, speed, speed[1:]):
        slow = 1.0 + sum(size * math.sin(s / length + phase) for length, phase, size in waves)
        steps.append(STEP / max((a + b) / 2, 0.5) * slow + sum(cost * math.exp(-((s - at) / 45.0) ** 2) / 16.0 for at, cost in lost))
        extra.append(sum(cost * math.exp(-((s - at) / 8.0) ** 2) / 2.84 for at, cost, _ in crashes))
    scale, clock, rows, noise = (seconds - sum(extra)) / sum(steps), 0.0, [], random.Random(round(seconds * 1000))
    for i, (s, x, z, bend) in enumerate(path):
        took = steps[min(i, len(steps) - 1)] * scale + extra[min(i, len(extra) - 1)]
        kmh = STEP / took * 3.6 if i else 2.0
        gain = (speed[min(i + 1, len(speed) - 1)] ** 2 - speed[i] ** 2) / (2 * STEP)
        gear = 1 + sum(kmh > mark for mark in (38, 66, 98))
        low, high = (0, 38, 66, 98)[gear - 1], (38, 66, 98, 135)[gear - 1]
        backing = any(kind == "off" and 0 <= s - at <= 10 for at, _, kind in crashes) and kmh < 15
        rows.append([round(s, 1), round(clock, 3), round(kmh, 1), round(min(1.0, max(0.0, 0.3 + gain / 3.0 + rng.gauss(0, 0.04))) if gain > -0.4 else 0.0, 3),
                     round(min(1.0, max(0.0, -gain / 6.5)), 3), round(max(-1.0, min(1.0, bend * 14 + rng.gauss(0, 0.02))), 3), "R" if backing else str(gear),
                     int(1700 + 4600 * (kmh - low) / (high - low)), round(x, 1), round(z, 1),
                     round(min(180.0, max(0.0, 0.6 + 0.8 * (kmh / 3.6) ** 2 * abs(bend) + abs(noise.gauss(0, 1.4))
                               + sum(22 * min(1.2, 0.4 + cost) * math.exp(-((s - at) / 45.0) ** 2) for at, cost in lost)
                               + sum(130 * math.exp(-((s - at) / 10.0) ** 2) for at, _, kind in crashes if kind == "spin"))), 1)])
        clock += took
    return rows


def drive(rows, start=40.0, seconds=60.0, rate=100):
    """Part of a trace as live readings at the rate a game sends them, each a row of the live stream.

    A row is milliseconds, km/h, engine speed, throttle, brake, gear, stage clock, share of the stage, and place
    as x and z. Road speed and place run straight between trace rows. Each pedal follows its trace value as a foot
    moves, and engine speed follows road speed in each gear.
    """
    marks, out, at, end = (0, 38, 66, 98, 135), [], 0, rows[-1]
    throttle, brake, rpm = rows[0][3], rows[0][4], None
    for step in range(int(min(seconds, end[1] - start) * rate)):
        clock = start + step / rate
        while at + 2 < len(rows) and rows[at + 1][1] <= clock:
            at += 1
        a, b = rows[at], rows[at + 1]
        share = min(1.0, max(0.0, (clock - a[1]) / max(b[1] - a[1], 1e-6)))
        kmh, gear = a[2] + (b[2] - a[2]) * share, int(a[6])
        throttle += (a[3] - throttle) * (1 - math.exp(-1 / (rate * 0.055)))
        brake += (a[4] - brake) * (1 - math.exp(-1 / (rate * 0.04)))
        wanted = 1700 + 4600 * (kmh - marks[gear - 1]) / (marks[gear] - marks[gear - 1])
        rpm = wanted if rpm is None else rpm + max(-25000 / rate, min(25000 / rate, wanted - rpm))
        out.append([round(step * 1000.0 / rate, 1), round(kmh, 1), round(rpm), round(throttle, 3), round(brake, 3), str(gear),
                    round(clock, 3), round((a[0] + (b[0] - a[0]) * share) / end[0], 4),
                    round(a[8] + (b[8] - a[8]) * share, 1), round(a[9] + (b[9] - a[9]) * share, 1)])
    return out


def driven(rows, until=40.0):
    """Course of a trace before a time, as rows of x, z and km/h."""
    return [[row[8], row[9], row[2]] for row in rows if row[1] < until]


def invented_drive(seconds=60.0, rate=100):
    """Live readings of one invented run, with its stage length in metres."""
    rng = random.Random(7)
    path = road(rng, 5370.0)
    rows = trace(path, pace(path), 262.0, rng)
    return drive(rows, 40.0, seconds, rate), rows[-1][0]


def stamp(day, hour, minute=0):
    return datetime.datetime.combine(day, datetime.time(hour, minute)).timestamp()


FIRST = ("Ada", "Bo", "Cy", "Di", "Eli", "Fen")
LAST = ("Marsh", "Holt", "Vance", "Quill", "Stone")
RIVALS = ("Lancia Fulvia HF", "Alfa Romeo GTA 1300 Junior", "Mini Cooper S 1275")
SKIES = ("clear", "light clouds", "clear", "heavy clouds", "light rain", "clear", "heavy fog")
HOURS = (9, 15, 18, 8)


def field(car, legs, size):
    """Made-up totals of a rally's other cars, as a weekend's save keeps them: the listed car has its place on each stage."""
    odd = random.Random(31)
    mine = [ms(text) + penalty for _, text, _, penalty in legs]
    drivers = [{"name": "LOCAL_PLAYER", "me": True, "car": car, "legs": mine}]
    for k in range(size - 1):
        times = [whole - 4000 * (place - 1 - k) - 6000 - odd.randrange(900) if k < place - 1
                 else whole + 5000 + 7500 * k + odd.randrange(900) for whole, (_, _, place, _) in zip(mine, legs)]
        drivers.append({"name": "%s%s(%s%s)" % (FIRST[k % 6], LAST[k % 5], FIRST[(k + 3) % 6], LAST[(k + 2) % 5]), "me": False,
                        "car": RIVALS[k % 3], "legs": times})
    return json.dumps({"drivers": drivers})

def ms(text):
    minutes, seconds = text.split(":")
    return round((int(minutes) * 60 + float(seconds)) * 1000)


def build(path, now=None, seed=1977):
    """Writes the sample database and returns its counts."""
    rng = random.Random(seed)
    now = (now or datetime.datetime.now()).replace(second=0, microsecond=0)
    today = now.date()
    for old in (path, path + "-wal", path + "-shm"):
        if os.path.exists(old):
            os.remove(old)
    store = pace_notes.Store(path)
    db = store.db

    def insert(table, **row):
        row.setdefault("who", "sample")
        row.setdefault("created", row.get("at") or stamp(today, 12))
        return db.execute("INSERT INTO %s(%s) VALUES(%s)" % (table, ", ".join(row), ", ".join("?" * len(row))), list(row.values())).lastrowid

    long_ago = stamp(today - datetime.timedelta(days=340), 12)
    cars = {name: insert("cars", game=game, name=name, drive=drive, created=long_ago) for game, name, drive in CARS}
    stages = {name: insert("stages", game=game, name=name, location=where, km=km, created=long_ago) for game, name, where, km in STAGES}
    sittings = []
    for back in range(335, 0, -1):
        day, free = today - datetime.timedelta(days=back), back % 7 in (2, 3)
        if rng.random() < 0.22 + 0.28 * (1 - back / 335) + (0.16 if free else 0):
            hour = rng.choice((13, 14, 15, 16)) if free else rng.choice((18, 19, 19, 20, 20, 21))
            sittings.append({"day": day, "game": "dr2" if rng.random() < (0.55 if back > 200 else 0.2) else "acr",
                             "start": stamp(day, hour, rng.randrange(0, 50)), "minutes": rng.randrange(25, 150), "runs": []})
    tonight = {"day": today, "game": "acr", "start": (now - datetime.timedelta(minutes=118)).timestamp(), "minutes": 96, "runs": []}
    sittings.append(tonight)

    def series(game, car, stage, times, first_back, incidents=0.35, ref=None):
        pool = [s for s in sittings if s["game"] == game and 0 < (today - s["day"]).days <= first_back]
        slots = sorted(rng.choices(sorted(rng.sample(range(len(pool)), min(len(pool), max(2, len(times) * 2 // 3)))), k=len(times)))
        made = []
        for slot, text in zip(slots, times):
            run = {"game": game, "car": cars[car], "stage": stages[stage], "finished": 0 if text == "dnf" else 1,
                   "time_ms": None if text == "dnf" else ms(text), "ref_ms": ms(ref) if ref and rng.random() < 0.6 else None}
            if rng.random() < 0.75:
                run.update(offs=1 + (rng.random() < 0.2) if rng.random() < incidents else 0, spins=1 if rng.random() < incidents / 3 else 0, rolls=0)
            pool[slot]["runs"].append(run)
            made.append(run)
        return made

    mini = series("acr", "Mini Cooper S 1275", "Forest North (short, forward)",
                  ["4:41.902", "4:36.118", "dnf", "4:33.540", "4:29.871", "4:30.406", "4:24.660", "4:21.937", "4:23.012", "4:18.455",
                   "4:17.120", "4:15.889", "4:16.304", "4:14.218"], 110, ref="4:02.300")
    back = series("acr", "Mini Cooper S 1275", "Forest North (short, reverse)",
                  ["4:39.775", "4:31.006", "4:26.418", "4:21.950", "4:19.337", "4:15.089"], 60)
    fulvia = series("acr", "Lancia Fulvia HF", "Forest South (full, forward)",
                    ["4:11.660", "4:07.214", "4:04.930", "dnf", "4:01.557", "3:58.208", "3:55.816", "3:52.470", "3:49.184"], 150, ref="3:41.000")
    fiat = series("acr", "Fiat 131 Abarth", "Forest North (full, forward)",
                  ["9:48.220", "9:31.704", "9:20.115", "9:08.930", "9:01.447", "8:51.060", "8:42.566"], 90)
    series("acr", "Alfa Romeo GTA 1300 Junior", "Vineyard Road (full, reverse)",
           ["8:44.310", "8:31.925", "8:26.077", "dnf", "8:15.540", "8:09.218", "8:01.336", "7:57.667"], 200, incidents=0.5)
    series("acr", "Fiat 124 Abarth", "Olive Hill (full, forward)", ["9:36.418", "9:24.050", "9:17.733", "9:09.861", "9:02.948"], 120)
    alpine = series("acr", "Alpine A110", "Forest South (full, forward)", ["4:02.915", "3:57.340", "3:54.002", "3:51.776"], 45)
    escort = series("dr2", "Ford Escort Mk II", "Sweet Lamb", ["7:24.118", "7:19.530", "7:16.902", "7:11.447", "7:12.060", "7:07.335",
                                                               "7:04.981", "7:01.726", "6:59.640", "6:58.212"], 330, ref="6:44.500")
    series("dr2", "Lancia Stratos", "Dyffryn Afon", ["3:31.480", "3:26.012", "dnf", "3:22.547", "3:19.905", "3:17.338"], 260, incidents=0.55)
    series("dr2", "Subaru Impreza 1995", "Fferm Wynt", ["3:12.660", "3:08.914", "3:06.270", "3:04.118", "3:02.775"], 300)
    for text, offs in (("4:13.640", 1), ("4:12.905", 0), ("4:11.789", 0)):
        run = {"game": "acr", "car": cars["Mini Cooper S 1275"], "stage": stages["Forest North (short, forward)"], "finished": 1,
               "time_ms": ms(text), "ref_ms": ms("4:02.300"), "offs": offs, "spins": 0, "rolls": 0}
        tonight["runs"].append(run)
        mini.append(run)
    for name, game, car, back_days, legs, place in (
        ("Wales Weekend Short", "acr", "Mini Cooper S 1275", 11, (("Forest North (full, forward)", "8:58.410", 3, 10000),
         ("Forest South (full, forward)", "3:52.118", 1, 0), ("Forest North (short, reverse)", "4:16.902", 2, 0)), (2, 31)),
        ("Greek Gravel Sprint", "acr", "Fiat 124 Abarth", 25, (("Olive Hill (full, forward)", "9:11.306", 5, 0),
         ("Olive Hill (full, forward)", "9:06.774", 3, 0)), (4, 24)),
        ("Alsace Tarmac Evening", "acr", "Alfa Romeo GTA 1300 Junior", 39, (("Vineyard Road (full, reverse)", "8:07.915", 6, 0),
         ("Vineyard Road (full, reverse)", "8:03.220", 4, 5000)), (5, 28)),
        ("Welsh Clubman Rally", "dr2", "Ford Escort Mk II", 66, (("Sweet Lamb", "7:03.118", 4, 0), ("Dyffryn Afon", "3:24.660", 6, 0),
         ("Fferm Wynt", "3:09.337", 3, 0)), (4, 20))):
        day = today - datetime.timedelta(days=back_days)
        sitting = {"day": day, "game": game, "start": stamp(day, 14, 10), "minutes": 75, "runs": []}
        sittings.append(sitting)
        rally = insert("rallies", at=sitting["start"] + 300, game=game, name=name, car=cars[car], position=place[0], field=place[1],
                       legs=len(legs), entered=1, standings=field(car, legs[:-1], place[1]) if name == "Wales Weekend Short" else None)
        fitted = {"Wales Weekend Short": ("GravelSoft", "GravelSoft", "GravelMedium"), "Greek Gravel Sprint": ("GravelHard", "GravelHard")}
        for leg, (stage, text, position, penalty) in enumerate(legs, 1):
            tyres = fitted.get(name, ())[leg - 1:leg]
            sitting["runs"].append({"game": game, "car": cars[car], "stage": stages[stage], "finished": 1, "time_ms": ms(text),
                                    "position": position, "field": place[1], "rally": rally, "leg": leg, "penalty_ms": penalty or None,
                                    "offs": 0, "spins": 0, "rolls": 0,
                                    "tyres": json.dumps({"wheels": [tyres[0]] * 4, "spares": ["GravelSoft"]}) if tyres else None})
    for sitting in sittings:
        clock = sitting["start"] + 420
        for run in sitting["runs"]:
            clock += (run["time_ms"] or 150000) / 1000 + rng.randrange(120, 420)
            run["at"] = clock
            if run["game"] == "acr":
                day = sitting["day"].toordinal()
                run["air_c"] = round(4.0 + 9.0 * math.sin(day * 0.7), 1)
                if run["finished"] and (today - sitting["day"]).days % 4 != 3:
                    sky = "light snow" if run["air_c"] < -4 else SKIES[day % len(SKIES)]
                    run["weather"] = json.dumps({"type": sky, "random": False, "time_s": HOURS[day // 4 % len(HOURS)] * 3600,
                                                 "wet": 0.2 if "rain" in sky else 0.0, "snow": 0.0, "grip": 4, "time_speed": 1})
            run["id"] = insert("runs", **run)
        seconds = max(sitting["minutes"] * 60, clock - sitting["start"] + 300) if sitting["runs"] else sitting["minutes"] * 60
        if sitting is tonight:
            seconds = min(seconds, now.timestamp() - sitting["start"] - 240)
        insert("seat", game=sitting["game"], start=sitting["start"], last_seen=sitting["start"] + seconds, seconds=seconds,
               source="steam" if rng.random() < 0.8 else "manual", is_open=0, created=sitting["start"])

    def traced(runs, metres, count, trouble, path=None, **car):
        path = path or road(rng, metres)
        speed = pace(path, **car)
        done = [run for run in runs if run["finished"]]
        best = min(done, key=lambda run: run["time_ms"])
        for run in done[-count:]:
            spots, behind = random.Random(run["id"]), (run["time_ms"] - best["time_ms"]) / 1000
            crashes = [(spots.choice(trouble)[0] + spots.uniform(-60, 60), spots.uniform(7, 16), "off") for _ in range(run.get("offs") or 0)]
            crashes += [(spots.uniform(300, metres - 300), spots.uniform(2.5, 5), "spin") for _ in range(run.get("spins") or 0)]
            share = min(1.0, 0.8 * behind / sum(cost for _, cost, _ in crashes)) if crashes else 1.0
            crashes = [(at, cost * share, kind) for at, cost, kind in crashes] if share * min([cost for _, cost, _ in crashes] or [9]) >= 2.0 else []
            rows = trace(path, speed, run["time_ms"] / 1000, rng, () if run is best else trouble, crashes)
            marks = None if run.get("offs") is None or (not crashes and (run.get("offs") or run.get("spins"))) else []
            for at, _, kind in sorted(crashes):
                row = min(rows, key=lambda r: abs(r[0] - at - (STEP if kind == "off" else 0)))
                marks.append([row[1], kind, row[0]])
            db.execute("INSERT INTO traces(run, data, metres, pauses, stops, top_kmh, incidents) VALUES(?, ?, ?, 0, 0, ?, ?)",
                       (run["id"], recorder.pack(rows), rows[-1][0], max(row[2] for row in rows),
                        None if marks is None else json.dumps(marks)))
        return path, speed

    stage = traced(mini, 5370.0, 10, ((760, 1.3), (2250, 0.8), (3740, 1.0), (4620, 0.5)))
    traced(back, 5410.0, 3, ((1500, 0.9), (3900, 0.8)))
    south, _ = traced(fulvia, 5030.0, 4, ((900, 0.8), (2700, 1.0), (4300, 0.6)))
    traced(alpine, 5030.0, 2, ((1600, 0.7), (3500, 0.9)), path=south, top=39.0, grip=6.2, drive=3.4)
    traced(fiat, 11620.0, 3, ((2400, 1.2), (6100, 1.0), (9800, 0.9)))
    traced(escort, 9900.0, 4, ((1800, 1.0), (5200, 1.2), (8100, 0.7)))
    hurt = [run for run in escort if run["finished"]][-1]["id"]
    rows = recorder.unpack(db.execute("SELECT data FROM traces WHERE run = ?", (hurt,)).fetchone()[0])
    stop = next(row for row in rows if row[0] >= 5260.0)
    flat = [next(row for row in rows if row[0] >= metres) for metres in (2100.0, 3600.0)]
    db.execute("UPDATE traces SET wheels = ?, flats = ? WHERE run = ?", (json.dumps([[stop[1], "rear left", stop[0], rows[-1][0]]]),
               json.dumps([[flat[0][1], "front right", flat[0][0], flat[1][0]]]), hurt))
    for stage_id, game in db.execute("SELECT id, game FROM stages").fetchall():
        points = 7 if game == "dr2" else 2 + stage_id % 3
        shares = [(i + 1) / (points + 1) for i in range(points)]
        runs = db.execute("SELECT id, time_ms FROM runs WHERE stage = ? AND finished = 1", (stage_id,)).fetchall()
        cuts, profile = {}, [1.0 / (points + 1)] * (points + 1)
        for run_id, time_ms in runs:
            found = db.execute("SELECT data FROM traces WHERE run = ?", (run_id,)).fetchone()
            if found:
                rows = recorder.unpack(found[0])
                marks = [row[0] for row in rows]
                cuts[run_id] = [round(1000 * recorder.clock_at(rows, marks, share * marks[-1])) for share in shares]
                edges = [0] + cuts[run_id] + [time_ms]
                profile = [(b - a) / time_ms for a, b in zip(edges, edges[1:])]
        for run_id, time_ms in runs:
            if run_id not in cuts:
                wobble = random.Random(run_id)
                parts = [share * (1 + wobble.gauss(0, 0.01)) for share in profile]
                cuts[run_id] = [round(time_ms * sum(parts[:i + 1]) / sum(parts)) for i in range(points)]
            cut = cuts[run_id]
            if all(b > a for a, b in zip([0] + cut, cut + [time_ms])):
                db.execute("UPDATE runs SET splits = ? WHERE id = ?", (json.dumps(cut), run_id))
    for pos, (title, car, drill, status) in enumerate((
        ("Momentum and clean lines", "Mini Cooper S 1275", "Left-foot braking to tuck the nose in mid-corner, and small controlled lifts at turn-in to rotate the car.", "done"),
        ("Patience before the throttle", "Lancia Fulvia HF", "Nose-heavy front-wheel drive that pushes wide. Wait for the nose before adding throttle.", "done"),
        ("Catching slides", "Alfa Romeo GTA 1300 Junior", "Hold a small throttle slide through medium corners. Trade steering for throttle, and unwind early when grip comes back.", "active"),
        ("Throttle on exit", "Fiat 124 Abarth", "A one-second squeeze to full throttle as the wheels straighten on exit.", "todo"),
        ("Trail braking", "Alpine A110", "Carry a little brake to the turn-in point and release it smoothly, never abruptly.", "todo"),
        ("Gear choice and throttle at power", "Fiat 131 Abarth", "Use a higher gear in slippery corners, and feed in throttle progressively.", "todo")), 1):
        insert("plan", pos=pos, game="acr", car=cars[car], title=title, drill=drill, criterion="three clean stage runs in a row",
               status=status, changed=stamp(today - datetime.timedelta(days=40 - 6 * pos), 20))
    warm = insert("plan", pos=7, game="acr", title="Two calm warm-up runs", status="active", changed=stamp(today - datetime.timedelta(days=3), 20),
                  drill="Start each sitting with two runs at seventy percent before pushing.", criterion="two clean runs at the start of a sitting")
    for run in tonight["runs"]:
        db.execute("UPDATE runs SET step = ? WHERE id = ?", (warm, run["id"]))
    insert("plan", pos=8, game="acr", title="Regular seat time", lesson="seat-time-week", status="active", which='{"fill":"seat"}',
           drill="Drive three or more sittings a week, each with a warm-up and a cool-down.", criterion="Four weeks with at least three sittings each.",
           changed=stamp(today - datetime.timedelta(days=30), 20))
    insert("plan", pos=9, title="One change at a time", lesson="one-change", status="todo", which='{"fill":"changes"}',
           drill="Change one setting, drive the same stage, and give the change a verdict.", criterion="Five changes in the panel, each with a verdict.",
           changed=stamp(today - datetime.timedelta(days=30), 20))
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "library.json"), encoding="utf-8") as fh:
        firsts = [item["id"] for item in json.load(fh)["items"] if item["level"] == 1][:7]
    for back_days, item in zip((80, 74, 66, 59, 47, 38, 21), firsts):
        db.execute("INSERT INTO completions(item, at, plan) VALUES(?, ?, NULL)", (item, stamp(today - datetime.timedelta(days=back_days), 21)))
    for back_days, kind, car, area, was, new, why, verdict in (
        (3, "setup", "Mini Cooper S 1275", "Brake bias", "62 %", "58 %", "Front wheels locked into slow corners.", "better"),
        (9, "setup", "Mini Cooper S 1275", "Rear anti-roll bar", "soft", "medium", "More rotation on corner entry.", "better"),
        (16, "rig", None, "Force feedback strength", "70 %", "90 %", "Front grip was hard to feel on gravel.", "better"),
        (24, "setup", "Fiat 131 Abarth", "Final drive", "4.3", "4.6", "Third gear ran out before the long straight ended.", "same"),
        (31, "rig", None, "Wheel rotation", "900 deg", "540 deg", "Too much arm travel in hairpins.", "better"),
        (45, "setup", "Lancia Fulvia HF", "Ride height", "standard", "10 mm lower at the front", "Less push in fast corners.", "worse"),
        (58, "rig", None, "Brake damper stack", "4 black, 4 yellow", "4 black, 4 grey", "Softer start of brake travel.", "better")):
        at = stamp(today - datetime.timedelta(days=back_days), 19, 30)
        insert("changes", at=at, kind=kind, game="acr", car=cars[car] if car else None, area=area, was=was, now=new, why=why,
               verdict=verdict, verdict_at=at + 5 * 86400)
    named = {}
    for car, name, surface, first, values, note in (
        ("Mini Cooper S 1275", "Gravel base", "Gravel", 120, (("Rear anti-roll bar", "soft"), ("Brake bias", "62 %"), ("Ride height", "standard")), None),
        ("Mini Cooper S 1275", "Gravel, freer rear", "Gravel", 9, (("Rear anti-roll bar", "medium"), ("Brake bias", "62 %"), ("Ride height", "standard")),
         "Turns in better on short stages."),
        ("Lancia Fulvia HF", "Standard", None, 100, (), None),
        ("Lancia Fulvia HF", "Lower front", "Gravel", 45, (("Ride height", "10 mm lower at the front"),), "Pushed wide in fast corners.")):
        at = stamp(today - datetime.timedelta(days=first), 19, 30)
        named[name] = insert("setups", game="acr", car=cars[car], name=name, surface=surface, sheet=json.dumps(values), sheet_at=at,
                             note=note, created=at)
        insert("fitted", at=at, game="acr", car=cars[car], setup=named[name])
    insert("fitted", at=stamp(today - datetime.timedelta(days=38), 19), game="acr", car=cars["Lancia Fulvia HF"], setup=named["Standard"])
    for back_days, kind, text in (
        (0, "goal", "Hold the 4:11 on Forest North short for three runs before moving to the Fulvia."),
        (2, "lesson", "Lifting earlier into the 0.7 km left costs nothing and saves the exit."),
        (8, "lesson", "A softer brake pedal start made trail braking far easier to repeat."),
        (19, "note", "Rear-wheel drive cars want one gear higher than feels natural on loose gravel."),
        (33, "goal", "Finish a rally weekend with no time penalty.")):
        insert("notes", at=stamp(today - datetime.timedelta(days=back_days), 21, 15), kind=kind, text=text, game="acr")
    db.commit()
    counts = {table: db.execute("SELECT count(*) FROM %s" % table).fetchone()[0]
              for table in ("runs", "seat", "traces", "rallies", "changes", "plan", "notes", "setups")}
    minutes = {game: round(sum(row[0] for row in db.execute("SELECT seconds FROM seat WHERE game = ?", (game,))) / 60) for game in ("acr", "dr2")}
    db.close()
    return {"counts": counts, "minutes": minutes, "stage": stage}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: sample.py OUT.db")
    print(build(sys.argv[1])["counts"])
