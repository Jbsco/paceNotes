import datetime
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import demo  # noqa: E402
import pace_notes  # noqa: E402
import recorder  # noqa: E402
import sample  # noqa: E402

NOW = datetime.datetime(2026, 6, 14, 21, 30)


class Samples(unittest.TestCase):
    def rows(self, path, sql):
        store = pace_notes.Store(path)
        try:
            return store.rows(sql)
        finally:
            store.db.close()

    def test_two_builds_of_one_moment_are_alike(self):
        with tempfile.TemporaryDirectory() as folder:
            first, second = os.path.join(folder, "a.db"), os.path.join(folder, "b.db")
            made = sample.build(first, NOW)
            self.assertEqual(sample.build(second, NOW)["counts"], made["counts"])
            sql = "SELECT at, game, car, stage, time_ms, finished, offs FROM runs ORDER BY id"
            self.assertEqual(self.rows(first, sql), self.rows(second, sql))
            self.assertGreater(made["counts"]["runs"], 80)
            self.assertGreater(made["counts"]["seat"], 100)
            self.assertEqual((made["counts"]["rallies"], made["counts"]["plan"], made["counts"]["notes"]), (4, 9, 5))
            latest = self.rows(first, "SELECT max(at) AS at FROM runs")[0]["at"]
            self.assertLess(latest, NOW.timestamp())
            self.assertGreater(latest, NOW.timestamp() - 7200)

    def test_history_is_one_for_every_day_of_the_week(self):
        def history(folder, now):
            path = os.path.join(folder, now.strftime("%d.db"))
            sample.build(path, now)
            when = lambda at: datetime.datetime.fromtimestamp(at)
            return ([((now.date() - when(r["at"]).date()).days, when(r["at"]).time(), r["game"], r["car"], r["stage"], r["time_ms"], r["offs"], r["spins"])
                     for r in self.rows(path, "SELECT * FROM runs ORDER BY id")],
                    [(r["run"], r["incidents"]) for r in self.rows(path, "SELECT run, incidents FROM traces ORDER BY run")])

        with tempfile.TemporaryDirectory() as folder:
            first = history(folder, NOW)
            for days in (3, 6):
                self.assertEqual(history(folder, NOW + datetime.timedelta(days=days)), first)

    def test_each_trace_is_a_run_of_its_time(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.db")
            sample.build(path, NOW)
            found = self.rows(path, "SELECT traces.data, traces.metres, runs.time_ms FROM traces JOIN runs ON runs.id = traces.run")
            self.assertGreater(len(found), 20)
            for row in found:
                trace = recorder.unpack(row["data"])
                self.assertEqual({len(point) for point in trace}, {11})
                self.assertTrue(all(b[1] > a[1] and b[0] > a[0] for a, b in zip(trace, trace[1:])))
                self.assertAlmostEqual(trace[-1][1] * 1000, row["time_ms"], delta=1500)
                self.assertLess(max(point[2] for point in trace), 190)
                self.assertTrue(all(0 <= point[3] <= 1 and 0 <= point[4] <= 1 and -1 <= point[5] <= 1 for point in trace))

    def test_road_speed_keeps_to_what_a_car_can_do(self):
        import random
        path = sample.road(random.Random(3), 3000.0)
        speed = sample.pace(path)
        self.assertEqual(len(path), 601)
        self.assertLessEqual(max(speed), 36.0)
        for a, b in zip(speed, speed[1:]):
            self.assertLessEqual(b * b - a * a, 2 * 3.0 * 5.0 + 1e-6)
            self.assertLessEqual(a * a - b * b, 2 * 6.5 * 5.0 + 1e-6)


class Demos(unittest.TestCase):
    def test_site_has_what_its_page_asks_for(self):
        with tempfile.TemporaryDirectory() as out:
            names = demo.build(out, "v9.9.9", "https://example.org/paceNotes", NOW)
            with open(os.path.join(out, "index.html"), encoding="utf-8") as fh:
                page = fh.read()
            self.assertLess(page.index('<script src="demo.js">'), page.index('<script src="app.js">'))
            for name, _ in pace_notes.STATIC.values():
                self.assertTrue(os.path.isfile(os.path.join(out, name)), name)
            self.assertTrue(os.path.isfile(os.path.join(out, "demo.js")))
            with open(os.path.join(out, "data", "state.json"), encoding="utf-8") as fh:
                text = fh.read()
            state = json.loads(text)
            self.assertEqual((state["read_only"], state["version"], state["repository"], state["update"]),
                             (True, "v9.9.9", "https://example.org/paceNotes", None))
            self.assertNotIn(os.path.expanduser("~"), text)
            self.assertGreater(len(state["traced"]), 20)
            for ident in state["traced"]:
                self.assertIn("trace-%s" % ident, names)
            pairs = {}
            for run in state["runs"]:
                if str(run["id"]) in {str(ident) for ident in state["traced"]}:
                    pairs[(run["stage"], run["car"])] = pairs.get((run["stage"], run["car"]), 0) + 1
            for (stage, car), count in pairs.items():
                self.assertEqual("heat-%d-%d" % (stage, car) in names, count > 1)
            with open(os.path.join(out, "data", "live.json"), encoding="utf-8") as fh:
                live = json.load(fh)
            rows = live["rows"]
            self.assertEqual((live["rate"], live["about"]["game"], len(rows)), (100, "acr", 6000))
            self.assertTrue(all(len(row) == 10 and 0 <= row[7] <= 1 and row[2] > 0 and 0 <= row[3] <= 1 and 0 <= row[4] <= 1
                                for row in rows))
            self.assertGreater(len(live["before"]), 100, "course driven before the drive starts")
            self.assertLess(max(abs(b[8] - a[8]) + abs(b[9] - a[9]) for a, b in zip(rows, rows[1:])), 3, "place has no step")
            self.assertTrue(all(abs(b[0] - a[0] - 10.0) < 0.01 and b[6] > a[6] for a, b in zip(rows, rows[1:])),
                            "a reading each 10 ms, with a clock that runs")
            self.assertLess(max(abs(b[2] - a[2]) for a, b in zip(rows, rows[1:])), 251, "engine speed has no step")
            def data(name):
                with open(os.path.join(out, "data", name + ".json"), encoding="utf-8") as fh:
                    return json.load(fh)

            trace = data("trace-%s" % next(iter(state["traced"])))
            self.assertEqual((trace["columns"][-1], len(trace["rows"][0])), ("slip", 11))
            self.assertTrue(0 < trace["median_slip"] < 10 and trace["sliding"] < 0.5, trace["median_slip"])
            heats = [data(name) for name in names if name.startswith("heat-")]
            self.assertTrue(any((part["slip"] or 0) >= 10 for heat in heats for part in heat["stretches"]),
                            "some stretches of the sample slide 10 degrees or more")
            with open(os.path.join(out, "data", "timing.json"), encoding="utf-8") as fh:
                self.assertTrue(any(row["key"] == "reload_s" for row in json.load(fh)))


class Drive(unittest.TestCase):
    def test_invented_drive_reads_as_a_game_sends_it(self):
        import decode
        import drive
        rows, metres = sample.invented_drive(seconds=5.0)
        self.assertEqual((len(rows), [row[0] for row in rows[:3]]), (500, [0.0, 10.0, 20.0]))
        row = rows[250]
        got = decode.dr2(drive.datagram(row, metres))
        self.assertEqual((got["gear"], got["laps"], round(got["rpm"]), round(got["max_rpm"])), (row[5], 2, row[2], 6500))
        for key, value in (("speed_kmh", row[1]), ("throttle", row[3]), ("brake", row[4]), ("stage_time", row[6]),
                           ("progress", row[7])):
            self.assertAlmostEqual(got[key], value, places=3, msg=key)
        self.assertIsNone(got["finished_s"])
        self.assertEqual(tuple(round(v, 1) for v in got["position"]), (row[8], 0.0, row[9]))
        self.assertTrue(all(len(row) == 10 for row in rows))
        before = sample.driven([[0, 30.0, 50.0, 0, 0, 0, "2", 3000, 1.0, 2.0], [5, 40.0, 52.0, 0, 0, 0, "2", 3000, 3.0, 4.0]], 35.0)
        self.assertEqual(before, [[1.0, 2.0, 50.0]])


if __name__ == "__main__":
    unittest.main()
