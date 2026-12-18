"""Saves damaged in many ways. A reader may find less in a damaged save, and never what its sound save does not hold."""
import os
import random
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import imports  # noqa: E402
from test_imports import fstring, record  # noqa: E402
from test_weekend import FIELD, weekend  # noqa: E402

LIMIT_MS = 36000 * 1000
ODD = [float("nan"), float("inf"), float("-inf"), -1.0, 0.0, 1e30, 3.5e9, 1e-30]


def sound():
    """A made-up save: weekend settings and standings, a chosen stage and car, then records under their keys."""
    when = 1797400000.0
    return (bytes(range(256)) + weekend(FIELD) + fstring("DefaultTimeAttack")
            + fstring("WelesS4HafrenSouthFullForward") + fstring("MiniCooperS1275") + b"\0" * 24
            + fstring("DefaultFreePractice") + struct.pack("<i", 3)
            + record("WelesS3HafrenNorthFullForward", "Fiat131Abarth", [176.333, 448.994, 786.646], when)
            + record("AlsaceS2MunsterFullReverse", "MiniCooperS1275", [83.141, 223.209, 477.667], when + 900)
            + record("GreeceS4LoutrakiFullForward", "MiniCooperS1275", [142.164, 542.948], when + 1800)
            + record("AlsaceS2MunsterShort1Forward", "MiniCooperS1275", [113.065, 305.0], when + 2700, event="FWD_Event_0")
            + fstring("DefaultRally") + struct.pack("<i", 1)
            + record("WelesS3HafrenNorthFullForward", "MiniCooperS1275", [126.824, 281.913, 522.566], when + 3600)
            + fstring("LanciaRally037Evo2") + b"\0" * 8)


def damaged(blob, rng):
    """One damaged copy, and whether bytes were only added, removed or cut off, with no sound piece moved or changed."""
    data, kind = bytearray(blob), rng.randrange(7)
    at = rng.randrange(len(data))
    if kind == 0:
        data[at:at] = bytes(rng.randrange(256) for _ in range(rng.choice((1, 2, 4, 8, 16))))
    elif kind == 1:
        del data[at:at + rng.choice((1, 2, 4, 8, 16))]
    elif kind == 2:
        del data[at:]
    elif kind == 3:
        other = rng.randrange(len(data))
        data[at:at] = data[other:other + rng.choice((12, 40, 160))]
    elif kind == 4:
        for k in range(rng.choice((1, 4, 16, 64))):
            if at + k < len(data):
                data[at + k] = rng.randrange(256)
    elif kind == 5:
        data[at:at + 4] = struct.pack("<f", rng.choice(ODD))
    else:
        data[at:at + 4] = struct.pack("<i", rng.choice((-1, 0, 1, 65, 1000, 2 ** 31 - 1)))
    return bytes(data), kind < 3


def key(found):
    return found["stage"], found["car"], found["time_ms"], tuple(found["splits_ms"])


class Damage(unittest.TestCase):
    def check_times(self, time_ms, splits_ms, where):
        self.assertTrue(0 < time_ms < LIMIT_MS, where)
        self.assertEqual(splits_ms, sorted(splits_ms), where)
        self.assertTrue(all(0 < split < time_ms for split in splits_ms), where)

    def test_readers_hold_up(self):
        blob, rng = sound(), random.Random(2026)
        records = {key(found) for found in imports.acr_records(blob)}
        standings = imports.acr_weekend(blob)
        mine = {(stage["time_ms"], stage["penalty_ms"]) for driver in standings["drivers"] for stage in driver["stages"]}
        self.assertEqual((len(records), len(standings["drivers"]), imports.acr_selection(blob)),
                         (5, 3, ("WelesS4HafrenSouthFullForward", "MiniCooperS1275")), "the sound save reads in full")
        for trial in range(1500):
            data, layout_only = damaged(blob, rng)
            where = "trial %d" % trial
            found, weekend_found, chosen = imports.acr_records(data), imports.acr_weekend(data), imports.acr_selection(data)
            for one in found:
                self.assertTrue(imports.STAGE_ID.fullmatch(one["stage"]), where)
                self.check_times(one["time_ms"], one["splits_ms"], where)
                self.assertTrue(1577836800 <= one["at"] <= 4102444800, where)
                if layout_only:
                    self.assertIn(key(one), records, where)
            for driver in (weekend_found or {"drivers": []})["drivers"]:
                for stage in driver["stages"]:
                    self.check_times(stage["time_ms"], stage["splits_ms"], where)
                    self.assertTrue(0 <= stage["penalty_ms"] < LIMIT_MS, where)
                    if layout_only:
                        self.assertIn((stage["time_ms"], stage["penalty_ms"]), mine, where)
            if chosen:
                self.assertTrue(imports.STAGE_ID.fullmatch(chosen[0]), where)
                self.assertRegex(chosen[1], r"^[A-Za-z0-9_]+$", where)


if __name__ == "__main__":
    unittest.main()
