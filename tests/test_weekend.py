import os
import struct
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import imports  # noqa: E402
import pace_notes  # noqa: E402
from test_imports import fstring  # noqa: E402


def stage(name, car, clock, penalty=0.0):
    """One driver's stage as a weekend keeps it: name, car, a mark for the start and each split, then a penalty."""
    marks = [0.0] + clock
    body = b"".join(struct.pack("<iff", i, mark, mark - (marks[i - 1] if i else 0.0)) for i, mark in enumerate(marks))
    return (fstring(name) + b"\0" * 12 + fstring(car) + struct.pack("<i", len(marks)) + body
            + struct.pack("<fii", penalty, 0, 0))


ORDER = ("WelesS3HafrenNorthFullForward", "WelesS4HafrenSouthFullForward")


def weekend(drivers, name="WalesWeekendShort", order=ORDER):
    """A save with a weekend's settings and, when drivers are given, its standings."""
    settings = (b"junk" + fstring("RaceEventRaceSettingsRallyWeekendComponent") + b"\x07\0\0\0" + fstring(name)
                + b"".join(fstring(code) + b"\x01" + b"\0" * 7 + fstring("ServiceParkDefault") + b"\0" * 4 for code in order))
    if not drivers:
        return settings + fstring("DefaultTimeAttack") + fstring(order[0]) + fstring("MiniCooperS1275")
    people = b"".join(fstring(who) + struct.pack("<i", len(stages)) + b"".join(stage(who, *given)
                      for given in stages) for who, stages in drivers)
    return (settings + fstring("ERaceEventSerializableContext::RaceEventState")
            + fstring("RaceEventRallyWeekendDataComponent") + struct.pack("<ii", 4, 1)
            + fstring("RaceEventRallyWeekendResultsComponent") + struct.pack("<ii", len(people) + 4, len(drivers)) + people)


FIELD = [("LOCAL_PLAYER", [("MiniCooperS1275", [126.824, 281.913, 522.566], 34.0), ("MiniCooperS1275", [90.0, 270.25])]),
         ("Ada(Bo)", [("LanciaFulviaHF", [120.0, 280.0, 535.635]), ("LanciaFulviaHF", [80.0, 280.0])]),
         ("Cy(Di)", [("AlfaRomeoGTA1300", [130.0, 290.0, 510.0]), ("AlfaRomeoGTA1300", [95.0, 330.0])])]


class Parsing(unittest.TestCase):
    def test_drivers_and_stages(self):
        got = imports.acr_weekend(weekend(FIELD))
        self.assertEqual((got["name"], [driver["name"] for driver in got["drivers"]]),
                         ("WalesWeekendShort", ["LOCAL_PLAYER", "Ada(Bo)", "Cy(Di)"]))
        self.assertEqual(got["stages"], list(ORDER), "the weekend's stages in order, without its service parks")
        self.assertEqual(got["drivers"][0]["stages"], [
            {"car": "MiniCooperS1275", "time_ms": 522566, "splits_ms": [126824, 281913], "penalty_ms": 34000},
            {"car": "MiniCooperS1275", "time_ms": 270250, "splits_ms": [90000], "penalty_ms": 0}])

    def test_driver_name_in_two_byte_text(self):
        name = "Sj\u00f6holm(Li)"
        wide = struct.pack("<i", -(len(name) + 1)) + (name + "\0").encode("utf-16-le")
        sound = weekend(FIELD)
        blob = sound.replace(fstring("Ada(Bo)"), wide)
        length = blob.index(b"RaceEventRallyWeekendResultsComponent\0") + 38
        grown = len(blob) - len(sound)
        blob = blob[:length] + struct.pack("<i", struct.unpack_from("<i", blob, length)[0] + grown) + blob[length + 4:]
        got = imports.acr_weekend(blob)
        self.assertEqual([driver["name"] for driver in got["drivers"]], ["LOCAL_PLAYER", name, "Cy(Di)"])

    def test_absent_or_cut_short(self):
        blob = weekend(FIELD)
        self.assertIsNone(imports.acr_weekend(b"no weekend here"))
        self.assertIsNone(imports.acr_weekend(blob[:-40]))
        self.assertIsNone(imports.acr_weekend(weekend(FIELD, name="Other"))["name"])


class Grouping(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.save = os.path.join(self.folder.name, "save.sav")
        config = pace_notes.load_config(os.devnull + ".none")
        config["steam_logs"] = ""
        config["games"][0]["save"] = {"kind": "acr-gvas", "path": self.save}
        self.panel = pace_notes.Panel(config, pace_notes.Store(":memory:"))
        self.addCleanup(self.panel.store.db.close)
        self.panel.steam_cache = (time.time() + 1e9, {})
        self.panel.importer = imports.Importer(self.panel, config)
        self.panel.add_car({"game": "acr", "name": "Mini Cooper S 1275"}, "test")
        for name in ("Hafren North", "Hafren South"):
            self.panel.add_stage({"game": "acr", "name": name}, "test")

    def write(self, drivers, **options):
        with open(self.save, "wb") as fh:
            fh.write(weekend(drivers, **options))
        self.stamp = getattr(self, "stamp", time.time()) + 5
        os.utime(self.save, (self.stamp, self.stamp))
        self.panel.importer.tick(time.time())

    def run_of(self, stage_name, text):
        return self.panel.add_run({"game": "acr", "car": "mini", "stage": stage_name, "time": text}, "test")["id"]

    def test_stages_become_legs_with_places(self):
        first = self.run_of("north", "8:42.566")
        self.write([(who, stages[:1]) for who, stages in FIELD])
        rallies = self.panel.listing("rallies", {})
        self.assertEqual([(r["name"], r["position"], r["field"], r["legs"]) for r in rallies], [("Wales Weekend Short", 3, 3, 1)])
        run = self.panel.row("runs", first)
        self.assertEqual((run["rally"], run["leg"], run["position"], run["field"], run["penalty_ms"]),
                         (rallies[0]["id"], 1, 3, 3, 34000), "the fastest stage time is last once its penalty counts")
        second = self.run_of("south", "4:30.250")
        self.write(FIELD)
        run = self.panel.row("runs", second)
        self.assertEqual((run["rally"], run["leg"], run["position"], run["field"], run["penalty_ms"]),
                         (rallies[0]["id"], 2, 1, 3, None))
        rally = self.panel.row("rallies", rallies[0]["id"])
        self.assertEqual((rally["position"], rally["field"], rally["legs"]), (2, 3, 2))
        self.assertEqual(len(self.panel.listing("rallies", {})), 1, "a later stage joins the same rally")
        self.assertEqual(self.panel.rally(rally["id"])["total_ms"], 826816)

    def test_weekend_over_several_days(self):
        early = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 3 * 86400))
        first = self.panel.add_run({"game": "acr", "car": "mini", "stage": "north", "time": "8:42.566", "at": early}, "test")["id"]
        self.write([(who, stages[:1]) for who, stages in FIELD])
        rally = self.panel.row("runs", first)["rally"]
        self.assertIsNotNone(rally, "a first leg driven days ago still starts its rally")
        second = self.run_of("south", "4:30.250")
        self.write(FIELD)
        run = self.panel.row("runs", second)
        self.assertEqual((run["rally"], run["leg"]), (rally, 2))
        self.assertEqual(self.panel.row("rallies", rally)["legs"], 2)

    def test_entries_by_hand_stay(self):
        first = self.run_of("north", "8:42.566")
        self.write([(who, stages[:1]) for who, stages in FIELD])
        rally = self.panel.row("runs", first)["rally"]
        self.panel.set_rally_place(rally, {"position": 1, "field": 9})
        second = self.run_of("south", "4:30.250")
        self.panel.set_run_rally(second, {"rally": "none"})
        self.write(FIELD)
        row = self.panel.row("rallies", rally)
        self.assertEqual((row["position"], row["field"]), (1, 9), "a place entered by hand is not replaced")
        self.assertIsNone(self.panel.row("runs", second)["rally"], "a leg taken out by hand is not put back")
        self.panel.set_run_rally(first, {"rally": "none"})
        self.write([(who, stages[:1]) for who, stages in FIELD])
        self.assertEqual(len(self.panel.listing("rallies", {})), 1, "taking out the first leg starts no second rally")
        self.panel.set_run_rally(second, {"rally": rally})
        self.write(FIELD)
        self.assertEqual(self.panel.row("runs", second)["leg"], 1, "a leg put back by hand is a leg again")

    def test_leaves_other_choices_alone(self):
        mine = self.panel.add_rally({"game": "acr", "name": "My own"}, "test")["id"]
        first = self.run_of("north", "8:42.566")
        self.panel.set_run_rally(first, {"rally": mine, "leg": 4})
        self.write([(who, stages[:1]) for who, stages in FIELD])
        run = self.panel.row("runs", first)
        self.assertEqual((run["rally"], run["leg"], run["position"]), (mine, 4, 3), "a leg set by hand stays")
        self.assertEqual(len(self.panel.listing("rallies", {})), 1)

    def test_last_stage_joins_when_the_weekend_ends(self):
        south = self.panel.importer.named("stages", "acr", ORDER[1], "Hafren South (full, forward)", {})
        first = self.run_of("north", "8:42.566")
        self.write([(who, stages[:1]) for who, stages in FIELD])
        rally = self.panel.row("runs", first)["rally"]
        last = self.panel.add_run({"game": "acr", "car": "mini", "stage": south, "time": "4:15.089"}, "test")["id"]
        self.write([])
        run = self.panel.row("runs", last)
        self.assertEqual((run["rally"], run["leg"], run["position"]), (rally, 2, None), "no standings, so no place")
        self.assertEqual(self.panel.rally(rally)["total_ms"], 522566 + 34000 + 255089)
        self.assertEqual(self.panel.importer.weekends, {})

    def test_weekend_left_early_adds_no_leg(self):
        south = self.panel.importer.named("stages", "acr", ORDER[1], "Hafren South (full, forward)", {})
        self.run_of("north", "8:42.566")
        three = ORDER + ("WelesS3HafrenNorthCut2Reverse",)
        self.write([(who, stages[:1]) for who, stages in FIELD], order=three)
        later = self.panel.add_run({"game": "acr", "car": "mini", "stage": south, "time": "4:15.089"}, "test")["id"]
        self.write([], order=three)
        self.assertIsNone(self.panel.row("runs", later)["rally"])

    def test_waits_for_its_run(self):
        self.write([(who, stages[:1]) for who, stages in FIELD])
        self.assertEqual(self.panel.listing("rallies", {}), [])


if __name__ == "__main__":
    unittest.main()
