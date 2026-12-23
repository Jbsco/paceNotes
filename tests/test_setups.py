import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pace_notes  # noqa: E402

DAY = 86400
START = 1797400000.0


class Setups(unittest.TestCase):
    def setUp(self):
        self.panel = pace_notes.Panel(pace_notes.load_config(os.devnull + ".none"), pace_notes.Store(":memory:"))
        self.addCleanup(self.panel.store.db.close)
        self.car = self.panel.add_car({"game": "acr", "name": "Peugeot 208"}, "t")["id"]
        self.panel.add_car({"game": "acr", "name": "Mini"}, "t")
        self.panel.add_stage({"game": "acr", "name": "Saverne"}, "t")

    def run_at(self, day, time="5:30.000", car="Peugeot 208", **more):
        return self.panel.add_run(dict({"game": "acr", "car": car, "stage": "Saverne", "time": time, "at": START + day * DAY}, **more), "t")["id"]

    def setup(self, name, day=0, **more):
        return self.panel.add_setup(dict({"game": "acr", "car": "Peugeot 208", "name": name, "at": START + day * DAY}, **more), "t")

    def change(self, day, area, now, **more):
        return self.panel.add_change(dict({"kind": "setup", "game": "acr", "car": "Peugeot 208", "area": area, "now": now,
                                           "at": START + day * DAY}, **more), "t")

    def used(self):
        return {row["id"]: row["setup"] for row in self.panel.listing("runs", {})}

    def one(self, ident):
        return next(row for row in self.panel.listing("setups", {}) if row["id"] == ident)

    def test_runs_have_the_setup_in_use_at_their_time(self):
        before, first, second = self.run_at(0), self.run_at(2), self.run_at(4)
        other = self.run_at(4, car="Mini")
        soft, hard = self.setup("Soft", 1)["id"], self.setup("Hard", 3)["id"]
        self.assertEqual(self.used(), {before: None, first: soft, second: hard, other: None})
        self.panel.use_setup({"game": "acr", "car": self.car, "setup": "none", "at": START + 3.5 * DAY}, "t")
        self.assertIsNone(self.used()[second])
        self.assertEqual([(row["name"], row["in_use"], row["runs"]) for row in self.panel.listing("setups", {})],
                         [("Hard", False, 0), ("Soft", False, 1)])

    def test_a_run_may_name_its_own_setup(self):
        soft = self.setup("Soft", 1)["id"]
        hard = self.setup("Hard", 1, use=False)["id"]
        run = self.run_at(2)
        self.assertEqual(self.used()[run], soft)
        self.assertEqual(self.panel.set_run_setup(run, {"setup": "hard"})["setup"], hard)
        self.assertIsNone(self.panel.set_run_setup(run, {"setup": "none"})["setup"])
        self.assertEqual(self.panel.set_run_setup(run, {"setup": "auto"})["setup"], soft)
        own = self.run_at(3, "5:31.000", setup=hard)
        self.assertEqual(self.used()[own], hard)
        for given in ("", "Wet", None):
            with self.assertRaises(pace_notes.Problem):
                self.panel.set_run_setup(run, {"setup": given})

    def test_values_follow_setup_changes(self):
        soft = self.setup("Soft", 1)["id"]
        self.change(0, "Rear anti-roll bar", "15200 N/m")
        self.change(2, "Rear anti-roll bar", "12050 N/m")
        self.change(2.5, "Brake bias", "62 %")
        self.panel.add_change({"kind": "rig", "game": "acr", "car": "Peugeot 208", "area": "Seat position", "now": "low", "at": START + 2 * DAY}, "t")
        self.assertEqual(self.one(soft)["values"], [["Rear anti-roll bar", "12050 N/m"], ["Brake bias", "62 %"]])
        self.panel.set_setup(soft, {"values": "Brake bias: 60 %\n\nCamber: -2.5 deg"})
        self.assertEqual(self.one(soft)["values"], [["Brake bias", "60 %"], ["Camber", "-2.5 deg"]])
        later = (pace_notes.time.time() - START) / DAY + 0.01
        self.change(later, "brake bias", "58 %")
        self.assertEqual(self.one(soft)["values"], [["Brake bias", "58 %"], ["Camber", "-2.5 deg"]])
        self.panel.set_setup(soft, {"values": ""})
        self.assertEqual(self.one(soft)["values"], [["brake bias", "58 %"]])

    def test_a_change_makes_a_new_setup_of_the_one_in_use(self):
        base = self.setup("Base", 0, surface="tarmac", values={"Rear anti-roll bar": "15200 N/m", "Brake bias": "62 %"})["id"]
        change = self.change(1, "Rear anti-roll bar", "12050 N/m", was="15200 N/m", new_setup="Soft rear")
        self.assertEqual(change["now"], "12050 N/m")
        base, soft = self.one(base), next(row for row in self.panel.listing("setups", {}) if row["name"] == "Soft rear")
        self.assertEqual(base["values"], [["Rear anti-roll bar", "15200 N/m"], ["Brake bias", "62 %"]])
        self.assertEqual((soft["values"], soft["surface"], soft["in_use"], soft["since"]),
                         ([["Rear anti-roll bar", "12050 N/m"], ["Brake bias", "62 %"]], "tarmac", True, START + DAY))
        self.assertFalse(base["in_use"])
        for body in ({"new_setup": "soft REAR"}, {"new_setup": "X", "kind": "rig"}, {"new_setup": "X", "car": None}):
            count = len(self.panel.listing("changes", {}))
            with self.assertRaises(pace_notes.Problem):
                self.change(2, "Camber", "-2", **body)
            self.assertEqual(len(self.panel.listing("changes", {})), count)

    def test_a_copy_keeps_the_values_of_its_time(self):
        self.setup("Base", 0)
        self.change(1, "Camber", "-2 deg")
        self.change(3, "Camber", "-3 deg")
        copy = self.setup("Copy", 2, **{"from": "Base", "use": False})
        self.assertEqual((copy["values"], copy["in_use"]), ([["Camber", "-2 deg"]], False))

    def test_refused(self):
        self.setup("Base")
        for body in ({"name": "base"}, {"name": ""}, {"name": "None"}, {"name": "auto"}, {"name": "A", "values": "no value here"}, {"name": "A", "values": ": 3"}, {"name": "A", "values": 3},
                     {"name": "A", "from": "nothing"}, {"name": "A", "car": "Mini", "from": "Base"}):
            with self.assertRaises(pace_notes.Problem, msg=body):
                self.setup(body.pop("name"), **body)
        self.assertEqual(len(self.panel.listing("setups", {})), 1)
        with self.assertRaises(pace_notes.Problem):
            self.panel.set_setup(1, {})
        with self.assertRaises(pace_notes.Problem):
            self.panel.use_setup({"game": "acr", "car": self.car}, "t")

    def test_deleting_a_setup_leaves_its_runs_without_one(self):
        self.setup("Soft", 1)
        hard = self.setup("Hard", 2)["id"]
        by_time, own = self.run_at(3), self.run_at(4, "5:31.000", setup="Hard")
        with self.assertRaises(pace_notes.Problem):
            self.panel.delete({"table": "cars", "id": self.car})
        self.panel.delete({"table": "setups", "id": hard})
        self.assertEqual(self.used(), {by_time: None, own: None})
        self.assertEqual([row["name"] for row in self.panel.listing("setups", {})], ["Soft"])

    def test_same_setup_twice_is_one_row(self):
        soft = self.setup("Soft", 1)["id"]
        self.panel.use_setup({"game": "acr", "car": self.car, "setup": soft, "at": START + 2 * DAY}, "t")
        self.assertEqual(len(self.panel.listing("fitted", {})), 1)

    def test_runs_by_setup(self):
        self.run_at(0, "5:40.000", offs=0)
        self.setup("Soft", 1)
        for day, time, more in ((1.5, "5:30.000", {"offs": 1}), (2, "5:36.000", {"offs": 0}), (2.5, "dnf", {}), (2.7, "5:33.000", {})):
            self.run_at(day, time, **more)
        self.panel.add_stage({"game": "acr", "name": "Other"}, "t")
        self.panel.add_run({"game": "acr", "car": "Peugeot 208", "stage": "Other", "time": "3:00.000", "at": START + 2 * DAY}, "t")
        self.run_at(3, car="Mini")
        found = self.panel.by_setup()
        self.assertEqual(len(found), 1)
        bare, soft = found[0]["setups"]
        self.assertEqual((bare["name"], bare["runs"], bare["clean"], bare["counted"], bare["median_ms"]), (None, 1, 1, 1, 340000))
        self.assertEqual((soft["name"], soft["runs"], soft["finished"], soft["clean"], soft["counted"]), ("Soft", 4, 3, 1, 2))
        self.assertEqual((soft["best_ms"], soft["median_ms"], soft["sliding"], soft["top_kmh"]), (330000, 333000, None, None))
        self.assertEqual((soft["start"], soft["last"]), (START + 1.5 * DAY, START + 2.7 * DAY))
        self.assertEqual(self.panel.by_setup({"game": "acr", "car": "208", "stage": "saverne"}), found)
        self.assertEqual(self.panel.by_setup({"game": "acr", "car": "Mini"}), [])
        with self.assertRaises(pace_notes.Problem):
            self.panel.by_setup({"car": "208"})

    def test_sliding_of_a_trace_is_read_once(self):
        trace = [[5.0 * i, 0.3 * i, 60.0, 1.0, 0.0, 0.0, 2, 4000, 5.0 * i, 0.0, 20.0 if i < 30 else 0.0] for i in range(100)]
        self.run_at(0)
        self.setup("Soft", 1)
        run = self.run_at(2)
        self.panel.store.insert("traces", {"run": run, "data": pace_notes.recorder.pack(trace), "metres": 495.0, "pauses": 0, "stops": 0, "top_kmh": 60.0})
        soft = self.panel.by_setup()[0]["setups"][1]
        self.assertEqual((soft["sliding"], soft["top_kmh"]), (0.3, 60.0))
        self.panel.traced.clear()
        self.panel.trace_of = None
        self.assertEqual(self.panel.by_setup()[0]["setups"][1]["sliding"], 0.3)

    def test_state_has_setups(self):
        self.setup("Soft", 1, values="Camber: -2 deg")
        self.run_at(2)
        doc = self.panel.state()
        self.assertEqual((doc["setups"][0]["values"], doc["runs"][0]["setup"]), ([["Camber", "-2 deg"]], doc["setups"][0]["id"]))


if __name__ == "__main__":
    unittest.main()
