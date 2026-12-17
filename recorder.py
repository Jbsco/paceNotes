"""Follows a game's stage clock through start, pauses and finish, and keeps a trace of each run."""
import json
import math
import zlib

HOLD_S = 1.5
SAMPLE_M = 5.0
STOP_KMH = 3.0
STOP_S = 3.0


class Follower:
    """One game's stage clock, fed with decoded readings. Each call returns a finished or abandoned run, or None."""

    def __init__(self):
        self.run = None
        self.done = False

    def begin(self, now, reading):
        clock = reading["stage_time"]
        self.done = False
        self.run = {"start": now - clock, "clock": clock, "changed": now, "alive_since": now, "paused": False,
                    "pauses": 0, "paused_s": 0.0, "stops": 0, "stopped_since": None, "top_kmh": 0.0,
                    "origin": reading.get("distance"), "origin_xyz": reading.get("position"),
                    "metres": 0.0, "last_xyz": reading.get("position"), "trace": [], "next_m": 0.0}

    def close(self, finished):
        run, self.run = self.run, None
        self.done = finished
        length = run["metres"]
        return {"finished": finished, "start": run["start"], "time_ms": int(round(run["clock"] * 1000)),
                "metres": length, "pauses": run["pauses"], "stops": run["stops"], "top_kmh": run["top_kmh"],
                "trace": run["trace"]}

    def feed(self, now, reading):
        clock = reading.get("stage_time")
        run = self.run
        if run is None:
            if clock is None or clock <= 0:
                self.done = False
            elif not self.done or clock < 1.0:
                self.begin(now, reading)
            return None
        if clock is None:
            return self.close(False)
        if clock < run["clock"] - 1.0:
            ended = self.close(False)
            self.begin(now, reading)
            return ended
        alive = reading["rpm"] > 0
        if not alive:
            run["alive_since"] = None
        elif run["alive_since"] is None:
            run["alive_since"] = now
        if clock != run["clock"]:
            if run["paused"]:
                run["paused_s"] += now - run["changed"]
            run["clock"], run["changed"], run["paused"] = clock, now, False
            self.sample(now, reading)
            return None
        held = now - run["changed"]
        if held >= HOLD_S:
            if alive and run["alive_since"] is not None and run["alive_since"] <= run["changed"] + 0.2:
                return self.close(True)
            if not alive and not run["paused"]:
                run["paused"] = True
                run["pauses"] += 1
        return None

    def sample(self, now, reading):
        run = self.run
        speed = reading["speed_kmh"]
        run["top_kmh"] = max(run["top_kmh"], speed)
        position = reading.get("position")
        if position and run["last_xyz"]:
            step = math.dist(position, run["last_xyz"])
            if step < 50.0:
                run["metres"] += step
        elif reading.get("distance") is not None and run["origin"] is not None:
            run["metres"] = max(run["metres"], reading["distance"] - run["origin"])
        run["last_xyz"] = position
        if speed < STOP_KMH:
            if run["stopped_since"] is None:
                run["stopped_since"] = now
            elif run["stopped_since"] is not True and now - run["stopped_since"] >= STOP_S and run["clock"] > 5.0:
                run["stops"] += 1
                run["stopped_since"] = True
        else:
            run["stopped_since"] = None
        if run["metres"] >= run["next_m"]:
            run["next_m"] = run["metres"] + SAMPLE_M
            run["trace"].append([round(run["metres"], 1), round(run["clock"], 3), round(speed, 1),
                                 round(reading["throttle"], 3), round(reading["brake"], 3),
                                 round(reading["steer"], 3), reading["gear"], int(reading["rpm"])]
                                + ([round(position[0], 1), round(position[2], 1)] if position else []))


def pack(trace):
    """A trace as compressed bytes for one database field."""
    return zlib.compress(json.dumps(trace, separators=(",", ":")).encode("ascii"), 6)


def unpack(blob):
    return json.loads(zlib.decompress(blob).decode("ascii"))
