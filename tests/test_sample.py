import datetime
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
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
            self.assertEqual((made["counts"]["rallies"], made["counts"]["plan"], made["counts"]["notes"]), (4, 6, 5))
            latest = self.rows(first, "SELECT max(at) AS at FROM runs")[0]["at"]
            self.assertLess(latest, NOW.timestamp())
            self.assertGreater(latest, NOW.timestamp() - 7200)

    def test_each_trace_is_a_run_of_its_time(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.db")
            sample.build(path, NOW)
            found = self.rows(path, "SELECT traces.data, traces.metres, runs.time_ms FROM traces JOIN runs ON runs.id = traces.run")
            self.assertGreater(len(found), 20)
            for row in found:
                trace = recorder.unpack(row["data"])
                self.assertEqual({len(point) for point in trace}, {10})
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


if __name__ == "__main__":
    unittest.main()
