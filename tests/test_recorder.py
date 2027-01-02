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
import recorder  # noqa: E402
from test_imports import fstring, record  # noqa: E402


def reading(clock, speed=60.0, rpm=4000, x=0.0, packet=None):
    return {"stage_time": clock, "speed_kmh": speed, "rpm": rpm, "throttle": 0.5, "brake": 0.0, "steer": 0.1,
            "gear": "3", "distance": x, "position": (x, 0.0, 0.0), "packet": packet}


def drive(follower, now, clock, seconds, speed=60.0, rpm=4000, x=0.0, running=True):
    """Feeds 20 readings a second. Returns the time, clock and place reached, and any run that ended."""
    ended = []
    for _ in range(int(seconds * 20)):
        now += 0.05
        if running:
            clock += 0.05
            x += speed / 3.6 * 0.05
        out = follower.feed(now, reading(clock, speed if running or rpm else 0.0, rpm, x))
        if out:
            ended.append(out)
    return now, clock, x, ended


class Followers(unittest.TestCase):
    def test_start_pause_finish(self):
        f = recorder.Follower()
        now, _, x, ended = drive(f, 1000.0, 0.0, 3, running=False)
        self.assertEqual((ended, f.run), ([], None), "a clock that stands at zero is no run")
        now, clock, x, ended = drive(f, now, 0.0, 20, x=x)
        self.assertEqual(ended, [])
        now, clock, x, ended = drive(f, now, clock, 6, rpm=0, x=x, running=False)
        self.assertEqual((ended, f.run["pauses"]), ([], 1), "a held clock with no engine speed is a pause")
        now, clock, x, ended = drive(f, now, clock, 10, x=x)
        self.assertEqual(ended, [])
        now, clock, x, ended = drive(f, now, clock, 3, x=x, running=False)
        self.assertEqual(len(ended), 1, "a held clock with the engine running is a finish")
        run = ended[0]
        self.assertEqual((run["finished"], run["time_ms"], run["pauses"], run["stops"]), (True, 30000, 1, 0))
        self.assertAlmostEqual(run["start"], 1000.0 + 3, places=1)
        self.assertAlmostEqual(run["metres"], 500.0, delta=2.0)
        self.assertGreater(len(run["trace"]), 90)
        self.assertEqual(run["trace"][0][6], "3")
        now, clock, x, ended = drive(f, now, clock, 5, x=x, running=False)
        self.assertEqual((ended, f.run), ([], None), "a finished clock that stays up starts nothing")
        f.feed(now + 1, reading(None))
        now, clock, x, ended = drive(f, now + 1, 0.0, 2)
        self.assertIsNotNone(f.run)

    def test_finished_run_has_stage_length_by_the_game_s_distance(self):
        def lap(seconds=60, start=200.0, clock=0.0, finish=True, bias=0.0, **more):
            f = recorder.Follower()
            now, clock, x, _ = drive(f, 1000.0, clock, seconds, x=start)
            if more:
                f.run.update(more)
            if bias:
                f.feed(now + 0.05, dict(reading(clock + 0.05, x=x + 1.0), distance=x + bias))
                clock += 0.05
            if not finish:
                return f.close(False)
            return drive(f, now + 0.05, clock, 3, x=x, running=False)[3][0]
        run = lap()
        self.assertTrue(run["finished"])
        self.assertAlmostEqual(run["length_m"], 1000.0, delta=1.0)
        self.assertAlmostEqual(lap(bias=60.0)["length_m"], 1059.0, delta=2.0, msg="distance at the finish, not the metres driven")
        self.assertIsNone(lap(finish=False)["length_m"], "a run left early")
        self.assertIsNone(lap(seconds=20)["length_m"], "under 500 m")
        self.assertIsNone(lap(clock=30.0)["length_m"], "joined on the way")
        self.assertIsNone(lap(lap=2)["length_m"], "a lap of a circuit")
        self.assertIsNone(lap(bias=-990.0)["length_m"], "a distance that started again on the way")
        self.assertIsNone(lap(bias=400.0)["length_m"], "over a tenth away from the driven path")
        self.assertIsNone(lap(origin=None)["length_m"], "a game that gives no distance at the start")

    def test_names_seen_during_run_are_kept(self):
        f = recorder.Follower()
        now, clock, x, _ = drive(f, 1000.0, 0.0, 5)
        f.feed(now + 0.05, dict(reading(clock + 0.05, x=x), names=("Mini Cooper S 1275", "Wales Banc Gwyn")))
        now, clock, x, ended = drive(f, now + 0.05, clock + 0.05, 5, x=x)
        now, clock, x, ended = drive(f, now, clock, 3, x=x, running=False)
        self.assertEqual(ended[0]["names"], ("Mini Cooper S 1275", "Wales Banc Gwyn"), "a page without names keeps the last")

    def test_frozen_game_is_no_finish(self):
        f, now, clock, packet = recorder.Follower(), 0.0, 0.0, 100
        for _ in range(400):
            now, clock, packet = now + 0.05, clock + 0.05, packet + 1
            self.assertIsNone(f.feed(now, reading(clock, packet=packet)))
        for _ in range(80):
            now += 0.05
            self.assertIsNone(f.feed(now, reading(clock, packet=packet)), "the same page again is a game that stands still")
        for _ in range(200):
            now, clock, packet = now + 0.05, clock + 0.05, packet + 1
            self.assertIsNone(f.feed(now, reading(clock, packet=packet)))
        ended = None
        for _ in range(60):
            now, packet = now + 0.05, packet + 1
            ended = ended or f.feed(now, reading(clock, packet=packet))
        self.assertEqual((ended["finished"], ended["time_ms"]), (True, 30000), "new pages with a held clock are a finish")

    def test_left_and_restarted(self):
        f = recorder.Follower()
        now, clock, x, _ = drive(f, 0.0, 0.0, 40)
        out = f.feed(now + 0.05, reading(None))
        self.assertEqual((out["finished"], out["time_ms"]), (False, 40000))
        now, clock, x, _ = drive(f, now, 0.0, 50)
        now, clock, x, ended = drive(f, now, 0.0, 5)
        self.assertEqual([(r["finished"], r["time_ms"]) for r in ended], [(False, 50000)])
        self.assertAlmostEqual(f.run["clock"], 5.0, places=2)

    def test_clock_back_at_zero_is_no_run(self):
        f = recorder.Follower()
        now, clock, x, _ = drive(f, 0.0, 0.0, 40)
        out = f.feed(now + 0.05, reading(0.0, speed=0.0))
        self.assertEqual((out["finished"], out["time_ms"], f.run), (False, 40000, None))
        now, _, _, ended = drive(f, now + 0.05, 0.0, 5, speed=0.0, running=False)
        self.assertEqual((ended, f.run), ([], None), "a clock held at zero after a restart finishes nothing")
        now, clock, x, ended = drive(f, now, 0.0, 2)
        self.assertIsNotNone(f.run, "the run starts once the clock moves")

    def test_zero_clock_of_paused_game_ends_no_run(self):
        f = recorder.Follower()
        now, clock, x, _ = drive(f, 0.0, 0.0, 40)
        blank = dict(reading(0.0, speed=0.0, rpm=0, x=-500.0), blank=True)
        for _ in range(30):
            now += 0.05
            self.assertIsNone(f.feed(now, blank), "a zero on a blank page, with the car shown at the start")
        self.assertIsNone(f.feed(now + 0.05, dict(reading(clock + 0.01, speed=0.0, rpm=0, x=x), blank=True)))
        now, clock, x, ended = drive(f, now + 0.05, clock + 0.01, 5, x=x)
        self.assertEqual(ended, [])
        self.assertAlmostEqual(f.run["metres"], 45 * 60 / 3.6, delta=2.0, msg="one run, with no distance for the zero")
        for _ in range(int(recorder.BLANK_S * 20) - 1):
            now += 0.05
            self.assertIsNone(f.feed(now, blank))
        out = f.feed(now + 0.5, blank)
        self.assertEqual((out["finished"], out["time_ms"], f.run), (False, 45010, None), "left where the zero stays")

    def test_laps_of_a_circuit(self):
        f = recorder.Follower()
        now, clock, x, _ = drive(f, 0.0, 0.0, 60)
        now, clock, x, ended = drive(f, now, 0.0, 58, x=x)
        self.assertEqual([(run["finished"], run["time_ms"], run["lap"]) for run in ended], [(True, 60000, 1)],
                         "a clock back near zero with the car going on is a lap, not a restart")
        now, clock, x, ended = drive(f, now, 0.0, 5, x=x)
        self.assertEqual([(run["finished"], run["time_ms"], run["lap"]) for run in ended], [(True, 58000, 2)])
        self.assertEqual(f.run["lap"], 3)
        now, clock, x, ended = drive(f, now, 0.0, 2)
        self.assertEqual([(run["finished"], run["lap"]) for run in ended], [(False, 3)], "a restart at the start ends a lap unfinished")
        self.assertNotIn("lap", f.run)

    def test_air_temperature_at_the_start_of_a_run(self):
        f = recorder.Follower()
        f.feed(100.0, reading(0.05))
        self.assertIsNone(f.run["air_c"], "a first reading without one")
        f.feed(100.05, dict(reading(0.1, x=1.0), air_c=10.4512))
        f.feed(100.1, dict(reading(0.15, x=2.0), air_c=7.2))
        self.assertEqual(f.close(False)["air_c"], 10.45, "the first one given stays as the run goes down the hill")
        f.feed(200.0, reading(0.05))
        self.assertIsNone(f.close(False)["air_c"], "a game that gives none")

    def test_stop_counted_once(self):
        f = recorder.Follower()
        now, clock, x, _ = drive(f, 0.0, 0.0, 10)
        now, clock, x, _ = drive(f, now, clock, 8, speed=0.0, x=x)
        now, clock, x, _ = drive(f, now, clock, 5, x=x)
        self.assertEqual(f.run["stops"], 1)

    def test_pack(self):
        trace = [[0.0, 0.05, 10.0, 0.5, 0.0, 0.1, "1", 3000, 1.0, 2.0]]
        self.assertEqual(recorder.unpack(recorder.pack(trace)), trace)


class Incidents(unittest.TestCase):
    def feed(self, f, now, clock, x, seconds, speed=60.0, tilt=5.0, slip=3.0, jump=0.0, gear="3", heading=0.0, jolt=None,
             aids=None):
        for i in range(int(seconds * 20)):
            now, clock, x = now + 0.05, clock + 0.05, x + speed / 3.6 * 0.05 + (jump if i == 0 else 0.0)
            ended = f.feed(now, dict(reading(clock, speed, 4000, x), tilt=tilt, slip=slip, gear=gear, heading=heading,
                                     aids=aids, **({} if jolt is None else {"jolt": jolt if i == 0 else 1.0})))
        return now, clock, x, ended

    def test_aids_and_gears_of_a_run(self):
        f = recorder.Follower()
        now, clock, x, _ = self.feed(f, 100.0, 0.0, 0.0, 5, aids={"auto"})
        now, clock, x, _ = self.feed(f, now, clock, x, 1, aids={"auto", "abs"})
        now, clock, x, _ = self.feed(f, now, clock, x, 5, aids={"auto"})
        ended = f.close(False)
        self.assertEqual((ended["abs"], ended["tcs"], ended["gears"]), ("on", None, "auto"),
                         "an aid that never acted says nothing of itself")
        now, clock, x, _ = self.feed(f, now, 0.0, 0.0, 5, aids={"auto", "tcs"})
        now, clock, x, _ = self.feed(f, now, clock, x, 5, aids={"manual"})
        ended = f.close(False)
        self.assertEqual((ended["abs"], ended["tcs"], ended["gears"]), (None, "on", None), "gears changed in the run")
        now, clock, x, _ = self.feed(f, now, 0.0, 0.0, 5)
        ended = f.close(False)
        self.assertEqual((ended["abs"], ended["tcs"], ended["gears"]), (None, None, None), "a game that gives none")

    def test_rolls_spins_and_recoveries_are_counted(self):
        f = recorder.Follower()
        now, clock, x, _ = self.feed(f, 100.0, 0.0, 0.0, 5)
        now, clock, x, _ = self.feed(f, now, clock, x, 1.5, speed=20.0, tilt=109.0, slip=50.0)
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=20.0, tilt=50.0)
        now, clock, x, _ = self.feed(f, now, clock, x, 4)
        self.assertEqual((f.run["rolls"], f.run["spins"]), (1, 0), "one roll that comes back past 70 degrees, no spin")
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=50.0, slip=120.0)
        now, clock, x, _ = self.feed(f, now, clock, x, 4)
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=50.0, slip=150.0)
        now, clock, x, _ = self.feed(f, now, clock, x, 4, speed=20.0, slip=140.0)
        self.assertEqual(f.run["spins"], 2, "a spin above 30 km/h, and none below it")
        now, clock, x, _ = self.feed(f, now, clock, x, 4, speed=0.5)
        before = f.run["metres"]
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=0.5, jump=40.0)
        self.assertEqual(f.run["offs"], 1, "a jump while stopped is a recovery")
        self.assertLess(f.run["metres"] - before, 5.0, "and not distance driven")
        now, clock, x, _ = self.feed(f, now, clock, x, 4)
        _, _, _, ended = drive(f, now, clock, 3, x=x, running=False)
        self.assertEqual((ended[0]["offs"], ended[0]["spins"], ended[0]["rolls"]), (1, 2, 1))
        marks = ended[0]["incidents"]
        self.assertEqual([kind for _, kind, _ in marks], ["roll", "spin", "spin", "off"], "each counted one is marked")
        self.assertEqual(marks, sorted(marks), "in the order they came")
        self.assertAlmostEqual(marks[0][0], 5.05, places=2, msg="at the stage clock of the first reading past 70 degrees")

    def test_roll_off_the_course_is_roll_and_off(self):
        f = recorder.Follower()
        now, clock, x, _ = self.feed(f, 100.0, 0.0, 0.0, 5)
        now, clock, x, _ = self.feed(f, now, clock, x, 3, speed=40.0, tilt=150.0)
        now, clock, x, _ = self.feed(f, now, clock, x, 0.5, speed=34.0, slip=95.0)
        now, clock, x, _ = self.feed(f, now, clock, x, 5, speed=0.5)
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=0.5, jump=21.0)
        self.assertEqual((f.run["rolls"], f.run["offs"]), (1, 1), "a roll that ends with the car put back is a roll and an off")
        now, clock, x, _ = self.feed(f, now, clock, x, 5)
        now, clock, x, _ = self.feed(f, now, clock, x, 3, speed=40.0, tilt=150.0)
        now, clock, x, _ = self.feed(f, now, clock, x, 10)
        self.assertEqual((f.run["rolls"], f.run["offs"]), (2, 1), "a roll the car drives on from is a roll only")

    def test_every_reset_is_an_off(self):
        f = recorder.Follower()
        now, clock, x, _ = self.feed(f, 100.0, 0.0, 0.0, 5)
        now, clock, x, _ = self.feed(f, now, clock, x, 3, speed=40.0, tilt=150.0)
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=0.0, tilt=150.0)
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=0.0, tilt=2.0, gear="N", jump=4.0)
        self.assertEqual((f.run["rolls"], f.run["offs"]), (1, 1), "put back from its roof, 4 m away")
        self.assertEqual(f.run["incidents"][-1][1], "off")
        now, clock, x, _ = self.feed(f, now, clock, x, 5)
        before = f.run["metres"]
        now, clock, x, _ = self.feed(f, now, clock, x, 2, speed=0.0, heading=1.0)
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=0.0, heading=0.0, gear="N")
        self.assertEqual(f.run["offs"], 2, "turned by 57 degrees where it stood")
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=0.0, gear="N", jump=3.0)
        self.assertEqual(f.run["offs"], 3, "put back again a second later")
        self.assertEqual(f.run["metres"], before, "and none of it is distance driven")

    def test_standing_or_turning_car_is_no_reset(self):
        f = recorder.Follower()
        now, clock, x, _ = self.feed(f, 100.0, 0.0, 0.0, 5)
        now, clock, x, _ = self.feed(f, now, clock, x, 3, speed=0.0, gear="N")
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=40.0, heading=0.5)
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=40.0, heading=1.0)
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=0.0, heading=1.5)
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=0.0, tilt=40.0, heading=1.5, gear="N")
        self.assertEqual(f.run["offs"], 0, "in neutral where it stopped, tilted further, or turned while in gear")

    def test_crash_is_marked_once(self):
        f = recorder.Follower()
        now, clock, x, _ = self.feed(f, 100.0, 0.0, 0.0, 5)
        now, clock, x, _ = self.feed(f, now, clock, x, 0.5, speed=50.0, slip=120.0)
        self.assertEqual((f.run["spins"], f.run["rolls"]), (1, 0))
        for tilt in (150.0, 20.0, 150.0, 20.0, 150.0):
            now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=40.0, tilt=tilt)
        self.assertEqual((f.run["spins"], f.run["rolls"]), (0, 1), "a spin into a tumble of three turns is one roll")
        self.assertEqual([kind for _, kind, _ in f.run["incidents"]], ["roll"])
        self.assertAlmostEqual(f.run["incidents"][0][0], 5.05, places=2, msg="marked where the crash began")
        now, clock, x, _ = self.feed(f, now, clock, x, 4)
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=40.0, tilt=150.0)
        self.assertEqual(f.run["rolls"], 2, "a roll 3 s after the car was upright again is another crash")
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=0.0, tilt=2.0, gear="N", jump=4.0)
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=50.0, slip=120.0)
        self.assertEqual((f.run["offs"], f.run["spins"], f.run["rolls"]), (1, 0, 2), "a reset ends the crash")

    def test_hard_hit_the_car_drives_on_from(self):
        f = recorder.Follower()
        now, clock, x, _ = self.feed(f, 100.0, 0.0, 0.0, 5, jolt=1.0)
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=20.0, jolt=39.0)
        self.assertEqual(f.run["hits"], 1, "39 g with speed from 60 to 20 km/h half a second later")
        self.assertAlmostEqual(f.run["incidents"][0][0], 5.05, places=2, msg="marked at its jolt")
        now, clock, x, _ = self.feed(f, now, clock, x, 5, jolt=1.0)
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=55.0, jolt=14.0)
        now, clock, x, _ = self.feed(f, now, clock, x, 5, jolt=1.0)
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=10.0, jolt=1.0)
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=4.0, jolt=30.0)
        self.assertEqual(f.run["hits"], 1, "a kerb at speed, and a bump at walking pace, are no hits")
        now, clock, x, _ = self.feed(f, now, clock, x, 5, jolt=1.0)
        now, clock, x, _ = self.feed(f, now, clock, x, 0.5, speed=20.0, jolt=25.0)
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=30.0, tilt=150.0, jolt=1.0)
        self.assertEqual((f.run["hits"], f.run["rolls"]), (1, 1), "a hit that ends in a roll is that roll")
        self.assertEqual([kind for _, kind, _ in f.run["incidents"]], ["hit", "roll"])
        now, clock, x, _ = self.feed(f, now, clock, x, 5, jolt=1.0)
        _, _, _, ended = drive(f, now, clock, 3, x=x, running=False)
        self.assertEqual(ended[0]["hits"], 1)

    def test_hit_before_a_reset_is_that_off(self):
        f = recorder.Follower()
        now, clock, x, _ = self.feed(f, 100.0, 0.0, 0.0, 5, jolt=1.0)
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=10.0, jolt=40.0)
        self.assertEqual(f.run["hits"], 1)
        now, clock, x, _ = self.feed(f, now, clock, x, 5, speed=0.0, jolt=1.0)
        now, clock, x, _ = self.feed(f, now, clock, x, 1, speed=0.0, gear="N", jump=6.0, jolt=1.0)
        self.assertEqual((f.run["hits"], f.run["offs"]), (0, 1), "the car drove 3 m on and was put back")
        self.assertEqual([kind for _, kind, _ in f.run["incidents"]], ["off"])

    def test_no_attitude_counts_nothing(self):
        f, now, clock, x = recorder.Follower(), 100.0, 0.0, 0.0
        now, clock, x, ended = drive(f, now, clock, 10)
        now, clock, x, ended = drive(f, now, clock, 3, x=x, running=False)
        self.assertEqual((ended[0]["offs"], ended[0]["spins"], ended[0]["rolls"], ended[0]["hits"]), (None, None, None, None))
        self.assertIsNone(ended[0]["incidents"])


def straight(stop=None, longer=0.0):
    """A 1.5 km trace at 72 km/h along x, as rows of 5 m. A stop at 500 m adds 10 s, with slow rows from 495 to 525 m.

    longer adds to the distance driven after the stop, as a trip off the road would, while x stays on the road.
    """
    slow = {495: 30.0, 500: 0.5, 505: 20.0, 510: 35.0, 515: 45.0, 520: 55.0, 525: 62.0}
    rows = []
    for m in range(0, 1505, 5):
        late = stop is not None and m >= 500
        rows.append([m + (longer if late else 0.0), m / 20.0 + (10.0 if late else 0.0),
                     slow.get(m, 72.0) if stop is not None else 72.0, 0.5, 0.0, 0.0, "3", 4000, float(m), 0.0])
    return rows


class Costs(unittest.TestCase):
    def test_stop_costs_its_seconds_against_a_reference(self):
        lost = recorder.incident_costs(straight(True), [[35.0, "off", 500.0]], straight())
        self.assertEqual(len(lost), 1)
        self.assertEqual((lost[0]["kinds"], lost[0]["clock"], lost[0]["metres"]), (["off"], 35.0, 500.0))
        self.assertEqual((lost[0]["from"], lost[0]["to"]), (490.0, 530.0), "from the last row at pace to the first back at it")
        self.assertAlmostEqual(lost[0]["seconds"], 10.0, places=1)

    def test_stop_costs_its_seconds_against_the_speed_before(self):
        lost = recorder.incident_costs(straight(True), [[35.0, "roll", 500.0]])
        self.assertAlmostEqual(lost[0]["seconds"], 10.0, places=1)
        self.assertEqual(recorder.incident_costs(straight(True), [[0.5, "spin", 10.0]]), [], "no speed before it to judge by")

    def test_reference_followed_along_its_path(self):
        lost = recorder.incident_costs(straight(True, longer=40.0), [[35.0, "off", 500.0]], straight())
        self.assertAlmostEqual(lost[0]["seconds"], 10.0, places=1, msg="distance driven off the road is not stage")

    def test_incident_at_speed_joins_the_stop_it_leads_to(self):
        lost = recorder.incident_costs(straight(True), [[22.5, "roll", 450.0], [35.0, "off", 500.0]], straight())
        self.assertEqual([(item["kinds"], item["clock"], item["metres"]) for item in lost], [(["roll", "off"], 22.5, 450.0)])
        self.assertEqual((lost[0]["from"], lost[0]["to"]), (490.0, 530.0), "the stop's stretch counts for both")
        self.assertAlmostEqual(lost[0]["seconds"], 10.0, places=1)
        apart = recorder.incident_costs(straight(True), [[15.0, "hit", 300.0], [35.0, "off", 500.0]], straight())
        self.assertEqual([(item["kinds"], item["seconds"]) for item in apart], [(["hit"], 0.0), (["off"], 10.0)],
                         "over 100 m before it")

    def test_incidents_close_together_count_once(self):
        lost = recorder.incident_costs(straight(True), [[35.0, "off", 500.0], [34.9, "roll", 500.0]], straight())
        self.assertEqual(len(lost), 1)
        self.assertEqual(lost[0]["kinds"], ["roll", "off"])
        self.assertAlmostEqual(lost[0]["seconds"], 10.0, places=1)
        self.assertEqual(recorder.incident_costs(straight(), [], straight()), [])


class Slips(unittest.TestCase):
    def test_trace_rows_keep_heading_against_travel(self):
        f, now, clock, x = recorder.Follower(), 100.0, 0.0, 0.0
        for i in range(200):
            now, clock, x = now + 0.05, clock + 0.05, x + 1.0
            f.feed(now, dict(reading(clock, 72.0, 4000, x), slip=4.0 if i % 10 else 14.0, tilt=3.0))
        rows = f.run["trace"]
        self.assertTrue(all(len(row) == 11 for row in rows))
        figures = recorder.measures(rows)
        self.assertEqual(figures["median_slip"], 4.0)
        self.assertAlmostEqual(figures["sliding"], sum(1 for row in rows if row[10] > 10) / len(rows))
        g, now, clock = recorder.Follower(), 100.0, 0.0
        for i in range(100):
            now, clock = now + 0.05, clock + 0.05
            g.feed(now, dict(reading(clock, 72.0, 4000, i * 1.0), position=None, slip=None, distance=i * 1.0))
        self.assertEqual(g.run["trace"][-1][8:], [None, None, None], "no place and no slip below 2 m/s")
        self.assertIsNone(recorder.measures(g.run["trace"])["sliding"])

    def test_going_backwards_is_counted(self):
        rows = [[m * 5.0, m * 0.25, 72.0, 0.5, 0.0, 0.0, "3", 4000, m * 5.0, 0.0, 3.0] for m in range(40)]
        for i in (10, 11, 12):
            rows[i][2], rows[i][6] = 6.0, "R"
        rows[20][2], rows[20][10] = 8.0, 170.0
        rows[21][2], rows[21][10] = 50.0, 170.0
        rows[30][2], rows[30][6] = 0.5, "R"
        figures = recorder.measures(rows)
        self.assertEqual((figures["reversing"], figures["reverse_m"]), (2, 20),
                         "reverse gear on the move, and rolling back slowly; a spin above 30 km/h and reverse at a standstill are not")
        self.assertEqual(recorder.measures([[0.0, 0.0, 10.0, 0.5, 0.0, 0.0, "R", 900]])["reversing"], 1)

    def test_typical_slip_of_a_stretch(self):
        runs = [[[m, 0.0, 20.0 if 120 <= m < 170 else 3.0] for m in range(0, 300, 5)] for _ in range(3)]
        runs.append([[m, 0.0, None] for m in range(0, 300, 5)])
        self.assertEqual(recorder.typical_slip(runs, 100, 200), 11.5, "half the stretch at 20, half at 3")
        self.assertEqual(recorder.typical_slip(runs, 0, 100), 3.0)
        self.assertIsNone(recorder.typical_slip(runs[:1], 100, 200), "one run gives no typical figure")


class Selections(unittest.TestCase):
    def test_last_choice(self):
        blob = (b"xx" + fstring("WelesS3HafrenNorthFullForward") + struct.pack("<i", 7) + fstring("ServiceParkDefault")
                + fstring("WelesS3HafrenNorthCut2Forward") + fstring("MiniCooperS1275") + b"\0" * 30
                + record("AlsaceS2MunsterFullReverse", "Fiat131Abarth", [76.0, 502.0], 1797400000.0))
        self.assertEqual(imports.acr_selection(blob), ("WelesS3HafrenNorthCut2Forward", "MiniCooperS1275"))
        self.assertIsNone(imports.acr_selection(record("AlsaceS2MunsterFullReverse", "Fiat131Abarth", [76.0, 502.0], 1.8e9)))


def lap(clock, metres, speed=72.0, done=None, length=3000.0):
    return {"stage_time": clock, "distance": metres, "length": length, "finished_s": done, "speed_kmh": speed, "rpm": 5000,
            "throttle": 0.7, "brake": 0.0, "steer": 0.0, "gear": "3", "position": (metres, 0.0, 2.0 * metres),
            "max_rpm": 7330.4, "idle_rpm": 837.8, "gears": 4}


class Laps(unittest.TestCase):
    def stage(self, follower, now, clock, metres, seconds):
        ended = []
        for _ in range(int(seconds * 50)):
            now, clock, metres = now + 0.02, clock + 0.02, metres + 0.4
            out = follower.feed(now, lap(clock, metres))
            if out:
                ended.append(out)
        return now, clock, metres, ended

    def test_finish_time_is_the_game_s_with_its_penalty_apart(self):
        follower, now = recorder.LapFollower(), 1000.0
        for _ in range(50):
            now += 0.02
            self.assertIsNone(follower.feed(now, lap(0.0, -2.2, speed=0.0)))
        self.assertIsNone(follower.feed(now + 0.02, lap(10.0, -2.2, speed=0.0)))
        now, clock, metres, ended = self.stage(follower, now + 0.02, 10.0, 0.0, 60.0)
        self.assertEqual(ended, [])
        run = follower.feed(now + 0.02, lap(0.0, metres, done=70.03784))
        self.assertEqual((run["finished"], run["time_ms"], run["penalty_ms"], run["shown_ms"]), (True, 60037, 10000, 70037))
        self.assertEqual(run["signature"], {"length": 3000.0, "max_rpm": 7330.4, "idle_rpm": 837.8, "gears": 4, "start_z": -4.4})
        self.assertEqual(run["trace"][0][:2], [0.0, 0.0])
        self.assertAlmostEqual(run["trace"][-1][1], 60.0, delta=0.3)
        self.assertEqual(len(run["trace"][-1]), 10)
        self.assertAlmostEqual(run["start"], 1001.0, delta=0.1)
        self.assertIsNone(follower.feed(now + 0.04, lap(0.0, metres, done=70.03784)))
        self.assertIsNone(follower.feed(now + 0.06, lap(0.0, 0.0, speed=0.0, length=None)))

    def test_car_placed_on_the_start_line_is_no_reset(self):
        for waiting in (-20.2, 4000.0):
            follower, now = recorder.LapFollower(), 1000.0
            follower.feed(now, dict(lap(0.0, waiting, speed=0.0), tilt=1.0, slip=None, heading=2.0))
            follower.feed(now + 21.0, dict(lap(0.02, -2.2, speed=0.0), tilt=1.0, slip=None, heading=0.0))
            self.assertEqual((follower.run["offs"], follower.run["incidents"]), (0, []), "moved before its clock ran")
            self.assertEqual(follower.run["signature"]["start_z"], -4.4, "its start is where the clock started")
            follower.feed(now + 22.0, dict(lap(1.02, 20.0, speed=0.0), tilt=1.0, slip=None, heading=0.0))
            self.assertEqual(follower.run["offs"], 1, "and a move after that is one")

    def pulling(self, rear, front, throttle=1.0, seconds=12.0, then=None):
        """Drive found for a car whose axles turn at these shares of its speed, and at those of then after that time."""
        follower, now, clock, metres = recorder.LapFollower(), 1000.0, 0.0, 0.0
        for i in range(int(seconds * 100)):
            now, clock, metres = now + 0.02, clock + 0.02, metres + 0.4
            a, b = (rear, front) if then is None or i < seconds * 50 else then
            follower.feed(now, dict(lap(clock, metres), throttle=throttle, wheels=(72.0 * a, 72.0 * a, 72.0 * b, 72.0 * b)))
        return follower.feed(now + 0.02, lap(0.0, metres, done=clock))["drive"]

    def test_wheels_that_spin_show_the_drive(self):
        self.assertEqual(self.pulling(0.99, 1.15), "fwd")
        self.assertEqual(self.pulling(1.3, 0.97), "rwd")
        self.assertEqual(self.pulling(1.2, 1.2), "awd")
        self.assertIsNone(self.pulling(1.0, 1.0), "no wheel spun")
        self.assertIsNone(self.pulling(1.2, 1.2, throttle=0.6))
        self.assertIsNone(self.pulling(1.2, 1.2, seconds=4.0), "under 500 readings")
        self.assertEqual(self.pulling(1.2, 1.2, then=(0.6, 1.2)), "awd", "a tyre lost later changes nothing")

    def test_sectors_passed_are_splits(self):
        follower, now, clock, metres = recorder.LapFollower(), 1000.0, 0.0, 0.0
        follower.feed(now, dict(lap(0.0, 0.0, speed=0.0), sector=0))
        for _ in range(3000):
            now, clock, metres = now + 0.02, round(clock + 0.02, 2), metres + 1.0
            self.assertIsNone(follower.feed(now, dict(lap(clock, metres), sector=int(metres // 750))))
        run = follower.feed(now + 0.02, dict(lap(0.0, metres, done=60.0), sector=0))
        self.assertEqual(run["splits_ms"], [15000, 30000, 45000], "driven time at each new sector, none at the finish")

    def test_stage_left_or_started_again(self):
        follower = recorder.LapFollower()
        follower.feed(1000.0, lap(0.0, 0.0, speed=0.0))
        now, clock, metres, ended = self.stage(follower, 1000.0, 0.0, 0.0, 40.0)
        left = follower.feed(now + 0.02, lap(0.0, 0.0, speed=0.0, length=None))
        self.assertEqual((left["finished"], left["time_ms"], left["penalty_ms"]), (False, 40000, 0))
        follower.feed(2000.0, lap(0.0, 0.0, speed=0.0))
        now, clock, metres, ended = self.stage(follower, 2000.0, 0.0, 0.0, 35.0)
        again = follower.feed(now + 0.02, lap(0.0, 0.0, speed=0.0))
        self.assertEqual((again["finished"], again["time_ms"]), (False, 35000))
        self.assertIsNotNone(follower.run, "the stage that began again is followed")

    def test_pause_and_time_added_on_the_way(self):
        follower = recorder.LapFollower()
        follower.feed(1000.0, lap(0.0, 0.0, speed=0.0))
        now, clock, metres, _ = self.stage(follower, 1000.0, 0.0, 0.0, 10.0)
        follower.feed(now + 30.0, lap(clock + 0.02, metres + 0.4))
        follower.feed(now + 30.02, lap(clock + 12.04, metres + 0.8))
        now, clock, metres, _ = self.stage(follower, now + 30.02, clock + 12.04, metres + 0.8, 10.0)
        run = follower.feed(now + 0.02, lap(0.0, metres, done=clock + 0.0234))
        self.assertEqual((run["pauses"], run["penalty_ms"]), (1, 12000))
        self.assertAlmostEqual(run["time_ms"], 20063, delta=1)

    def test_time_added_while_no_reading_came(self):
        follower = recorder.LapFollower()
        follower.feed(1000.0, lap(0.0, 0.0, speed=0.0))
        now, clock, metres, _ = self.stage(follower, 1000.0, 0.0, 0.0, 10.0)
        now, clock, metres, _ = self.stage(follower, now + 1.6, clock + 31.6, metres, 10.0)
        now, clock, metres, _ = self.stage(follower, now + 5.0, clock + 5.0, metres + 100.0, 10.0)
        run = follower.feed(now + 0.02, lap(0.0, metres, done=clock + 0.0234))
        self.assertEqual((run["pauses"], run["penalty_ms"]), (0, 30000), "a repair adds time, readings lost on the way add none")
        self.assertAlmostEqual(run["time_ms"], 36623, delta=40)


class StoppedWheels(unittest.TestCase):
    def marks(self, *parts):
        """Drives parts of metres, each with a share of car speed for its front right wheel, and its brake. Returns marks."""
        follower, now, clock, metres = recorder.LapFollower(), 1000.0, 0.0, 0.0
        follower.feed(now, dict(lap(0.0, 0.0, speed=0.0), wheels=(0.0, 0.0, 0.0, 1.0)))
        for length, share, brake in parts:
            for _ in range(int(length)):
                now, clock, metres = now + 0.05, clock + 0.05, metres + 1.0
                follower.feed(now, dict(lap(clock, metres), brake=brake, wheels=(71.0, 71.0, 80.0, 72.0 * share)))
        return follower.close(False)["wheels"]

    def test_wheel_that_stops_is_marked_where_it_stopped(self):
        self.assertEqual(self.marks((500, 1.0, 0.0), (700, 0.1, 0.0)), [[25.05, "front right", 501.0, 1200.0]])

    def test_short_locks_and_braking_leave_no_mark(self):
        self.assertEqual(self.marks((500, 1.0, 0.0), (150, 0.0, 0.0), (300, 1.0, 0.0), (400, 0.0, 0.8), (100, 1.0, 0.0)), [])

    def test_wheel_that_turns_for_a_moment_stays_one_mark(self):
        self.assertEqual([mark[1:] for mark in self.marks((300, 1.0, 0.0), (400, 0.1, 0.0), (30, 1.0, 0.0), (300, 0.1, 0.0), (200, 1.0, 0.0), (100, 0.1, 0.0))],
                         [["front right", 301.0, 1330.0]])

    def test_wheel_lost_again_later_is_a_mark_of_its_own(self):
        self.assertEqual([mark[1:] for mark in self.marks((300, 0.1, 0.0), (800, 1.0, 0.0), (300, 0.1, 0.0))],
                         [["front right", 1.0, 300.0], ["front right", 1101.0, 1400.0]])

    def test_game_without_wheel_speeds_has_none(self):
        follower = recorder.LapFollower()
        follower.feed(1000.0, lap(0.0, 0.0, speed=0.0))
        follower.feed(1001.0, lap(1.0, 20.0))
        self.assertIsNone(follower.close(False)["wheels"])


class FlatTyres(unittest.TestCase):
    def marks(self, *parts, wheels=None):
        """Drives parts of metres, each with its suspension twist and how far each corner moves between readings."""
        follower, now, clock, metres = recorder.LapFollower(), 1000.0, 0.0, 0.0
        follower.feed(now, lap(0.0, 0.0, speed=0.0))
        for length, twist, moves in parts:
            for i in range(int(length)):
                now, clock, metres = now + 0.05, clock + 0.05, metres + 1.0
                lean = (-20.0 - twist / 4, -20.0 + twist / 4, -20.0 + twist / 4, -20.0 - twist / 4)
                reading = dict(lap(clock, metres), suspension=tuple(at + move * (i % 2) for at, move in zip(lean, moves)))
                follower.feed(now, dict(reading, wheels=wheels) if wheels else reading)
        return follower.close(False)["flats"]

    EVEN, FRONT_RIGHT, REAR_LEFT, FRONT_LEFT = (4, 4, 4, 4), (3, 4, 4, 8), (5, 4, 4, 2), (4, 4, 6, 4)

    def test_corner_that_stands_low_is_marked_until_its_repair(self):
        (clock, wheel, metres, to), = self.marks((1000, 3.0, self.EVEN), (2000, 45.0, self.FRONT_RIGHT), (1000, -3.0, self.EVEN))
        self.assertEqual((wheel, clock), ("front right", round(metres / 20, 3)))
        self.assertAlmostEqual(metres, 1000.0, delta=recorder.PART_M)
        self.assertAlmostEqual(to, 3000.0, delta=recorder.PART_M)

    def test_moving_suspension_tells_two_corners_apart(self):
        self.assertEqual([self.marks((1000, twist, moves))[0][1] for twist, moves in
                          ((45.0, self.REAR_LEFT), (-45.0, self.FRONT_LEFT), (-45.0, (4, 7, 4, 4)))], ["rear left", "front left", "rear right"])

    def test_short_or_small_twist_leaves_no_mark(self):
        self.assertEqual(self.marks((500, 0.0, self.EVEN), (300, 60.0, self.EVEN), (500, 0.0, self.EVEN), (2000, 12.0, self.EVEN),
                                    (400, -40.0, self.EVEN), (400, 40.0, self.EVEN), (500, 0.0, self.EVEN)), [])

    def test_lost_tyre_is_a_stopped_wheel_alone(self):
        self.assertEqual(self.marks((3000, 50.0, self.REAR_LEFT), wheels=(5.0, 71.0, 80.0, 80.0)), [])

    def test_game_without_suspension_has_none(self):
        follower = recorder.LapFollower()
        follower.feed(1000.0, lap(0.0, 0.0, speed=0.0))
        follower.feed(1001.0, lap(1.0, 20.0))
        self.assertIsNone(follower.close(False)["flats"])


class LapChanges(unittest.TestCase):
    def test_new_stage_or_car_ends_the_open_run(self):
        follower = recorder.LapFollower()
        follower.feed(1000.0, lap(0.0, 0.0, speed=0.0))
        follower.feed(1000.5, lap(0.0, 0.0, speed=0.0))
        other = lap(0.0, 0.0, speed=0.0, length=5000.0)
        ended = follower.feed(1001.0, other)
        self.assertEqual((ended["finished"], ended["signature"]["length"]), (False, 3000.0))
        self.assertEqual(follower.run["signature"]["length"], 5000.0)
        car = dict(lap(0.0, 0.0, speed=0.0, length=5000.0), gears=5)
        self.assertEqual(follower.feed(1001.5, car)["signature"]["gears"], 4)
        self.assertEqual(follower.run["signature"]["gears"], 5)

    def test_race_of_several_laps_is_not_followed(self):
        follower = recorder.LapFollower()
        race = dict(lap(0.0, 0.0, speed=0.0, length=1200.0), laps=4)
        self.assertIsNone(follower.feed(1000.0, race))
        self.assertIsNone(follower.run)
        follower.feed(2000.0, lap(0.0, 0.0, speed=0.0))
        follower.feed(2001.0, dict(lap(1.0, 20.0)))
        ended = follower.feed(2002.0, race)
        self.assertEqual((ended["finished"], follower.run), (False, None))

    def test_run_ends_when_readings_stop(self):
        follower = recorder.LapFollower()
        follower.feed(1000.0, lap(0.0, 0.0, speed=0.0))
        follower.feed(1001.0, lap(1.0, 20.0))
        self.assertIsNone(follower.expire(1010.0, 15.0))
        ended = follower.expire(1020.0, 15.0)
        self.assertEqual((ended["finished"], follower.run), (False, None))
        old = recorder.Follower()
        old.feed(500.0, {"stage_time": 2.0, "speed_kmh": 50.0, "rpm": 4000, "throttle": 0.5, "brake": 0.0, "steer": 0.0,
                         "gear": "2", "distance": 0.0, "position": (0.0, 0.0, 0.0), "packet": 1})
        self.assertIsNotNone(old.run)
        self.assertEqual(old.expire(530.0, 15.0)["finished"], False)


class Records(unittest.TestCase):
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
        self.start = 1797400000.0
        self.write(fstring("WelesS3HafrenNorthCut2Forward") + fstring("MiniCooperS1275"))

    def write(self, blob):
        with open(self.save, "wb") as fh:
            fh.write(blob)

    def ended(self, finished=True, time_ms=251257, start=None):
        return {"finished": finished, "start": start or self.start + 57, "time_ms": time_ms, "metres": 5376.0,
                "pauses": 2, "stops": 0, "top_kmh": 124.0, "trace": [[0.0, 0.05, 10.0, 0.5, 0.0, 0.1, "1", 3000, 1.0, 2.0]]}

    def test_car_and_stage_known_by_what_telemetry_says(self):
        listed = {"length": 11507.44, "max_rpm": 7000.0, "idle_rpm": 800.0, "gears": 4, "start_z": -4415.1}
        found = self.panel.row("runs", self.panel.record("dr2", dict(self.ended(time_ms=600000, start=self.start - 9000),
                                                                    penalty_ms=0, shown_ms=600000, signature=listed)))
        car, stage = self.panel.row("cars", found["car"]), self.panel.row("stages", found["stage"])
        self.assertEqual((car["name"], stage["name"], stage["location"]), ("Mini Cooper S", "Te Awanga Forward", "Hawkes Bay, New Zealand"))
        sign = {"length": 7777.0, "max_rpm": 7330.38, "idle_rpm": 837.76, "gears": 4, "start_z": 1.0}
        self.assertEqual(self.panel.record("acr", dict(self.ended(time_ms=600000, start=self.start - 5000), penalty_ms=0,
                                                       shown_ms=600000, signature=listed)) > 0, True)
        self.assertNotEqual(self.panel.row("stages", self.panel.row("runs", 2)["stage"])["name"], "Te Awanga Forward",
                            "another game's stage of that length is not on the list")
        first = self.panel.record("dr2", dict(self.ended(time_ms=630037), penalty_ms=10000, shown_ms=640037, signature=sign))
        run = self.panel.row("runs", first)
        car, stage = self.panel.row("cars", run["car"]), self.panel.row("stages", run["stage"])
        self.assertEqual((car["name"], stage["name"], stage["km"]), ("Car of 7330 rpm and 4 gears", "Stage of 7.78 km", 7.777))
        self.assertEqual((run["time_ms"], run["penalty_ms"]), (630037, 10000))
        self.assertEqual(run["note"], "Penalty of 10.0 s. The game shows 10:40.037.")
        self.assertEqual(self.panel.rename("cars", car["id"], {"name": "Renault 5 Turbo"})["name"], "Renault 5 Turbo")
        named = self.panel.rename("stages", stage["id"], {"name": "Quarry Lane (forward)", "location": "Wales"})
        self.assertEqual((named["name"], named["location"]), ("Quarry Lane (forward)", "Wales"))
        later = self.panel.record("dr2", dict(self.ended(time_ms=622500, start=self.start + 9000), penalty_ms=0,
                                              shown_ms=622500, signature=sign))
        again = self.panel.row("runs", later)
        self.assertEqual((again["car"], again["stage"], again["penalty_ms"], again["note"]), (car["id"], stage["id"], None, None))
        other = self.panel.add_car({"game": "dr2", "name": "Lancia Stratos"}, "t")
        with self.assertRaises(pace_notes.Problem):
            self.panel.rename("cars", other["id"], {"name": "mini cooper s"})

    def test_listed_name_takes_over_a_row_known_by_its_figures(self):
        stage = self.panel.store.insert("stages", {"game": "dr2", "name": "My home stage", "code": "length-11507", "who": "t", "created": 1.0})
        car = self.panel.store.insert("cars", {"game": "dr2", "name": "Car of 7000 rpm and 4 gears", "code": "engine-7000-800-4",
                                               "who": "t", "created": 1.0})
        sign = {"length": 11507.44, "max_rpm": 7000.0, "idle_rpm": 800.0, "gears": 4, "start_z": -4415.1}
        run = self.panel.row("runs", self.panel.record("dr2", dict(self.ended(time_ms=630037), penalty_ms=0, shown_ms=630037, signature=sign)))
        self.assertEqual((run["stage"], run["car"]), (stage, car))
        self.assertEqual(self.panel.row("stages", stage)["name"], "My home stage", "a name a person gave stays")
        self.assertEqual(self.panel.row("cars", car)["name"], "Mini Cooper S", "a placeholder takes the list's name")
        self.assertEqual(self.panel.row("stages", stage)["code"], "listed-Hawkes Bay, New Zealand Te Awanga Forward")

    S4 = {"length": 11507.44, "max_rpm": 8500.0, "idle_rpm": 1600.0, "gears": 5, "start_z": -4415.1}
    JOINT = "Lancia Delta S4 RX or Lancia Delta S4 or Peugeot 208 R2"

    def dr2_run(self, sign, drive=None, **other):
        run = dict(self.ended(**dict({"time_ms": 499954}, **other)), penalty_ms=0, signature=sign, drive=drive)
        return self.panel.row("runs", self.panel.record("dr2", dict(run, shown_ms=run["time_ms"])))

    def test_car_of_a_shared_engine_is_named_by_its_drive(self):
        run = self.dr2_run(self.S4, "awd")
        self.assertEqual(self.panel.row("cars", run["car"])["name"], "Lancia Delta S4")
        other = self.dr2_run(self.S4, "fwd", time_ms=520000, start=self.start + 4000)
        self.assertEqual(self.panel.row("cars", other["car"])["name"], "Peugeot 208 R2")

    def test_reading_a_run_again_moves_it_off_the_row_of_several_cars(self):
        joint = self.panel.store.insert("cars", {"game": "dr2", "name": self.JOINT, "code": "listed-" + self.JOINT, "who": "t", "created": 1.0})
        first, second = self.dr2_run(self.S4), self.dr2_run(self.S4, time_ms=520000, start=self.start + 4000)
        self.panel.store.write("UPDATE runs SET car = ?", (joint,))
        again = self.dr2_run(self.S4, "awd")
        self.assertEqual(again["id"], first["id"])
        self.assertEqual(self.panel.row("cars", again["car"])["name"], "Lancia Delta S4")
        self.assertEqual(self.panel.row("runs", second["id"])["car"], joint, "a run not read again stays")
        self.dr2_run(self.S4, "awd", time_ms=520000, start=self.start + 4000)
        self.assertIsNone(self.panel.store.one("SELECT id FROM cars WHERE id = ?", (joint,)), "a row that nothing names goes")

    def test_row_of_several_cars_that_a_person_renamed(self):
        joint = self.panel.store.insert("cars", {"game": "dr2", "name": "Lancia Delta S4", "code": "listed-" + self.JOINT, "who": "t", "created": 1.0})
        other = self.dr2_run(self.S4, "fwd")
        self.assertEqual(self.panel.row("cars", other["car"])["name"], "Peugeot 208 R2", "the row was named as another of those cars")
        run = self.dr2_run(self.S4, "awd", time_ms=520000, start=self.start + 4000)
        self.assertEqual((run["car"], self.panel.row("cars", joint)["code"]), (joint, "listed-Lancia Delta S4"))

    def test_run_named_from_choice_then_joined_by_save(self):
        ident = self.panel.record("acr", self.ended())
        run = self.panel.row("runs", ident)
        self.assertEqual((run["time_ms"], run["source"], run["finished"]), (251257, "telemetry", 1))
        self.assertEqual(self.panel.row("stages", run["stage"])["name"], "Hafren North (cut 2, forward)")
        self.assertEqual(self.panel.row("cars", run["car"])["code"], "MiniCooperS1275")
        self.assertEqual(self.panel.trace(ident)["rows"][0][6], "1")
        self.assertEqual(self.panel.state()["traced"][ident]["pauses"], 2)
        self.write(fstring("WelesS3HafrenNorthCut2Forward") + fstring("MiniCooperS1275") + b"\0" * 9
                   + record("WelesS3HafrenNorthCut2Forward", "MiniCooperS1275", [100.935, 181.474, 251.257], self.start))
        self.panel.importer.tick(time.time())
        runs = self.panel.listing("runs", {})
        self.assertEqual(len(runs), 1, "a save record of a run that telemetry logged adds no second run")
        self.assertEqual((runs[0]["splits"], runs[0]["ext"][:5]), ("[100935, 181474]", "save:"))
        self.panel.delete({"table": "runs", "id": ident})
        self.assertEqual(self.panel.store.rows("SELECT run FROM traces"), [])

    def test_save_record_names_run_over_last_stage_in_save(self):
        self.write(fstring("WelesS4HafrenSouthFullForward") + fstring("MiniCooperS1275") + b"\0" * 9
                   + record("WelesS4HafrenSouthFullForward", "MiniCooperS1275", [97.175, 180.696, 254.423], self.start)
                   + b"\0" * 9 + fstring("WelesS3HafrenNorthFullForward") + fstring("MiniCooperS1275"))
        run = self.panel.row("runs", self.panel.record("acr", self.ended(time_ms=254423)))
        self.assertEqual(self.panel.row("stages", run["stage"])["name"], "Hafren South (full, forward)")

    def test_save_record_corrects_run_named_from_last_stage_in_save(self):
        self.write(fstring("WelesS3HafrenNorthFullForward") + fstring("MiniCooperS1275"))
        ident = self.panel.record("acr", self.ended(time_ms=254423))
        self.assertEqual(self.panel.row("stages", self.panel.row("runs", ident)["stage"])["name"], "Hafren North (full, forward)")
        self.write(record("WelesS4HafrenSouthFullForward", "MiniCooperS1275", [97.175, 180.696, 254.423], self.start)
                   + b"\0" * 9 + fstring("WelesS3HafrenNorthFullForward") + fstring("MiniCooperS1275"))
        self.panel.importer.tick(time.time())
        runs = self.panel.listing("runs", {})
        self.assertEqual((len(runs), runs[0]["id"], runs[0]["source"]), (1, ident, "telemetry"),
                         "a save record of that time joins the telemetry run of another stage")
        self.assertEqual((self.panel.row("stages", runs[0]["stage"])["name"], runs[0]["splits"]),
                         ("Hafren South (full, forward)", "[97175, 180696]"))

    def test_course_names_stage_that_save_does_not(self):
        path = [[m * 5.0, m * 0.2, 90.0, 0.5, 0.0, 0.0, "3", 5000, -968.5 + m * 2.0, 934.9 - m * 3.0] for m in range(1001)]
        south = self.panel.store.insert("stages", {"game": "acr", "name": "Hafren South (full, forward)",
                                                   "code": "WelesS4HafrenSouthFullForward", "who": "t", "created": 1.0})
        car = self.panel.store.insert("cars", {"game": "acr", "name": "Mini Cooper S 1275", "code": "MiniCooperS1275",
                                               "who": "t", "created": 1.0})
        earlier = self.panel.store.insert("runs", {"at": self.start - 86400, "game": "acr", "car": car, "stage": south,
                                                   "time_ms": 229184, "finished": 1, "source": "telemetry", "who": "t", "created": 1.0})
        self.panel.store.insert("traces", {"run": earlier, "data": recorder.pack(path), "metres": 5000.0, "pauses": 0, "stops": 0,
                                           "top_kmh": 120.0})
        self.write(fstring("WelesS3HafrenNorthFullForward") + fstring("MiniCooperS1275"))
        moved = [row[:8] + [row[8] + 12.0, row[9] - 9.0] for row in path]
        run = self.panel.row("runs", self.panel.record("acr", dict(self.ended(time_ms=254423), trace=moved, metres=5114.0)))
        self.assertEqual((run["stage"], run["car"]), (south, car))
        far = [row[:8] + [row[8] + 400.0, row[9]] for row in path]
        other = self.panel.row("runs", self.panel.record("acr", dict(self.ended(time_ms=300000, start=self.start + 4000),
                                                                      trace=far, metres=5114.0)))
        self.assertEqual(self.panel.row("stages", other["stage"])["name"], "Hafren North (full, forward)",
                         "a course that matches no earlier run keeps the save's last stage")
        unfinished = self.panel.row("runs", self.panel.record("acr", dict(self.ended(finished=False, time_ms=200000,
                                                                                      start=self.start + 8000), trace=moved, metres=5114.0)))
        self.assertNotEqual(unfinished["stage"], south, "a run not finished ends where it was left")

    def test_counts_of_telemetry_leave_a_person_s_counts(self):
        run = self.panel.row("runs", self.panel.record("acr", dict(self.ended(), offs=1, spins=0, rolls=1, hits=2)))
        self.assertEqual((run["offs"], run["spins"], run["rolls"], run["hits"]), (1, 0, 1, 2))
        unseen = self.panel.row("runs", self.panel.record("acr", dict(self.ended(time_ms=300000, start=self.start + 4000),
                                                                       offs=None, spins=None, rolls=None)))
        self.assertEqual((unseen["offs"], unseen["spins"], unseen["rolls"]), (None, None, None), "no attitude, no counts")
        typed = self.panel.add_run({"game": "acr", "car": run["car"], "stage": run["stage"],
                                    "time": "5:20.000", "at": str(self.start + 9000), "rolls": 2}, "t")
        joined = self.panel.record("acr", dict(self.ended(time_ms=320000, start=self.start + 9030), offs=1, spins=0, rolls=1))
        self.assertEqual(joined, typed["id"])
        self.assertEqual(self.panel.row("runs", joined)["rolls"], 2, "a person's counts stay")
        bare = self.panel.add_run({"game": "acr", "car": run["car"], "stage": run["stage"],
                                   "time": "5:30.000", "at": str(self.start + 20000)}, "t")
        self.panel.record("acr", dict(self.ended(time_ms=330000, start=self.start + 20030), offs=0, spins=1, rolls=0))
        self.assertEqual(self.panel.row("runs", bare["id"])["spins"], 1, "a run with no counts takes telemetry's")

    def test_aids_of_telemetry_leave_a_person_s_entry(self):
        run = self.panel.row("runs", self.panel.record("acr", dict(self.ended(), abs="on", tcs=None, gears="auto")))
        self.assertEqual((run["abs"], run["tcs"], run["gears"]), ("on", None, "auto"))
        typed = self.panel.add_run({"game": "acr", "car": run["car"], "stage": run["stage"], "time": "5:20.000",
                                    "at": str(self.start + 9000), "tcs": "2", "gears": "paddles"}, "t")
        joined = self.panel.row("runs", self.panel.record("acr", dict(self.ended(time_ms=320000, start=self.start + 9030),
                                                                       abs="on", tcs="on", gears="auto")))
        self.assertEqual((joined["id"], joined["abs"], joined["tcs"], joined["gears"]), (typed["id"], "on", "2", "paddles"),
                         "telemetry fills what a person left empty")

    def test_air_temperature_fills_a_run_that_has_none(self):
        run = self.panel.row("runs", self.panel.record("acr", dict(self.ended(), air_c=10.45)))
        self.assertEqual(run["air_c"], 10.45)
        self.panel.record("acr", dict(self.ended(), air_c=3.0))
        self.assertEqual(self.panel.row("runs", run["id"])["air_c"], 10.45, "a run read again keeps what it has")
        bare = self.panel.record("acr", self.ended(time_ms=330000, start=self.start + 20000))
        self.assertIsNone(self.panel.row("runs", bare)["air_c"])
        self.panel.record("acr", dict(self.ended(time_ms=330000, start=self.start + 20000), air_c=-4.77))
        self.assertEqual(self.panel.row("runs", bare)["air_c"], -4.77, "a capture read back fills it")

    def test_stage_takes_its_length_from_confirmed_runs(self):
        code, car = "WelesS3HafrenNorthCut2Forward", "MiniCooperS1275"
        choice = fstring(code) + fstring(car) + b"\0" * 9
        self.write(choice)
        place = {"names": (None, "Wales Banc Gwyn")}
        ident = self.panel.record("acr", dict(self.ended(), length_m=5424.6, **place))
        stage = self.panel.row("runs", ident)["stage"]
        self.assertIsNone(self.panel.row("stages", stage)["km"], "a stage named by the save's last choice alone gets no length")
        self.assertIsNone(self.panel.stage_metres("acr", "Wales Banc Gwyn"))
        self.write(choice + record(code, car, [100.935, 181.474, 251.257], self.start))
        self.panel.importer.tick(time.time())
        self.assertEqual(self.panel.row("stages", stage)["km"], 5.425)
        self.assertEqual(self.panel.stage_metres("acr", "Wales Banc Gwyn"), 5425.0)
        self.assertIsNone(self.panel.stage_metres("acr", "Wales Ospreys"), "a place with no run")
        self.panel.record("acr", dict(self.ended(time_ms=250000, start=self.start + 4000), length_m=5600.0, **place))
        self.assertEqual(self.panel.row("stages", stage)["km"], 5.425, "a length once there stays")
        left = self.panel.row("runs", self.panel.record("acr", dict(self.ended(finished=False, time_ms=100000,
                                                                                start=self.start + 8000), metres=2100.0, **place)))
        self.assertEqual(left["stage"], stage)
        self.assertIn("after 2.1 km of 5.4 km.", left["note"])

    def test_run_of_telemetry_measures_a_stage_that_the_save_named_first(self):
        self.write(record("WelesS3HafrenNorthCut2Forward", "MiniCooperS1275", [100.935, 181.474, 251.257], self.start))
        self.panel.importer.tick(time.time())
        run = self.panel.row("runs", self.panel.record("acr", dict(self.ended(), length_m=5424.6, names=(None, "Wales Banc Gwyn"))))
        self.assertEqual((run["source"], self.panel.row("stages", run["stage"])["km"]), ("save", 5.425))
        other = self.panel.store.insert("stages", {"game": "acr", "name": "Hafren North (cut 2, reverse)", "km": 5.4,
                                                   "who": "t", "created": 1.0})
        self.assertEqual(self.panel.stage_metres("acr", "Wales Banc Gwyn"), 5425.0)
        self.panel.store.insert("runs", {"at": self.start + 9000, "game": "acr", "car": run["car"], "stage": other, "time_ms": 260000,
                                         "finished": 1, "place": "Wales Banc Gwyn", "who": "t", "created": 1.0})
        self.assertIsNone(self.panel.stage_metres("acr", "Wales Banc Gwyn"), "a place that confirmed runs put on two stages")

    def test_capture_read_back_gives_length_to_a_run_that_has_none(self):
        run = self.panel.record("acr", self.ended())
        self.panel.record("acr", dict(self.ended(), length_m=5424.6), "acr-1.pncap.gz")
        self.assertEqual(self.panel.row("runs", run)["length_m"], 5424.6)
        self.panel.record("acr", dict(self.ended(), length_m=5000.0), "acr-1.pncap.gz")
        self.assertEqual(self.panel.row("runs", run)["length_m"], 5424.6, "a length once there stays")

    def test_trace_joins_run_from_save(self):
        self.write(record("WelesS3HafrenNorthCut2Forward", "MiniCooperS1275", [100.935, 181.474, 251.257], self.start))
        self.panel.importer.tick(time.time())
        ident = self.panel.record("acr", self.ended())
        runs = self.panel.listing("runs", {})
        self.assertEqual((len(runs), runs[0]["id"], runs[0]["source"]), (1, ident, "save"))
        self.assertEqual(self.panel.trace(ident)["metres"], 5376.0)

    def test_incident_marks_kept_with_trace_and_costed(self):
        clean = self.panel.record("acr", dict(self.ended(time_ms=75000), trace=straight(), incidents=[]))
        later = dict(self.ended(time_ms=85000, start=self.start + 900), trace=straight(True))
        slow = self.panel.record("acr", dict(later, incidents=None))
        self.assertIsNone(self.panel.trace(slow)["incidents"], "no marks, no costs")
        self.panel.record("acr", dict(later, incidents=[[35.0, "off", 500.0]]), "acr-2.pncap.gz")
        lost = self.panel.trace(slow)["incidents"]
        self.assertEqual((lost["against"]["id"], lost["seconds"], lost["items"][0]["kinds"]), (clean, 10.0, ["off"]),
                         "a capture read back marks a run that had none, costed against the faster run")
        self.panel.record("acr", dict(later, incidents=[[20.0, "spin", 300.0]]), "acr-2.pncap.gz")
        self.assertEqual(self.panel.trace(slow)["incidents"]["items"][0]["kinds"], ["off"], "marks once kept stay")
        traced = self.panel.state()["traced"]
        self.assertEqual((traced[slow]["lost_s"], "lost_s" in traced[clean]), (10.0, False))
        self.panel.store.write("UPDATE traces SET incidents = ? WHERE run = ?", (json.dumps([[35.0, "roll", 500.0]]), slow))
        self.assertEqual(self.panel.trace(slow)["incidents"]["items"][0]["kinds"], ["roll"], "marks counted again are costed again")
        self.assertIsNone(self.panel.trace(clean)["incidents"], "watched with none marked")
        again = pace_notes.Panel(self.panel.config, self.panel.store)
        self.assertEqual(again.state()["traced"][slow]["lost_s"], 10.0)
        self.assertEqual(len(again.traced), 0, "a service started again reads costs kept with the trace, and unpacks no trace")

    def test_stopped_wheels_kept_with_trace_and_shown_over_all_runs(self):
        first = self.panel.record("acr", dict(self.ended(time_ms=75000), trace=straight()))
        self.assertIsNone(self.panel.trace(first)["wheels"], "no wheel speeds, no answer")
        self.panel.record("acr", dict(self.ended(time_ms=75000), trace=straight(), wheels=[[35.0, "rear left", 700.0, 1400.0]]), "acr-1.pncap.gz")
        self.assertEqual(self.panel.trace(first)["wheels"], [{"wheel": "rear left", "clock": 35.0, "metres": 700.0, "to": 1400.0}])
        self.panel.record("acr", dict(self.ended(time_ms=75000), trace=straight(), wheels=[]), "acr-1.pncap.gz")
        self.assertEqual(len(self.panel.trace(first)["wheels"]), 1, "marks once kept stay")
        run = self.panel.row("runs", first)
        heat = self.panel.heat({"stage": run["stage"], "car": run["car"]})
        self.assertEqual([(mark["run"], mark["wheel"]) for mark in heat["wheels"]], [(first, "rear left")])
        self.assertAlmostEqual(heat["wheels"][0]["metres"], 700.0, delta=10.0)

    def test_flat_tyres_fill_a_trace_that_has_none(self):
        first = self.panel.record("acr", dict(self.ended(time_ms=75000), trace=straight(), wheels=[]))
        self.assertIsNone(self.panel.trace(first)["flats"])
        self.panel.record("acr", dict(self.ended(time_ms=75000), trace=straight(), wheels=[], flats=[[35.0, "front right", 700.0, 1400.0]]),
                          "acr-1.pncap.gz")
        self.assertEqual(self.panel.trace(first)["flats"], [{"wheel": "front right", "clock": 35.0, "metres": 700.0, "to": 1400.0}])
        self.panel.record("acr", dict(self.ended(time_ms=74000, start=self.start + 900), trace=straight()))
        run = self.panel.row("runs", first)
        heat = self.panel.heat({"stage": run["stage"], "car": run["car"]})
        self.assertEqual(([(mark["run"], mark["wheel"]) for mark in heat["flats"]], heat["wheels"]), ([(first, "front right")], []))

    def test_old_traces_thinned_but_best_and_incidents_kept(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.panel.paths["database"] = os.path.join(folder.name, "pace-notes.db")
        made = []
        for n, (time_ms, marks) in enumerate(((75000, []), (80000, []), (85000, [[35.0, "off", 500.0]]), (90000, []))):
            made.append(self.panel.record("acr", dict(self.ended(time_ms=time_ms, start=self.start - 90 * 86400 + 900 * n),
                                                      trace=straight(), incidents=marks)))
        recent = self.panel.record("acr", dict(self.ended(time_ms=95000, start=self.start + 9000), trace=straight()))
        figures = self.panel.trace(made[1])["median_throttle"]
        dry = self.panel.set_ageing({"trace_days": 30, "dry": True})
        self.assertEqual(dry["now"]["traces"]["traces"], 2, "two old runs: not the best, not the one with an off")
        self.assertEqual(len(self.panel.trace(made[1])["rows"]), 301, "a dry run thins nothing")
        done = self.panel.set_ageing({"trace_days": 30, "trace_step": 100})
        self.assertEqual((done["done"]["traces"]["traces"], done["traces"]["thinned"], done["ageing"]["trace_days"]), (2, 2, 30))
        thin = self.panel.trace(made[1])
        self.assertEqual((len(thin["rows"]), thin["step"], thin["median_throttle"]), (16, 100, figures), "figures of the whole trace stay")
        self.assertEqual([len(self.panel.trace(run)["rows"]) for run in (made[0], made[2], recent)], [301, 301, 301])
        self.assertEqual(self.panel.set_ageing({"keep_best": False, "keep_incidents": False})["done"]["traces"]["traces"], 2)
        self.assertEqual(self.panel.age_now()["traces"], 0, "nothing left to thin")
        for body in ({"trace_days": 0}, {"trace_step": 50}, {"keep_best": "yes"}, {"capture_days": "soon"}):
            self.assertEqual(self._problem(self.panel.set_ageing, body).status, 400)

    def test_traces_held_in_memory_are_few(self):
        held, pace_notes.TRACES_HELD = pace_notes.TRACES_HELD, 2
        self.addCleanup(setattr, pace_notes, "TRACES_HELD", held)
        runs = [self.panel.record("acr", dict(self.ended(time_ms=75000 + n, start=self.start + 900 * n), trace=straight())) for n in range(3)]
        for run in runs + runs[:1]:
            self.assertEqual(len(self.panel.trace_of(run)[0]), 301)
        self.assertEqual(list(self.panel.traced), [runs[2], runs[0]], "the latest read stay, the oldest goes")

    def test_splits_from_telemetry_kept(self):
        listed = {"length": 7777.0, "max_rpm": 7000.0, "idle_rpm": 800.0, "gears": 4, "start_z": 1.0}
        ended = dict(self.ended(time_ms=300000, start=self.start - 9000), penalty_ms=0, shown_ms=300000, signature=listed)
        run = self.panel.record("dr2", dict(ended, splits_ms=[]))
        self.assertIsNone(self.panel.row("runs", run)["splits"])
        self.assertEqual(self.panel.record("dr2", dict(ended, splits_ms=[40000, 80000])), run, "the same run read back")
        self.assertEqual(json.loads(self.panel.row("runs", run)["splits"]), [40000, 80000], "fills splits it had none of")
        self.panel.record("dr2", dict(ended, splits_ms=[1, 2]))
        self.assertEqual(json.loads(self.panel.row("runs", run)["splits"]), [40000, 80000], "and keeps splits it has")
        other = self.panel.record("dr2", dict(ended, start=self.start - 5000, splits_ms=[41000, 82000]))
        self.assertEqual(json.loads(self.panel.row("runs", other)["splits"]), [41000, 82000])

    def test_telemetry_run_names_active_step(self):
        step = self.panel.add_plan({"title": "Clean runs", "game": "acr", "status": "active"}, "test")
        self.assertEqual(self.panel.row("runs", self.panel.record("acr", self.ended()))["step"], step["id"])
        old = self.panel.record("acr", self.ended(start=self.start + 9000), "acr-1.pncap.gz")
        self.assertIsNone(self.panel.row("runs", old)["step"], "a run read back from a capture was driven before")

    def test_read_back_takes_a_penalty_out_of_driven_time(self):
        late = [[row[0], row[1] + 30.0] + row[2:] for row in straight()]
        sign = {"length": 7777.0, "max_rpm": 7330.38, "idle_rpm": 837.76, "gears": 4, "start_z": 1.0}
        counted = dict(self.ended(time_ms=105000), penalty_ms=0, shown_ms=105000, signature=sign, trace=late, splits_ms=[70000])
        run = self.panel.record("dr2", counted)
        other = self.panel.record("dr2", dict(counted, time_ms=99000, shown_ms=99000, start=self.start + 900))
        right = dict(counted, time_ms=75000, penalty_ms=30000, trace=straight(), splits_ms=[40000])
        for _ in range(2):
            self.assertEqual(self.panel.record("dr2", right, "dr2-1.pncap.gz"), run)
        row = self.panel.row("runs", run)
        self.assertEqual((row["time_ms"], row["penalty_ms"], row["splits"]), (75000, 30000, "[40000]"))
        self.assertEqual(row["note"], "Penalty of 30.0 s. The game shows 1:45.000.")
        self.assertEqual(self.panel.trace(run)["rows"][0][1], straight()[0][1], "its trace has no such step")
        self.assertEqual((self.panel.row("runs", other)["time_ms"], len(self.panel.listing("runs", {}))), (99000, 2))

    def test_laps_of_almost_one_time_are_each_kept(self):
        first = self.panel.record("acr", dict(self.ended(time_ms=58705), lap=1))
        second = self.panel.record("acr", dict(self.ended(time_ms=58706, start=self.start + 57 + 59), lap=2))
        self.assertNotEqual(first, second, "a lap a minute later is no second reading of the first")
        self.assertEqual([self.panel.row("runs", run)["note"] for run in (first, second)], ["Lap 1.", "Lap 2."])
        self.assertEqual(self.panel.record("acr", dict(self.ended(time_ms=58705), lap=1), "acr-1.pncap.gz"), first,
                         "a lap read back from its capture is the same run")

    def test_left_stage(self):
        self.assertIsNone(self.panel.record("acr", self.ended(finished=False, time_ms=12000)), "a short try is not kept")
        calm = dict(self.ended(finished=False, time_ms=12000), offs=0, spins=0, rolls=0, incidents=[])
        self.assertIsNone(self.panel.record("acr", calm), "nor one that telemetry watched and found calm")
        crashed = dict(self.ended(finished=False, time_ms=24230, start=self.start - 600), offs=1, spins=0, rolls=1,
                       incidents=[[16.498, "roll", 610.0], [21.816, "off", 640.0]])
        short = self.panel.row("runs", self.panel.record("acr", crashed))
        self.assertEqual((short["finished"], short["offs"], short["rolls"]), (0, 1, 1), "a short try that ended in a crash is kept")
        self.assertIn("Left the stage at 0:24.230", short["note"])
        bumped = dict(self.ended(finished=False, time_ms=9000, start=self.start - 1200), offs=0, spins=0, rolls=0, hits=1)
        self.assertEqual(self.panel.row("runs", self.panel.record("acr", bumped))["hits"], 1, "and one with a hit")
        ident = self.panel.record("acr", self.ended(finished=False, time_ms=134017))
        run = self.panel.row("runs", ident)
        self.assertEqual((run["finished"], run["time_ms"]), (0, None))
        self.assertIn("Left the stage at 2:14.017 after 5.4 km", run["note"])

    def test_read_back_from_capture(self):
        left = self.panel.record("acr", self.ended(finished=False, time_ms=134017))
        again = self.panel.record("acr", self.ended(finished=False, time_ms=134017), "acr-1.pncap.gz")
        self.assertEqual((again, len(self.panel.listing("runs", {}))), (left, 1), "a run left early is not added twice")
        new = self.panel.row("runs", self.panel.record("acr", self.ended(start=self.start + 9000), "acr-1.pncap.gz"))
        self.assertEqual((self.panel.row("stages", new["stage"])["name"], self.panel.row("cars", new["car"])["name"]),
                         ("Unknown stage", "Unknown car"), "a save's choice now says nothing about an older capture")
        self.assertEqual(new["note"], "Read back from capture acr-1.pncap.gz.")

    def test_unknown_when_no_choice(self):
        os.remove(self.save)
        run = self.panel.row("runs", self.panel.record("acr", self.ended()))
        self.assertEqual(self.panel.row("stages", run["stage"])["name"], "Unknown stage")
        self.assertEqual(self.panel.row("cars", run["car"])["name"], "Unknown car")
        self.assertEqual(pace_notes.Problem, type(self._problem(self.panel.trace, 999)))

    def test_names_from_telemetry_when_no_save(self):
        os.remove(self.save)
        wales = self.panel.store.insert("stages", {"game": "acr", "name": "Cwmbiga - Afon Biga", "location": "Wales",
                                                   "who": "t", "created": 1.0})
        named = dict(self.ended(), names=("Mini Cooper S 1275", "Wales Banc Gwyn"))
        run = self.panel.row("runs", self.panel.record("acr", named))
        car, stage = self.panel.row("cars", run["car"]), self.panel.row("stages", run["stage"])
        self.assertEqual((car["name"], stage["name"], stage["location"]),
                         ("Mini Cooper S 1275", "Unknown stage at Wales Banc Gwyn", "Wales"))
        self.panel.rename("stages", stage["id"], {"name": "Hafren North (cut 2, forward)"})
        again = self.panel.row("runs", self.panel.record("acr", dict(named, start=self.start + 9000)))
        self.assertEqual((again["car"], again["stage"]), (car["id"], stage["id"]), "a renamed place keeps its runs")
        elsewhere = self.panel.row("runs", self.panel.record("acr", dict(named, start=self.start + 18000,
                                                                          names=("mini cooper s 1275", None))))
        self.assertEqual(elsewhere["car"], car["id"], "case and spaces do not matter")
        self.assertEqual(self.panel.row("stages", elsewhere["stage"])["name"], "Unknown stage")
        self.assertNotEqual(stage["id"], wales)

    def test_telemetry_car_over_save_choice(self):
        mini = self.panel.store.insert("cars", {"game": "acr", "name": "Mini", "code": "MiniCooperS1275", "who": "t", "created": 1.0})
        same = self.panel.row("runs", self.panel.record("acr", dict(self.ended(), names=("Mini Cooper S 1275", "Wales Banc Gwyn"))))
        self.assertEqual(same["car"], mini, "a car the save names keeps the name a person gave it")
        other = self.panel.row("runs", self.panel.record("acr", dict(self.ended(start=self.start + 9000),
                                                                      names=("Fiat 131 Abarth", "Wales Banc Gwyn"))))
        self.assertEqual(self.panel.row("cars", other["car"])["name"], "Fiat 131 Abarth", "telemetry knows the car driven")
        self.assertEqual(self.panel.row("stages", other["stage"])["name"], "Hafren North (cut 2, forward)")

    def test_capture_read_back_takes_its_names(self):
        new = self.panel.row("runs", self.panel.record("acr", dict(self.ended(), names=("Alpine A110", "Wales Ospreys")),
                                                       "acr-1.pncap.gz"))
        self.assertEqual((self.panel.row("cars", new["car"])["name"], self.panel.row("stages", new["stage"])["name"]),
                         ("Alpine A110", "Unknown stage at Wales Ospreys"))

    def stage_row(self, name):
        return self.panel.store.insert("stages", {"game": "acr", "name": name, "location": "Wales", "who": "t", "created": 1.0})

    def confirmed(self, stage, place, who="telemetry", ext="save:x", trace=None, at=None):
        car = self.panel.car_named("acr", "Mini Cooper S 1275")
        run = self.panel.store.insert("runs", {"at": at or self.start - 86400, "game": "acr", "car": car, "stage": stage,
                                               "time_ms": 229184, "finished": 1, "source": "telemetry", "ext": ext,
                                               "place": place, "who": who, "created": 1.0})
        if trace:
            self.panel.store.insert("traces", {"run": run, "data": recorder.pack(trace), "metres": 5000.0, "pauses": 0,
                                               "stops": 0, "top_kmh": 120.0})
        return run

    def stage_of(self, ended):
        return self.panel.row("runs", self.panel.record("acr", ended))["stage"]

    def test_confirmed_place_names_run_left_early(self):
        south = self.stage_row("Hafren South (full, forward)")
        self.confirmed(south, "Wales Afon Bidno")
        left = dict(self.ended(finished=False, time_ms=134017), names=("Mini Cooper S 1275", "Wales Afon Bidno"))
        self.assertEqual(self.stage_of(left), south, "the place names the stage the save's last choice does not")
        self.assertEqual(self.panel.row("runs", 2)["place"], "Wales Afon Bidno")

    def test_unconfirmed_place_is_no_evidence(self):
        south = self.stage_row("Hafren South (full, forward)")
        self.confirmed(south, "Wales Afon Bidno", ext=None)
        left = dict(self.ended(finished=False, time_ms=134017), names=("Mini Cooper S 1275", "Wales Afon Bidno"))
        self.assertEqual(self.panel.row("stages", self.stage_of(left))["name"], "Hafren North (cut 2, forward)")
        typed = self.stage_row("Hafren Forest")
        self.confirmed(typed, "Wales Hafren Forest", who="agent:t", ext=None)
        by_hand = dict(self.ended(finished=False, time_ms=134017, start=self.start + 9000),
                       names=("Mini Cooper S 1275", "Wales Hafren Forest"))
        self.assertEqual(self.stage_of(by_hand), typed, "a run a person entered counts")

    def test_save_choice_confirmed_elsewhere_is_passed_over(self):
        north = self.panel.importer.selection("acr")[1]
        self.confirmed(north, "Wales Banc Gwyn")
        here = dict(self.ended(finished=False, time_ms=134017), names=("Mini Cooper S 1275", "Wales Banc Gwyn"))
        self.assertEqual(self.stage_of(here), north)
        there = dict(self.ended(finished=False, time_ms=134017, start=self.start + 9000),
                     names=("Mini Cooper S 1275", "Wales Ospreys"))
        self.assertEqual(self.panel.row("stages", self.stage_of(there))["name"], "Unknown stage at Wales Ospreys")
        unnamed = dict(self.ended(finished=False, time_ms=134017, start=self.start + 18000), names=("Mini Cooper S 1275", None))
        self.assertEqual(self.stage_of(unnamed), north, "a run with no place keeps the save's last choice")

    def test_placeholder_runs_move_once_their_place_is_confirmed(self):
        left = dict(self.ended(finished=False, time_ms=134017), names=("Mini Cooper S 1275", "Wales Fedw Fain"))
        north = self.panel.importer.selection("acr")[1]
        self.confirmed(north, "Wales Banc Gwyn")
        early = self.panel.row("runs", self.panel.record("acr", left))
        placeholder = early["stage"]
        self.assertEqual(self.panel.row("stages", placeholder)["name"], "Unknown stage at Wales Fedw Fain")
        self.panel.add_note({"game": "acr", "kind": "note", "text": "Tight left at the bridge", "stage": placeholder}, "t")
        reverse = self.stage_row("Hafren North (cut 1, reverse)")
        self.confirmed(reverse, "Wales Fedw Fain", at=self.start + 60)
        self.panel.record("acr", dict(self.ended(start=self.start + 9000), names=("Mini Cooper S 1275", "Wales Banc Gwyn")))
        self.assertEqual(self.panel.row("runs", early["id"])["stage"], reverse, "the run left early joins the confirmed stage")
        self.assertEqual([note["stage"] for note in self.panel.listing("notes", {})], [reverse])
        self.assertIsNone(self.panel.store.one("SELECT id FROM stages WHERE id = ?", (placeholder,)), "and the empty placeholder goes")

    def test_renamed_or_shared_placeholder_stays(self):
        north = self.panel.importer.selection("acr")[1]
        self.confirmed(north, "Wales Banc Gwyn")
        named = self.panel.row("runs", self.panel.record("acr", dict(self.ended(finished=False, time_ms=134017),
                                                                      names=("Mini Cooper S 1275", "Wales Ospreys"))))
        self.panel.rename("stages", named["stage"], {"name": "Ospreys my way"})
        shared = self.panel.row("runs", self.panel.record("acr", dict(self.ended(finished=False, time_ms=134017, start=self.start + 9000),
                                                                       names=("Mini Cooper S 1275", "Wales Shared"))))
        self.confirmed(self.stage_row("Ospreys stage"), "Wales Ospreys", at=self.start + 60)
        for name in ("Shared one", "Shared two"):
            self.confirmed(self.stage_row(name), "Wales Shared", at=self.start + 120)
        self.assertEqual(self.panel.settle_places("acr"), [])
        self.assertEqual(self.panel.row("runs", named["id"])["stage"], named["stage"], "a name a person gave stays")
        self.assertEqual(self.panel.row("runs", shared["id"])["stage"], shared["stage"], "a place on two stages names neither")

    def test_shared_place_narrowed_by_course(self):
        path = [[m * 5.0, m * 0.2, 90.0, 0.5, 0.0, 0.0, "3", 5000, -968.5 + m * 2.0, 934.9 - m * 3.0] for m in range(1001)]
        first, second, third = (self.stage_row(name) for name in ("Stage one", "Stage two", "Stage three"))
        self.confirmed(first, "Wales Shared", trace=path)
        self.confirmed(third, "Wales Other", trace=path, at=self.start - 80000)
        self.confirmed(second, "Wales Shared", at=self.start - 70000)
        driven = dict(self.ended(time_ms=300000), trace=path, metres=5000.0, names=("Mini Cooper S 1275", "Wales Shared"))
        self.assertEqual(self.stage_of(driven), first, "course gives two stages and the place one of them")

    def test_read_back_fills_place_once(self):
        run = self.panel.record("acr", self.ended())
        self.panel.record("acr", dict(self.ended(), names=("Mini Cooper S 1275", "Wales Banc Gwyn")), "acr-1.pncap.gz")
        self.panel.record("acr", dict(self.ended(), names=("Mini Cooper S 1275", "Wales Ospreys")), "acr-1.pncap.gz")
        self.assertEqual((len(self.panel.listing("runs", {})), self.panel.row("runs", run)["place"]), (1, "Wales Banc Gwyn"))

    def test_car_that_telemetry_and_save_name_differently_is_one_car(self):
        stage, heard = "WelesS3HafrenNorthCut2Forward", "FIAT Abarth 124 Rally"
        event = self.panel.record("acr", dict(self.ended(time_ms=300000, start=self.start - 9000), names=(heard, "Wales Banc Gwyn")))
        extra = self.panel.row("runs", event)["car"]
        self.assertEqual(self.panel.row("cars", extra)["name"], heard, "no save record has joined a run of that name yet")
        car = self.panel.add_car({"game": "acr", "name": "Fiat 124 Abarth", "drive": "rwd"}, "t")["id"]
        change = self.panel.add_change({"kind": "setup", "game": "acr", "car": extra, "area": "Preload", "now": "104 Nm"}, "t")["id"]
        for owner in (car, extra):
            self.panel.add_setup({"game": "acr", "car": owner, "name": "Tarmac"}, "t")
        run = self.panel.record("acr", dict(self.ended(), names=(heard, "Wales Banc Gwyn")))
        self.write(record(stage, "Fiat124Abarth", [100.935, 181.474, 251.257], self.start))
        self.panel.importer.tick(time.time())
        self.assertEqual([self.panel.row("runs", ident)["car"] for ident in (event, run)], [car, car])
        self.assertEqual(self.panel.row("changes", change)["car"], car)
        self.assertEqual(sorted((row["car"], row["name"]) for row in self.panel.listing("setups", {})),
                         [(car, "Tarmac"), (car, "Tarmac [%s]" % heard)])
        self.assertIsNone(self.panel.store.one("SELECT id FROM cars WHERE id = ?", (extra,)), "the second row goes")
        self.assertEqual(self.panel.row("cars", car)["name"], "Fiat 124 Abarth")
        later = self.panel.record("acr", dict(self.ended(finished=False, time_ms=60000, start=self.start + 9000), names=(heard, None)))
        self.assertEqual(self.panel.row("runs", later)["car"], car, "a later run under that name joins the car at once")

    def test_capture_read_back_joins_cars_logged_before(self):
        car = self.panel.add_car({"game": "acr", "name": "Fiat 124 Abarth"}, "t")["id"]
        extra = self.panel.store.insert("cars", {"game": "acr", "name": "FIAT Abarth 124 Rally", "who": "telemetry", "created": 1.0})
        self.write(record("WelesS3HafrenNorthCut2Forward", "Fiat124Abarth", [100.935, 181.474, 251.257], self.start))
        self.panel.importer.tick(time.time())
        event = self.panel.store.insert("runs", {"at": self.start + 9000, "game": "acr", "car": extra, "stage": self.stage_row("Event"),
                                                 "time_ms": 300000, "finished": 1, "source": "telemetry", "who": "telemetry", "created": 1.0})
        self.panel.record("acr", dict(self.ended(), names=("FIAT Abarth 124 Rally", None)), "acr-1.pncap.gz")
        self.assertEqual(self.panel.row("runs", event)["car"], car)

    def test_renamed_or_shared_car_stays(self):
        mine = self.panel.row("runs", self.panel.record("acr", dict(self.ended(finished=False, time_ms=134017),
                                                                     names=("Alpine A110", None))))["car"]
        self.panel.rename("cars", mine, {"name": "Blue one"})
        again = self.panel.record("acr", dict(self.ended(finished=False, time_ms=134017, start=self.start + 9000),
                                              names=("Alpine A110", None)))
        self.assertEqual(self.panel.row("runs", again)["car"], mine, "a renamed car keeps later runs of its telemetry name")
        shared = self.panel.row("runs", self.panel.record("acr", dict(self.ended(finished=False, time_ms=134017, start=self.start + 18000),
                                                                       names=("Impreza", None))))["car"]
        for number, name in enumerate(("Impreza S3", "Impreza S5")):
            self.panel.store.insert("runs", {"at": self.start - 86400 * (number + 1), "game": "acr", "time_ms": 229184, "finished": 1,
                                             "car": self.panel.add_car({"game": "acr", "name": name}, "t")["id"],
                                             "stage": self.stage_row(name), "source": "telemetry", "ext": "save:%d" % number,
                                             "heard": "Impreza", "who": "telemetry", "created": 1.0})
        self.assertEqual(self.panel.settle_cars("acr"), [], "a name that save records put on two cars joins neither")
        self.assertEqual(self.panel.car_named("acr", "Impreza"), shared)

    def _problem(self, call, *args):
        try:
            call(*args)
        except pace_notes.Problem as problem:
            return problem


if __name__ == "__main__":
    unittest.main()
