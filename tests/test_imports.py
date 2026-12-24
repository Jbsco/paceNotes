import json
import os
import struct
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import imports  # noqa: E402
import pace_notes  # noqa: E402


def fstring(text):
    raw = text.encode() + b"\0"
    return struct.pack("<i", len(raw)) + raw


def record(stage, car, totals, when, event=None, bad_zero=False, penalty=0.0):
    rows = [(0, 0.0, 0.0)] + [(k + 1, t, t - ([0.0] + totals)[k]) for k, t in enumerate(totals)]
    body = fstring(stage) + struct.pack("<ii", 1, 0) + fstring(car) + struct.pack("<i", len(rows))
    body += b"".join(struct.pack("<iff", *row) for row in rows)
    ticks = int(when * 1e7) + imports.TICKS_1970
    body += struct.pack("<fiiq", penalty, 1 if bad_zero else 0, 0, ticks)
    head = (fstring(event) + struct.pack("<i", 1)) if event else b""
    return head + body


def circuit(stage, car, laps, when, event=None):
    """An entry of several laps: each lap is (split and lap totals, penalty)."""
    body = fstring(stage) + struct.pack("<i", len(laps))
    for index, (totals, penalty) in enumerate(laps):
        rows = [(0, 0.0, 0.0)] + [(k + 1, t, t - ([0.0] + totals)[k]) for k, t in enumerate(totals)]
        body += struct.pack("<i", index) + fstring(car) + struct.pack("<i", len(rows))
        body += b"".join(struct.pack("<iff", *row) for row in rows) + struct.pack("<fii", penalty, 0, 0)
    body += struct.pack("<q", int(when * 1e7) + imports.TICKS_1970)
    return ((fstring(event) + struct.pack("<i", 1)) if event else b"") + body


LAPS = [([23.283, 44.251, 60.898], 0.0), ([27.893, 48.085, 64.711], 12.932), ([22.464, 42.085, 58.715], 0.0)]
PRACTICE, ATTACK, WEEKEND = ("RaceEventRaceSettingsFreePracticeComponent", "RaceEventRaceSettingsTimeAttackComponent",
                             "RaceEventRaceSettingsRallyWeekendComponent")


def block(kind=0, hour=9.0, seed=1, random=0, wet=0.0, snow=0.0, grip=4, speed=1):
    """The 42 bytes a save keeps for one stage's weather and start time."""
    return (struct.pack("<BfI", kind, 0.5, random) + struct.pack("<BfI", 0, 0.25, 0) + bytes([1, 2]) + bytes(4)
            + struct.pack("<fiffBB", hour * 3600.0, seed, wet, snow, speed, grip))


def settings(part, first, stages=(), name="WalesWeekendShort"):
    """A mode's settings part: its block, and for a weekend a calendar with a set block and a reset block per stage."""
    body = bytes(21) + first + bytes(30)
    if stages:
        body += fstring(name) + struct.pack("<i", len(stages))
        for stage, one in stages:
            body += struct.pack("<i", 0) + fstring(stage) + one + block(seed=99) + fstring("NoZone")
        body += bytes(24)
    return fstring(part) + struct.pack("<i", len(body)) + body


def results(key, *records):
    return fstring(key) + struct.pack("<i", len(records)) + b"".join(records)


class Texts(unittest.TestCase):
    def test_one_byte_and_two_byte_text(self):
        plain = fstring("MiniCooperS1275")
        self.assertEqual(imports.read_text(b"xx" + plain + b"yy", 2), ("MiniCooperS1275", 2 + len(plain)))
        wide = "Sj\u00f6holm(Li)\0".encode("utf-16-le")
        blob = struct.pack("<i", -12) + wide
        self.assertEqual(imports.read_text(blob, 0, imports.PRINTED, 200), ("Sj\u00f6holm(Li)", len(blob)))
        self.assertEqual(imports.read_text(blob, 0), (None, 0), "a code holds letters, digits and underscores only")

    def test_not_a_text(self):
        plain = fstring("MiniCooperS1275")
        for blob in (plain[:-1] + b"x", plain[:-3], struct.pack("<i", 500) + b"a" * 499 + b"\0",
                     struct.pack("<i", 1) + b"\0", struct.pack("<i", 5) + b"a b!\0", b"\x05\0"):
            self.assertEqual(imports.read_text(blob, 0), (None, 0), blob[:12])
        self.assertEqual(imports.read_text(plain, len(plain) - 2), (None, len(plain) - 2))


class Names(unittest.TestCase):
    def test_words(self):
        for code, name in (("Fiat131Abarth", "Fiat 131 Abarth"), ("MiniCooperS1275", "Mini Cooper S1275"),
                           ("SubaruImprezaS3", "Subaru Impreza S3"), ("LanciaRally037Evo2", "Lancia Rally 037 Evo 2")):
            self.assertEqual(imports.words(code), name)

    def test_weather_text(self):
        kept = {"type": "light rain", "random": False, "time_s": 55800, "wet": 0.2, "snow": 0.0, "grip": 2, "time_speed": 1}
        self.assertEqual(pace_notes.weather_text(json.dumps(kept)), "light rain 15:30")
        self.assertEqual(pace_notes.weather_text(json.dumps(dict(kept, random=True))), "random weather 15:30",
                         "a type the game drew by itself is not named")
        self.assertEqual([pace_notes.weather_text(text) for text in (None, "", "{", "[]", '{"type": "clear"}')], [""] * 5)

    def test_stage_names(self):
        self.assertEqual(imports.stage_name("WelesS3HafrenNorthFullForward"), ("Hafren North (full, forward)", "Wales"))
        self.assertEqual(imports.stage_name("AlsaceS2MunsterShort1Forward"), ("Munster (short 1, forward)", "Alsace"))
        self.assertEqual(imports.stage_name("MonteCarloS2SisteronCut2Reverse"), ("Sisteron (cut 2, reverse)", "Monte Carlo"))
        self.assertEqual(imports.stage_name("LivignoTestTrack01FullReverse"), ("Test Track 01 (full, reverse)", "Livigno"))
        self.assertIsNone(imports.stage_name("DefaultFreePractice"))


class Saves(unittest.TestCase):
    def test_records(self):
        when = 1797400000.0
        blob = (b"\x07junk" + fstring("DefaultFreePractice") + struct.pack("<i", 2)
                + record("WelesS3HafrenNorthFullForward", "Fiat131Abarth", [176.333, 448.994, 786.646], when)
                + record("GreeceS4LoutrakiFullForward", "MiniCooperS1275", [142.164, 542.948], when + 60)
                + record("AlsaceS2MunsterShort1Forward", "MiniCooperS1275", [113.065, 305.0], when + 120, "FWD_Event_0")
                + record("AlsaceS2MunsterFullReverse", "Fiat131Abarth", [76.0, 70.0], when)
                + record("AlsaceS2MunsterFullReverse", "Fiat131Abarth", [76.0, 90.0], when, bad_zero=True) + b"tail")
        found = imports.acr_records(blob)
        self.assertEqual([(r["stage"], r["time_ms"]) for r in found],
                         [("WelesS3HafrenNorthFullForward", 786646), ("GreeceS4LoutrakiFullForward", 542948),
                          ("AlsaceS2MunsterShort1Forward", 305000)], "falling times and a non-zero field are refused")
        self.assertEqual(found[0]["splits_ms"], [176333, 448994])
        self.assertAlmostEqual(found[0]["at"], when, places=3)
        self.assertEqual([r["event"] for r in found], [None, None, "FWD_Event_0"])
        self.assertEqual([r["penalty_ms"] for r in found], [0, 0, 0])

    def test_circuit_entry_gives_a_record_for_each_lap(self):
        when = 1797400000.0
        found = imports.acr_records(b"junk" + circuit("LivignoTestTrack01FullReverse", "MiniCooperS1275", LAPS, when, "FWD_Event_5")
                                    + record("AlsaceS2MunsterShort1Forward", "MiniCooperS1275", [113.065, 305.0], when + 900))
        self.assertEqual([(r["stage"], r["lap"], r["time_ms"], r["penalty_ms"], r["event"]) for r in found],
                         [("LivignoTestTrack01FullReverse", 1, 60898, 0, "FWD_Event_5"),
                          ("LivignoTestTrack01FullReverse", 2, 64711, 12932, "FWD_Event_5"),
                          ("LivignoTestTrack01FullReverse", 3, 58715, 0, "FWD_Event_5"),
                          ("AlsaceS2MunsterShort1Forward", None, 305000, 0, None)])
        self.assertEqual(found[1]["splits_ms"], [27893, 48085])
        for one, after in zip(found, (0.0, 60.898, 125.609)):
            self.assertAlmostEqual(one["at"], when + after, places=2, msg="a lap starts where the laps before it end")
        cut = circuit("LivignoTestTrack01FullReverse", "MiniCooperS1275", LAPS, when)
        self.assertEqual(imports.acr_records(cut[:-30] + b"\0" * 30), [], "an entry cut short gives no lap")

    def test_result_after_another_has_its_event_s_name(self):
        when = 1797400000.0
        first = record("AlsaceS4SaverneFullForward", "Peugeot208Rally4", [120.0, 339.82], when)
        second = record("AlsaceS4SaverneFullForward", "Peugeot208Rally4", [120.0, 329.588], when + 600)
        third = record("WelesS4HafrenSouthFullForward", "MiniCooperS1275", [100.0, 254.4], when + 900)
        blob = (fstring("Saverne_Full_F") + struct.pack("<i", 2) + first + second + third + b"gap" + second
                + fstring("DefaultRally") + struct.pack("<i", 1) + third)
        self.assertEqual([r["event"] for r in imports.acr_records(blob)], ["Saverne_Full_F", "Saverne_Full_F", None, None, None],
                         "an event names as many results as it counts, and a mode of the game names none")

    def test_record_has_the_key_of_its_results_as_its_mode(self):
        when = 1797400000.0
        blob = (results("DefaultFreePractice", record("WelesS3HafrenNorthCut2Forward", "MiniCooperS1275", [100.0, 251.257], when),
                        record("WelesS3HafrenNorthCut2Forward", "MiniCooperS1275", [100.0, 250.0], when + 600))
                + results("Saverne_Full_F", record("AlsaceS4SaverneFullForward", "Peugeot208Rally4", [120.0, 339.82], when + 900))
                + b"gap" + record("AlsaceS4SaverneFullForward", "Peugeot208Rally4", [120.0, 329.588], when + 1200))
        self.assertEqual([(r["mode"], r["event"]) for r in imports.acr_records(blob)],
                         [("DefaultFreePractice", None), ("DefaultFreePractice", None), ("Saverne_Full_F", "Saverne_Full_F"),
                          (None, None)])

    def test_settings_give_weather_and_start_time_of_each_mode(self):
        stages = [("WelesS3HafrenNorthFullForward", block(hour=8.0, seed=5)),
                  ("WelesS4HafrenSouthFullForward", block(kind=5, hour=15.5, seed=6, wet=0.2, grip=2))]
        blob = (b"junk" + settings(PRACTICE, block(kind=4, hour=9.0, seed=2)) + settings(WEEKEND, block(hour=8.0, seed=5), stages)
                + settings(ATTACK, block(kind=10, hour=18.0, seed=3, random=1, speed=0)) + b"tail")
        found = imports.acr_settings(blob)
        self.assertEqual(found["DefaultFreePractice"], {"next": {
            "type": "heavy fog", "random": False, "time_s": 32400, "wet": 0.0, "snow": 0.0, "grip": 4, "time_speed": 1,
            "seed": 2}, "stages": []})
        self.assertEqual((found["DefaultTimeAttack"]["next"]["type"], found["DefaultTimeAttack"]["next"]["random"],
                          found["DefaultTimeAttack"]["next"]["time_speed"]), ("blizzard", True, 0))
        self.assertEqual([(stage, one["type"], one["time_s"], one["wet"], one["grip"], one["seed"])
                          for stage, one in found["DefaultRally"]["stages"]],
                         [("WelesS3HafrenNorthFullForward", "clear", 28800, 0.0, 4, 5),
                          ("WelesS4HafrenSouthFullForward", "light rain", 55800, 0.2, 2, 6)])

    def test_settings_with_a_value_the_game_does_not_write_are_left_out(self):
        for name, bad in (("a weather type past the last", block(kind=11)), ("a start time past midnight", block(hour=24.0)),
                          ("a start time that is no number", block(hour=float("nan"))), ("a grip level past the best", block(grip=5)),
                          ("wetness over one", block(wet=1.5))):
            self.assertEqual(imports.acr_settings(settings(PRACTICE, bad)), {}, name)
        self.assertEqual(imports.acr_settings(settings(PRACTICE, block())[:-40]), {}, "a part cut short")
        self.assertEqual(imports.acr_settings(settings(PRACTICE, block()) + settings(PRACTICE, block())), {}, "a part found twice")
        stages = [("WelesS3HafrenNorthFullForward", block()), ("WelesS4HafrenSouthFullForward", block(kind=200))]
        self.assertEqual(imports.acr_settings(settings(WEEKEND, block(), stages))["DefaultRally"]["stages"], [],
                         "a calendar with a stage that does not read gives no stage")

    def test_record_keeps_its_penalty(self):
        when = 1797400000.0
        found = imports.acr_records(record("AlsaceS4SaverneFullForward", "Peugeot208Rally4", [120.0, 339.82], when, penalty=43.0)
                                    + record("AlsaceS4SaverneFullForward", "Peugeot208Rally4", [120.0, 329.588], when + 600,
                                             penalty=float("nan")))
        self.assertEqual([(r["time_ms"], r["penalty_ms"]) for r in found], [(339820, 43000), (329588, 0)],
                         "a penalty the save cannot give reads as none and keeps its record")


class SteamLog(unittest.TestCase):
    def test_sessions(self):
        lines = ["[2026-01-01 10:00:00] AppID 3917090 adding PID 1 as a tracked process \"x\"",
                 "[2026-01-01 10:00:00] AppID 3917090 adding PID 2 as a tracked process",
                 "[2026-01-01 10:20:00] AppID 3917090 no longer tracking PID 1",
                 "[2026-01-01 10:30:00] AppID 3917090 no longer tracking PID 2",
                 "[2026-01-01 11:00:00] AppID 690790 adding PID 9 as a tracked process",
                 "[2026-01-01 11:05:00] AppID 555 adding PID 7 as a tracked process",
                 "[2026-01-01 12:00:00] AppID 690790 adding PID 3 as a tracked process"]
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "gameprocess_log.txt")
            with open(path, "w") as fh:
                fh.write("\n".join(lines) + "\n")
            found = imports.steam_sessions([path, path], {"3917090", "690790"})
        start = time.mktime(time.strptime("2026-01-01 10:00:00", "%Y-%m-%d %H:%M:%S"))
        self.assertEqual(found, [("3917090", start, start + 1800)], "a session still open is left out")

    def test_start_with_no_end_is_dropped(self):
        lines = ["[2026-01-01 10:00:00] AppID 3917090 adding PID 4321 as a tracked process",
                 "[2026-01-03 18:00:00] AppID 3917090 adding PID 50 as a tracked process",
                 "[2026-01-03 18:40:00] AppID 3917090 no longer tracking PID 50",
                 "[2026-01-03 19:00:00] AppID 3917090 no longer tracking PID 4321"]
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "gameprocess_log.txt")
            with open(path, "w") as fh:
                fh.write("\n".join(lines) + "\n")
            found = imports.steam_sessions([path], {"3917090"})
        start = time.mktime(time.strptime("2026-01-03 18:00:00", "%Y-%m-%d %H:%M:%S"))
        self.assertEqual(found, [("3917090", start, start + 2400)], "a start left open for days neither blocks nor stretches a session")


class Importer(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        f = self.folder.name
        self.log = os.path.join(f, "gameprocess_log.txt")
        self.save = os.path.join(f, "save.sav")
        self.config = pace_notes.load_config(os.devnull + ".none")
        self.config["steam_logs"] = os.path.join(f, "gameprocess_log*.txt")
        self.config["games"][0]["save"] = {"kind": "acr-gvas", "path": self.save}
        self.panel = pace_notes.Panel(self.config, pace_notes.Store(":memory:"))
        self.addCleanup(self.panel.store.db.close)
        self.panel.steam_cache = (time.time() + 1e9, {"acr": {"minutes": 100, "last_played": None}})
        self.importer = imports.Importer(self.panel, self.config)
        with open(self.log, "w") as fh:
            fh.write("[2026-01-01 10:00:00] AppID 3917090 adding PID 1 as a tracked process\n"
                     "[2026-01-01 10:30:00] AppID 3917090 no longer tracking PID 1\n"
                     "[2026-01-02 10:00:00] AppID 3917090 adding PID 1 as a tracked process\n"
                     "[2026-01-02 10:20:00] AppID 3917090 no longer tracking PID 1\n")
        with open(self.save, "wb") as fh:
            fh.write(record("WelesS3HafrenNorthFullForward", "Fiat131Abarth", [176.333, 786.646], 1797400000.0))
        self.panel.add_car({"game": "acr", "name": "Fiat 131 Abarth"}, "test")

    def test_penalty_on_save_runs_joined_runs_and_runs_logged_before(self):
        when = 1797400000.0
        stage = self.importer.named("stages", "acr", "AlsaceS4SaverneFullForward", "Saverne (full, forward)", {})
        car = self.importer.named("cars", "acr", "Peugeot208Rally4", "Peugeot 208 Rally4", {})
        joined = self.panel.store.insert("runs", {"at": when + 3001, "game": "acr", "car": car, "stage": stage, "time_ms": 329588,
                                                  "finished": 1, "source": "telemetry", "who": "telemetry", "created": 1.0})
        with open(self.save, "wb") as fh:
            fh.write(record("AlsaceS4SaverneFullForward", "Peugeot208Rally4", [120.0, 339.82], when, penalty=43.0)
                     + record("AlsaceS4SaverneFullForward", "Peugeot208Rally4", [120.0, 329.588], when + 3000, penalty=4.0))
        self.importer.tick(time.time())
        runs = {run["time_ms"]: run for run in self.panel.listing("runs", {})}
        self.assertEqual((runs[339820]["source"], runs[339820]["penalty_ms"]), ("save", 43000))
        self.assertEqual((runs[329588]["id"], runs[329588]["penalty_ms"]), (joined, 4000), "a telemetry run joined by its record")
        self.panel.store.write("UPDATE runs SET penalty_ms = NULL")
        self.importer.save_stamp.clear()
        self.importer.tick(time.time())
        self.assertEqual(sorted(run["penalty_ms"] for run in self.panel.listing("runs", {}) if run["time_ms"] in runs),
                         [4000, 43000], "runs logged before the panel read penalties get them")

    def read(self, written, *parts):
        """Has the importer read a save of these parts that the game wrote at a time."""
        with open(self.save, "wb") as fh:
            fh.write(b"head" + b"".join(parts))
        os.utime(self.save, (written, written))
        self.importer.saves(time.time())
        return {run["time_ms"]: pace_notes.weather_text(run["weather"]) for run in self.panel.listing("runs", {})}

    def test_result_gets_weather_and_start_time_of_its_mode(self):
        when, stage, car = 1797400000.0, "WelesS3HafrenNorthCut2Forward", "MiniCooperS1275"
        first, second, third, fourth = (record(stage, car, [100.0, total], when + 1000 * k)
                                        for k, total in enumerate((251.257, 250.0, 249.0, 247.0)))
        fog, rain = settings(PRACTICE, block(kind=4, hour=9.0, seed=2)), settings(PRACTICE, block(kind=6, hour=18.0, seed=3))
        clear = settings(ATTACK, block(hour=15.0, seed=7, speed=0))
        self.assertEqual(self.read(when + 300, fog, clear, results("DefaultFreePractice", first)), {251257: ""},
                         "a result already there at the first read has no block known to be its own")
        self.assertEqual(self.read(when + 980, fog, clear, results("DefaultFreePractice", first)), {251257: ""})
        seen = self.read(when + 1300, fog, clear, results("DefaultFreePractice", first, second))
        self.assertEqual(seen[250000], "heavy fog 09:00", "started after the save read before, whose block was equal")
        attack = record(stage, car, [100.0, 248.0], when + 2500)
        seen = self.read(when + 2800, rain, clear, results("DefaultFreePractice", first, second, third),
                         results("DefaultTimeAttack", attack))
        self.assertEqual((seen[249000], seen[250000], seen[248000]), ("", "heavy fog 09:00", "clear 15:00"),
                         "a block drawn again since the read before is not that result's")
        event = record(stage, car, [100.0, 246.0], when + 3100)
        seen = self.read(when + 3400, rain, clear, results("DefaultFreePractice", first, second, third, fourth),
                         results("DefaultTimeAttack", attack), results("FWD_Event_1", event))
        self.assertEqual((seen[247000], seen[249000], seen[246000]), ("heavy rain 18:00", "", ""),
                         "an event's result has no block")
        stored = json.loads(self.panel.store.one("SELECT weather FROM runs WHERE time_ms = 247000")["weather"])
        self.assertEqual(stored, {"type": "heavy rain", "random": False, "time_s": 64800, "wet": 0.0, "snow": 0.0, "grip": 4,
                                  "time_speed": 1})

    def test_result_from_before_the_read_before_gets_no_weather(self):
        when, stage, car = 1797400000.0, "WelesS3HafrenNorthCut2Forward", "MiniCooperS1275"
        fog = settings(PRACTICE, block(kind=4, hour=9.0, seed=2))
        old, new = record(stage, car, [100.0, 251.257], when), record(stage, car, [100.0, 250.0], when + 1000)
        self.read(when + 980, fog)
        seen = self.read(when + 1300, fog, results("DefaultFreePractice", old, new))
        self.assertEqual((seen[251257], seen[250000]), ("", "heavy fog 09:00"),
                         "a result that the panel lacked, driven before the save read before, is not of this block")

    def test_weekend_result_gets_its_stage_s_block_of_the_calendar(self):
        when, car = 1797400000.0, "MiniCooperS1275"
        north, south = "WelesS3HafrenNorthFullForward", "WelesS4HafrenSouthFullForward"
        old = record(north, car, [100.0, 530.0], when - 86400)
        legs = [record(north, car, [100.0, 522.566], when + 60), record(south, car, [100.0, 229.184], when + 760),
                record(north, car, [100.0, 520.0], when + 4060)]
        stages = [(north, block(hour=8.0, seed=5)), (south, block(kind=5, hour=15.0, seed=6)), (north, block(kind=1, hour=18.0, seed=7))]
        start = [settings(WEEKEND, one, stages) for _, one in stages]
        self.read(when, start[0], results("DefaultRally", old))
        self.assertEqual(self.read(when + 600, start[0], results("DefaultRally", old, legs[0]))[522566], "clear 08:00")
        self.read(when + 700, start[1], results("DefaultRally", old, legs[0]))
        self.assertEqual(self.read(when + 1000, start[1], results("DefaultRally", old, *legs[:2]))[229184], "light rain 15:00")
        self.read(when + 4000, start[2], results("DefaultRally", old, *legs[:2]))
        seen = self.read(when + 4600, start[2], results("DefaultRally", old, *legs))
        self.assertEqual((seen[520000], seen[522566], seen[530000]), ("light clouds 18:00", "clear 08:00", ""),
                         "a stage driven twice in one weekend takes the block of its own leg")
        again = [(stage, block(hour=10.0, seed=20 + k)) for k, (stage, _) in enumerate(stages)]
        late = record(north, car, [100.0, 519.0], when + 9000)
        self.assertEqual(self.read(when + 9600, settings(WEEKEND, again[0][1], again), results("DefaultRally", old, *legs, late))[519000],
                         "", "a calendar drawn again since the read before gives none")

    def test_weekend_block_that_its_calendar_has_for_another_stage_gives_none(self):
        when, car = 1797400000.0, "MiniCooperS1275"
        north, south = "WelesS3HafrenNorthFullForward", "WelesS4HafrenSouthFullForward"
        stages = [(north, block(hour=8.0, seed=5)), (south, block(kind=5, hour=15.0, seed=6))]
        part = settings(WEEKEND, stages[1][1], stages)
        self.read(when, part)
        seen = self.read(when + 600, part, results("DefaultRally", record(north, car, [100.0, 522.566], when + 60)))
        self.assertEqual(seen[522566], "", "the weekend's block is the calendar's for another stage than the result's")
        bare = settings(WEEKEND, block(hour=8.0, seed=5))
        self.read(when + 700, bare, results("DefaultRally", record(north, car, [100.0, 522.566], when + 60)))
        seen = self.read(when + 1300, bare, results("DefaultRally", record(north, car, [100.0, 522.566], when + 60),
                                                    record(south, car, [100.0, 229.184], when + 760)))
        self.assertEqual(seen[229184], "", "a weekend with no calendar gives none")

    def test_telemetry_run_takes_weather_when_its_result_joins_it(self):
        when, stage, car = 1797400000.0, "WelesS3HafrenNorthCut2Forward", "MiniCooperS1275"
        fog = settings(PRACTICE, block(kind=3, hour=9.0, seed=2))
        self.read(when - 30, fog)
        run = self.panel.store.insert("runs", {
            "at": when + 2.0, "game": "acr", "car": self.importer.named("cars", "acr", car, "Mini Cooper S 1275", {}),
            "stage": self.importer.named("stages", "acr", stage, "Hafren North (cut 2, forward)", {}), "time_ms": 251257,
            "finished": 1, "source": "telemetry", "who": "telemetry", "created": 1.0})
        self.read(when + 300, fog, results("DefaultFreePractice", record(stage, car, [100.0, 251.257], when)))
        row = self.panel.row("runs", run)
        self.assertEqual((pace_notes.weather_text(row["weather"]), row["ext"][:5]), ("light fog 09:00", "save:"))

    def laps_driven(self, stage, times, when):
        car = self.importer.named("cars", "acr", "MiniCooperS1275", "Mini Cooper S 1275", {})
        runs, at = [], when + 85.0
        for time_ms in times:
            runs.append(self.panel.store.insert("runs", {"at": at, "game": "acr", "car": car, "stage": stage, "time_ms": time_ms,
                                                         "finished": 1, "source": "telemetry", "who": "telemetry", "created": 1.0,
                                                         "place": "Livigno Circuit Main Reverse"}))
            at += time_ms / 1000
        return runs

    def test_laps_of_a_circuit_join_their_telemetry_runs(self):
        when = 1797400000.0
        stage = self.importer.named("stages", "acr", "place-Livigno Circuit Main Reverse", "Livigno Circuit Main Reverse", {})
        runs = self.laps_driven(stage, [60899, 64712, 58718], when)
        with open(self.save, "wb") as fh:
            fh.write(circuit("LivignoTestTrack01FullReverse", "MiniCooperS1275", LAPS, when, "FWD_Event_5"))
        self.importer.tick(time.time())
        rows = [self.panel.row("runs", run) for run in runs]
        self.assertEqual([(row["time_ms"], json.loads(row["splits"]), row["penalty_ms"], row["ext"][-2:]) for row in rows],
                         [(60899, [23283, 44251], None, ":1"), (64712, [27893, 48085], 12932, ":2"), (58718, [22464, 42085], None, ":3")],
                         "a lap keeps the time telemetry gave and takes the save's splits, penalty and key")
        row = self.panel.row("stages", stage)
        self.assertEqual((row["name"], row["code"]), ("Livigno Circuit Main Reverse", "LivignoTestTrack01FullReverse"),
                         "a placeholder a person renamed takes the code and keeps its name")
        self.assertEqual({one["stage"] for one in rows}, {stage})
        count = len(self.panel.listing("runs", {}))
        self.importer.save_stamp.clear()
        self.importer.tick(time.time())
        self.assertEqual(len(self.panel.listing("runs", {})), count, "a second read adds nothing")

    def test_placeholder_under_its_own_name_takes_no_code(self):
        when = 1797400000.0
        place = self.importer.named("stages", "acr", "place-Livigno Circuit Main Reverse",
                                    "Unknown stage at Livigno Circuit Main Reverse", {})
        runs = self.laps_driven(place, [60899], when)
        with open(self.save, "wb") as fh:
            fh.write(circuit("LivignoTestTrack01FullReverse", "MiniCooperS1275", LAPS[:1] + [([30.0, 70.0], 0.0)], when))
        self.importer.tick(time.time())
        stage = self.panel.row("stages", self.panel.row("runs", runs[0])["stage"])
        self.assertEqual((stage["name"], stage["code"]), ("Test Track 01 (full, reverse)", "LivignoTestTrack01FullReverse"))
        self.assertNotEqual(stage["id"], place)

    def test_laps_of_almost_one_time_join_in_order(self):
        when = 1797400000.0
        stage = self.importer.named("stages", "acr", "LivignoTestTrack01FullReverse", "Test Track 01 (full, reverse)", {})
        runs = self.laps_driven(stage, [58718, 58712, 58721], when)
        with open(self.save, "wb") as fh:
            fh.write(circuit("LivignoTestTrack01FullReverse", "MiniCooperS1275",
                             [([22.4, 58.715], 0.0), ([22.5, 58.71], 4.0), ([22.6, 58.72], 0.0)], when))
        self.importer.tick(time.time())
        self.assertEqual([(self.panel.row("runs", run)["ext"][-2:], self.panel.row("runs", run)["penalty_ms"]) for run in runs],
                         [(":1", None), (":2", 4000), (":3", None)])

    def test_laps_only_the_save_has(self):
        when = 1797400000.0
        with open(self.save, "wb") as fh:
            fh.write(circuit("LivignoTestTrack01FullReverse", "MiniCooperS1275", LAPS, when, "FWD_Event_5"))
        self.importer.tick(time.time())
        rows = sorted((run for run in self.panel.listing("runs", {}) if run["source"] == "save"), key=lambda run: run["at"])
        self.assertEqual([(run["time_ms"], run["note"]) for run in rows],
                         [(60898, "From the save, event FWD_Event_5. Lap 1."), (64711, "From the save, event FWD_Event_5. Lap 2."),
                          (58715, "From the save, event FWD_Event_5. Lap 3.")])
        self.assertAlmostEqual(rows[2]["at"] - rows[0]["at"], 125.609, places=2)
        stage = self.panel.row("stages", rows[0]["stage"])
        self.assertEqual((stage["name"], stage["location"]), ("Test Track 01 (full, reverse)", "Livigno"))

    def test_imports_once_and_keeps_deletes(self):
        day2 = time.mktime(time.strptime("2026-01-02 10:00:00", "%Y-%m-%d %H:%M:%S"))
        self.panel.add_seat({"game": "acr", "minutes": 5, "at": day2 + 300}, "test")
        now = time.time()
        self.importer.tick(now)
        seat = self.panel.listing("seat", {})
        logged = [row for row in seat if row["source"] == "steam-log"]
        self.assertEqual(len(logged), 1, "a session that a row already covers is not imported")
        rest = [row for row in seat if row["source"] == "steam-rest"]
        self.assertEqual(round(rest[0]["seconds"]), 100 * 60 - 30 * 60 - 5 * 60)
        self.panel.add_seat({"game": "acr", "minutes": 20, "undated": True}, "test")
        self.importer.remainders(now)
        rest = [row for row in self.panel.listing("seat", {}) if row["source"] == "steam-rest"]
        self.assertEqual(round(rest[0]["seconds"]), 100 * 60 - 30 * 60 - 5 * 60 - 20 * 60, "an undated total entered by hand counts too")
        runs = self.panel.listing("runs", {})
        self.assertEqual((len(runs), runs[0]["time_ms"], runs[0]["source"]), (1, 786646, "save"))
        cars = self.panel.listing("cars", {})
        self.assertEqual([(c["name"], c["code"]) for c in cars], [("Fiat 131 Abarth", "Fiat131Abarth")])
        stage = self.panel.listing("stages", {})[0]
        self.assertEqual((stage["name"], stage["location"], stage["who"]), ("Hafren North (full, forward)", "Wales", "import"))
        self.importer.save_stamp.clear()
        self.importer.tick(now + 1)
        self.assertEqual(len(self.panel.listing("runs", {})), 1)
        self.assertEqual(len([r for r in self.panel.listing("seat", {}) if r["source"] == "steam-log"]), 1)
        self.panel.delete({"table": "runs", "id": runs[0]["id"]})
        self.panel.delete({"table": "seat", "id": logged[0]["id"]})
        self.importer.save_stamp.clear()
        self.importer.tick(now + 2)
        self.assertEqual(self.panel.listing("runs", {}), [], "a deleted import stays deleted")
        self.assertEqual([r for r in self.panel.listing("seat", {}) if r["source"] == "steam-log"], [])

    def test_fault_in_one_pass_is_tried_again(self):
        named, calls = self.importer.named, []

        def once(*args):
            calls.append(args)
            if len(calls) == 1:
                raise RuntimeError("store busy")
            return named(*args)

        self.importer.named = once
        with self.assertRaises(RuntimeError):
            self.importer.saves(time.time())
        self.assertEqual(self.importer.saves(time.time()), 1, "a save that was not stored is read again")

    def test_steam_remainder_deleted_by_hand_stays_out(self):
        self.importer.tick(time.time())
        rest = [row for row in self.panel.listing("seat", {}) if row["source"] == "steam-rest"]
        self.panel.delete({"table": "seat", "id": rest[0]["id"]})
        self.importer.tick(time.time())
        self.assertEqual([row for row in self.panel.listing("seat", {}) if row["source"] == "steam-rest"], [])

    def test_row_named_by_hand_takes_its_code(self):
        typed = self.panel.add_stage({"game": "acr", "name": "Hafren North (cut 1, forward)"}, "test")["id"]
        found = self.importer.named("stages", "acr", "WelesS3HafrenNorthCut1Forward", "Hafren North (cut 1, forward)", {})
        self.assertEqual(found, typed, "a stage a person entered under the save's name is that stage")
        self.assertEqual(self.panel.row("stages", typed)["code"], "WelesS3HafrenNorthCut1Forward")
        other = self.importer.named("stages", "acr", "WelesS3HafrenNorthCut1Other", "Hafren North (cut 1, forward)", {})
        self.assertEqual(self.panel.row("stages", other)["name"], "Hafren North (cut 1, forward) [WelesS3HafrenNorthCut1Other]",
                         "a row that has another code keeps its own")

    def test_rows_deleted_by_hand_stay_deleted(self):
        day2 = time.mktime(time.strptime("2026-01-02 10:00:00", "%Y-%m-%d %H:%M:%S"))
        mine = self.panel.add_seat({"game": "acr", "minutes": 5, "at": day2 + 300}, "test")
        stage = self.importer.named("stages", "acr", "WelesS3HafrenNorthFullForward", "Hafren North (full, forward)", {})
        typed = self.panel.add_run({"game": "acr", "car": "fiat", "stage": stage, "time": "13:06.646",
                                    "at": 1797400000.0 + 600}, "test")
        self.importer.tick(time.time())
        self.assertEqual([run["id"] for run in self.panel.listing("runs", {})], [typed["id"]], "a typed run stands for its save record")
        self.panel.delete({"table": "seat", "id": mine["id"]})
        self.panel.delete({"table": "runs", "id": typed["id"]})
        self.importer.save_stamp.clear()
        self.importer.tick(time.time())
        starts = [row["start"] for row in self.panel.listing("seat", {}) if row["source"] == "steam-log"]
        self.assertEqual(starts, [day2 - 86400], "the logged session under a deleted sitting is not brought in")
        self.assertEqual(self.panel.listing("runs", {}), [], "the save record of a deleted run is not brought in")
        for car in self.panel.listing("cars", {}):
            self.panel.delete({"table": "cars", "id": car["id"]})
        self.importer.save_stamp.clear()
        self.importer.tick(time.time())
        self.assertEqual(self.panel.listing("runs", {}), [], "nor after its car row is deleted too")

    def test_stage_named_by_hand_stays_separate(self):
        self.panel.add_stage({"game": "acr", "name": "Hafren North"}, "test")
        self.panel.add_run({"game": "acr", "car": "fiat", "stage": "hafren", "time": "13:06.646",
                            "at": 1797400100}, "test")
        self.importer.tick(time.time())
        runs = self.panel.listing("runs", {})
        self.assertEqual(len(runs), 2, "an imported stage code is its own stage, so no twin is found")
        self.assertEqual(sorted(r["source"] or "" for r in runs), ["", "save"])

    def test_config_refuses_bad_save(self):
        import json
        path = os.path.join(self.folder.name, "config.json")
        with open(path, "w") as fh:
            json.dump({"games": [{"id": "a", "name": "A", "save": {"kind": "other", "path": "x"}}]}, fh)
        with self.assertRaises(ValueError):
            pace_notes.load_config(path)


if __name__ == "__main__":
    unittest.main()
