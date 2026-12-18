import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import imports  # noqa: E402
import pace_notes  # noqa: E402
import recorder  # noqa: E402
from test_imports import fstring  # noqa: E402


def trace(seconds, metres=5000.0, throttle=0.6, slow_after=None):
    """Rows for each 5 m at an even pace, with the pace of a later part stretched when asked."""
    rows, clock, step = [], 0.0, seconds / (metres / 5.0)
    for i in range(int(metres / 5.0) + 1):
        rows.append([i * 5.0, round(clock, 3), 72.0, throttle, 0.5 if 600 <= i * 5.0 < 650 else 0.0, 0.0, "3", 4000,
                     float(i), 0.0])
        clock += step * (slow_after[1] if slow_after and i * 5.0 >= slow_after[0] else 1.0)
    return rows


class Stretches(unittest.TestCase):
    def test_best_and_typical_time_of_each_stretch(self):
        even, late, short = trace(100.0, 1000.0), trace(100.0, 1000.0, slow_after=(500.0, 2.0)), trace(30.0, 250.0)
        got = recorder.stretches([even, late, short])
        self.assertEqual([(part["from"], part["to"], part["runs"]) for part in got][:3], [(0, 100, 3), (100, 200, 3), (200, 300, 2)])
        self.assertEqual(len(got), 10)
        self.assertEqual((got[0]["best"], got[0]["typical"]), (10.0, 10.0))
        self.assertEqual((got[1]["best"], got[1]["typical"]), (10.0, 10.0))
        self.assertEqual((got[7]["best"], got[7]["typical"]), (10.0, 15.0))
        self.assertEqual(recorder.stretches([even]), [])
        self.assertEqual(recorder.stretches([even, []]), [])

    def test_stretches_run_past_a_run_left_early(self):
        finished, left = trace(100.0, 1000.0), trace(20.0, 200.0)
        got = recorder.stretches([finished, left])
        self.assertEqual((len(got), got[-1]["to"]), (10, 1000), "the whole stage, not only where the run left early was")
        self.assertEqual([part["best"] is None for part in got], [False, False] + [True] * 8)
        self.assertEqual(got[5]["runs"], 1)

    def test_stage_and_car_view(self):
        store = pace_notes.Store(":memory:")
        self.addCleanup(store.db.close)
        panel = pace_notes.Panel(pace_notes.load_config(os.devnull + ".none"), store)
        car = panel.add_car({"game": "acr", "name": "Mini"}, "t")["id"]
        other = panel.add_car({"game": "acr", "name": "Fiat"}, "t")["id"]
        stage = panel.add_stage({"game": "acr", "name": "Hafren"}, "t")["id"]
        early, later = trace(100.0, 1000.0, slow_after=(500.0, 1.2)), trace(100.0, 1000.0, slow_after=(500.0, 0.8))
        first = [row[:1] + [row[1] * 1.1] + row[2:] if row[0] <= 500.0 else row[:1] + [row[1] + 5.0] + row[2:] for row in later]
        ids = []
        for rows, moment in ((early, "2026-01-02T10:00"), (first, "2026-01-03T10:00")):
            run = panel.add_run({"game": "acr", "car": car, "stage": stage, "time": "%.3f" % rows[-1][1], "at": moment}, "t")
            store.insert("traces", {"run": run["id"], "data": recorder.pack(rows), "metres": 1000.0, "pauses": 0, "stops": 0,
                                    "top_kmh": 72.0})
            ids.append(run["id"])
        got = panel.heat({"stage": stage, "car": car})
        self.assertEqual((got["runs"], got["finished"], got["best_run"], len(got["stretches"])), (2, 2, ids[1], 10))
        self.assertEqual(got["best_ms"], round(1000 * first[-1][1]))
        self.assertEqual(got["gain_ms"], 5000, "the other run is 1 s faster through each of the first five stretches")
        self.assertEqual((got["stretches"][0]["best"], got["stretches"][0]["typical"]), (10.0, 10.5))
        empty = panel.heat({"stage": stage, "car": other})
        self.assertEqual((empty["runs"], empty["stretches"], empty["gain_ms"], empty["best_run"]), (0, [], None, None))
        with self.assertRaises(pace_notes.Problem):
            panel.heat({"stage": stage})


class Alignment(unittest.TestCase):
    def test_runs_line_up_by_place_on_the_road(self):
        best = [[float(m), m / 20.0, 72.0, 0.5, 0.0, 0.0, "3", 4000, float(m), 0.0] for m in range(0, 1001, 5)]
        spun, clock, metres = [], 0.0, 0.0
        for x in [float(m) for m in range(0, 501, 5)] + [495.0, 490.0, 485.0, 480.0] + [float(m) for m in range(485, 1001, 5)]:
            if spun:
                metres += abs(x - spun[-1][8])
            spun.append([metres, clock, 60.0, 0.5, 0.0, 0.0, "2", 3500, x, 3.0])
            clock += 0.3
        marks = recorder.along(spun, best)
        self.assertAlmostEqual(spun[-1][0], 1040.0)
        self.assertEqual((marks[0], marks[-1]), (0.0, 1000.0))
        self.assertTrue(all(b >= a for a, b in zip(marks, marks[1:])))
        placed = [[mark, row[1]] for mark, row in zip(marks, spun)]
        got = recorder.stretches([[[row[0], row[1]] for row in best], placed])
        self.assertEqual(len(got), 10)
        self.assertGreater(got[4]["typical"], got[3]["typical"], "time spent going back counts in its own stretch")
        self.assertAlmostEqual(got[9]["typical"], (5.0 + 6.0) / 2, delta=0.05)

    def test_trace_that_begins_part_way_counts_only_where_it_was(self):
        whole = [[float(m), m / 10.0] for m in range(0, 1001, 5)]
        quicker = [[float(m), m / 12.0] for m in range(0, 1001, 5)]
        late = [[float(m), 0.0 + (m - 300) / 20.0] for m in range(300, 1001, 5)]
        got = recorder.stretches([whole, quicker, late])
        self.assertEqual([part["runs"] for part in got[:4]], [2, 2, 2, 3])
        self.assertAlmostEqual(got[0]["best"], 100 / 12.0, places=2)
        self.assertGreater(got[0]["best"], 1.0, "no stretch is counted as driven in no time")
        self.assertEqual(recorder.stretches([whole]), [])


class Figures(unittest.TestCase):
    def test_measures(self):
        got = recorder.measures(trace(100.0, 1000.0, throttle=0.95))
        self.assertEqual((got["median_throttle"], got["full_throttle"], got["brake_applications"]), (0.95, 1.0, 1))
        self.assertEqual(got["coasting"], 0.0)
        self.assertIsNone(recorder.measures([]))

    def test_sections(self):
        even, late = trace(100.0, 2000.0), trace(100.0, 2000.0, slow_after=(1000.0, 1.5))
        got = recorder.sections(late, even)
        self.assertEqual([(part["from"], part["to"]) for part in got], [(0, 500), (500, 1000), (1000, 1500), (1500, 2000)])
        self.assertEqual([round(part["seconds"], 1) for part in got], [0.0, 0.0, 12.5, 12.5])
        self.assertEqual([round(part["seconds"], 1) for part in recorder.sections(even, late)], [0.0, 0.0, -12.5, -12.5])
        self.assertEqual(len(recorder.sections(trace(60.0, 1240.0), even)), 3, "a short last stretch is kept when long enough")
        self.assertEqual(recorder.sections([], even), [])


class Lookbacks(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        save = os.path.join(self.folder.name, "save.sav")
        with open(save, "wb") as fh:
            fh.write(fstring("WelesS3HafrenNorthCut2Forward") + fstring("MiniCooperS1275"))
        config = pace_notes.load_config(os.devnull + ".none")
        config["steam_logs"] = ""
        config["games"][0]["save"] = {"kind": "acr-gvas", "path": save}
        self.panel = pace_notes.Panel(config, pace_notes.Store(":memory:"))
        self.addCleanup(self.panel.store.db.close)
        self.panel.steam_cache = (time.time() + 1e9, {})
        self.panel.importer = imports.Importer(self.panel, config)
        self.start = 1797400000.0

    def drive(self, offset, seconds, finished=True, slow_after=None):
        rows = trace(seconds, slow_after=slow_after)
        return self.panel.record("acr", {
            "finished": finished, "start": self.start + offset, "time_ms": int(round(rows[-1][1] * 1000)),
            "metres": rows[-1][0], "pauses": 1, "stops": 2, "top_kmh": 124.0, "trace": rows})

    def test_no_sitting(self):
        self.assertEqual(self.panel.lookback(), {"sitting": None, "runs": [], "totals": None})
        self.assertIsNone(self.panel.state()["lookback"]["dr2"]["sitting"])

    def test_runs_against_best_before(self):
        old = self.drive(-4000, 300.0)
        seat = self.panel.store.insert("seat", {
            "game": "acr", "start": self.start, "last_seen": self.start + 1800, "seconds": 1800.0, "source": "watch",
            "is_open": 0, "who": "watch", "created": self.start})
        first, second = self.drive(60, 260.0), self.drive(600, 255.0, slow_after=(4000.0, 1.2))
        left = self.drive(1200, 134.0, finished=False)
        doc = self.panel.lookback("acr")
        self.assertEqual((doc["sitting"]["id"], doc["sitting"]["open"]), (seat, False))
        self.assertEqual([run["id"] for run in doc["runs"]], [first, second, left], "the run before the sitting is left out")
        one, two, three = doc["runs"]
        self.assertEqual((one["nth"], one["best_before_ms"], one["gap_ms"], one["new_best"]), (2, 300000, -40000, True))
        self.assertEqual((one["against"]["run"], len(one["against"]["sections"])), (old, 10))
        self.assertEqual(two["best_before_ms"], 260000)
        self.assertTrue(two["new_best"] is False and two["gap_ms"] > 0)
        lost = [part["seconds"] for part in two["against"]["sections"]]
        self.assertTrue(all(part < 0 for part in lost[:8]) and all(part > 0 for part in lost[8:]), lost)
        self.assertAlmostEqual(sum(lost), two["gap_ms"] / 1000, places=1)
        self.assertEqual((three["finished"], three["gap_ms"], three["new_best"]), (0, None, False))
        self.assertEqual(three["trace"]["brake_applications"], 1)
        self.assertEqual(doc["totals"], {"runs": 3, "finished": 2, "new_bests": 1, "metres": 15000.0, "pauses": 3, "stops": 6})
        self.assertEqual(self.panel.state()["lookback"]["acr"]["runs"][0]["id"], first)
        self.assertEqual(self.panel.lookback(sitting=seat)["sitting"]["id"], seat)
        self.assertEqual(self.panel.trace(first)["median_throttle"], 0.6)
        with self.assertRaises(pace_notes.Problem):
            self.panel.lookback(sitting=999)
        self.panel.delete({"table": "runs", "id": first})
        self.assertNotIn(first, self.panel.traced)
        self.assertEqual(self.panel.lookback("acr")["runs"][0]["against"]["run"], old)


if __name__ == "__main__":
    unittest.main()
