"""Follows a game's stage clock through start, pauses and finish, and keeps a trace of each run."""
import bisect
import json
import math
import zlib

HOLD_S = 1.5
SAMPLE_M = 5.0
STOP_KMH = 3.0
STOP_S = 3.0
SECTION_M = 500.0
STRETCH_M = 100.0
LAP_KMH = 20.0
ROLL_DEG, UPRIGHT_DEG = 70.0, 30.0
SPIN_DEG, SPUN_DEG, SPIN_KMH = 90.0, 45.0, 30.0
RECOVERY_M, RECOVERY_KMH, APART_S = 10.0, 5.0, 3.0
RESET_KMH, RESET_M, RESET_DEG, RESET_S = 0.5, 2.0, 20.0, 1.0
BLANK_S = 60.0
HIT_G, HIT_KMH, HIT_S, HIT_BEFORE_S, DRIVEN_ON_M = 10.0, 15.0, 0.5, 0.1, 50.0
WORSE = ("hit", "spin", "roll")
LENGTH_M, LENGTH_OFF = 500.0, 0.1
WHEELS = ("rear left", "rear right", "front left", "front right")
DRAG_SHARE, DRAG_KMH, DRAG_BRAKE, DRAG_M, ROLLS_M, AGAIN_M = 0.5, 20.0, 0.02, 200.0, 50.0, 500.0
TWIST_MM, LEVEL_MM, PART_M, FLAT_PARTS = 25.0, 15.0, 100.0, 5
SPUN_SHARE, SPUN_KMH, SPUN_THROTTLE, SPUN_READINGS, SPUN_MOST, SPUN_LEAST = 1.05, (20.0, 100.0), 0.9, 500, 0.3, 0.05


class Follower:
    """One game's stage clock, fed with decoded readings. Each call returns a finished or abandoned run, or None.

    A clock at zero on a blank page, as a paused game sends, ends no run in its first 60 s.
    """

    by_distance = False

    def __init__(self):
        self.run = None
        self.done = False

    def begin(self, now, reading):
        clock = reading["stage_time"]
        self.done = False
        self.run = {"start": now - clock, "clock": clock, "changed": now, "alive_since": now, "paused": False,
                    "packet": reading.get("packet"),
                    "pauses": 0, "paused_s": 0.0, "stops": 0, "stopped_since": None, "top_kmh": 0.0,
                    "origin": reading.get("distance"), "origin_xyz": reading.get("position"), "joined": clock,
                    "metres": 0.0, "last_xyz": reading.get("position"), "trace": [], "next_m": 0.0,
                    "offs": 0, "spins": 0, "rolls": 0, "hits": 0, "watched": False, "tilted": False,
                    "jolted": False, "jolts": [], "recent": [], "aids": set(),
                    "spinning": False, "last_incident": -APART_S, "incidents": [], "crash": None, "before": None,
                    "names": reading.get("names"), "air_c": reading.get("air_c"), "far": None,
                    "wheels": None, "slow": [None] * len(WHEELS),
                    "flats": None, "part": None, "lean": None}

    def close(self, finished):
        run, self.run = self.run, None
        self.done = finished
        length = run["metres"]
        counts = {key: run[key] if run["watched"] else None for key in ("offs", "spins", "rolls", "incidents")}
        counts["hits"] = run["hits"] if run["watched"] and run["jolted"] else None
        counts["wheels"] = run["wheels"]
        counts["flats"] = self.flats(run)
        aids = run["aids"]
        counts.update(abs="on" if "abs" in aids else None, tcs="on" if "tcs" in aids else None,
                      gears="auto" if "auto" in aids and "manual" not in aids else None)
        return {"finished": finished, "start": run["start"], "time_ms": int(round(run["clock"] * 1000)),
                "metres": length, "pauses": run["pauses"], "stops": run["stops"], "top_kmh": run["top_kmh"],
                "trace": run["trace"], "names": run.get("names"), "lap": run.get("lap"),
                "length_m": self.length(run) if finished else None,
                "air_c": None if run["air_c"] is None else round(run["air_c"], 2), **counts}

    def length(self, run):
        """Stage length in metres: the game's distance at the finish less the one at the start of its clock, or None.

        A lap has none, since a circuit's distance starts again on the way. Nor has a run of under 500 m, a run
        joined after its first second, or one whose length is over a tenth away from the distance driven.
        """
        if self.by_distance or run.get("lap") or run["joined"] >= 1.0 or run["origin"] is None or run["far"] is None:
            return None
        length = run["far"] - run["origin"]
        near = abs(length - run["metres"]) <= LENGTH_OFF * run["metres"]
        return round(length, 1) if near and length >= LENGTH_M else None

    def expire(self, now, quiet_s):
        """Ends an open run as not finished when no reading came for quiet_s seconds."""
        run = self.run
        if run is None or now - run.get("seen", run["changed"]) < quiet_s:
            return None
        return self.close(False)

    def feed(self, now, reading):
        clock = reading.get("stage_time")
        run = self.run
        if run is not None:
            run["seen"] = now
            if reading.get("names"):
                run["names"] = reading["names"]
        if run is None:
            if clock is None or clock <= 0:
                self.done = False
            elif not self.done or clock < 1.0:
                self.begin(now, reading)
            return None
        if clock is None:
            return self.close(False)
        if clock < run["clock"] - 1.0:
            if reading.get("blank") and clock <= 0 and now - run.setdefault("blank_since", now) < BLANK_S:
                return None
            position, last = reading.get("position"), run["last_xyz"]
            if clock < 1.0 and reading["speed_kmh"] > LAP_KMH and position and last and math.dist(position, last) < RECOVERY_M:
                lap = run.get("lap") or 1
                run["lap"] = lap
                run["clock"] += min(0.2, max(0.0, now - run["changed"])) - clock
                ended = self.close(True)
                self.begin(now, reading)
                self.run["lap"] = lap + 1
                return ended
            ended = self.close(False)
            if clock > 0:
                self.begin(now, reading)
            return ended
        run.pop("blank_since", None)
        alive = reading["rpm"] > 0
        if not alive:
            run["alive_since"] = None
        elif run["alive_since"] is None:
            run["alive_since"] = now
        if clock != run["clock"]:
            if run["paused"]:
                run["paused_s"] += now - run["changed"]
            run["clock"], run["changed"], run["paused"] = clock, now, False
            run["packet"] = reading.get("packet")
            self.sample(now, reading)
            return None
        held = now - run["changed"]
        if held >= HOLD_S:
            running = reading.get("packet") is None or reading["packet"] != run["packet"]
            if running and alive and run["alive_since"] is not None and run["alive_since"] <= run["changed"] + 0.2:
                return self.close(True)
            if not alive and not run["paused"]:
                run["paused"] = True
                run["pauses"] += 1
        return None

    def put_back(self, now, reading, jump):
        """True where the game put the car back between this reading and the one before.

        Either the car stands over 10 m from where it was. Or it stands in neutral within a second of stage clock,
        and it moved over 2 m more than its speed allows, turned over 20 degrees or lost over 20 degrees of tilt.
        """
        run, speed, before = self.run, reading["speed_kmh"], self.run["before"]
        if jump is not None and jump > RECOVERY_M and speed < RECOVERY_KMH:
            return True
        if before is None or speed >= RESET_KMH or reading.get("gear") != "N":
            return False
        then, clock, kmh, heading, tilt = before
        if not 0.0 <= run["clock"] - clock < RESET_S:
            return False
        if jump is not None and jump - max(kmh, speed) / 3.6 * max(now - then, 0.05) > RESET_M:
            return True
        if heading is not None and reading.get("heading") is not None and \
                abs(math.degrees((reading["heading"] - heading + math.pi) % (2 * math.pi) - math.pi)) > RESET_DEG:
            return True
        return tilt is not None and reading.get("tilt") is not None and tilt - reading["tilt"] > RESET_DEG

    def mark(self, now, kind, clock=None, metres=None):
        """Counts a hit, a spin or a roll once for each crash, with its stage clock, its kind and the distance driven.

        A crash goes on until 3 s have passed with the car upright, pointing where it travels and not put back.
        It counts as the worst of what it had: a roll before a spin, and a spin before a hit.
        """
        run, crash = self.run, self.run["crash"]
        if now - run["last_incident"] >= APART_S:
            crash = run["crash"] = [round((run["clock"] if clock is None else clock) - run.get("penalty", 0.0), 3), kind,
                                    round(run["metres"] if metres is None else metres, 1)]
            run["incidents"].append(crash)
            run[kind + "s"] += 1
        elif crash is not None and WORSE.index(kind) > WORSE.index(crash[1]):
            run[crash[1] + "s"] -= 1
            run[kind + "s"] += 1
            crash[1] = kind
        run["last_incident"] = now

    def watch(self, now, reading, jump):
        """Counts rolls past 70 degrees, spins past 90 degrees above 30 km/h, and each time the game put the car back,
        which is an off. Where a game gives its jolts, counts a hit: over 10 g from 15 km/h or more, with half of
        that speed gone half a second later. A hit that the car drove under 50 m on from before it was put back is
        that off alone. Returns True where the car was put back.
        """
        run, tilt, slip, speed = self.run, reading.get("tilt"), reading.get("slip"), reading["speed_kmh"]
        if tilt is None and slip is None:
            return False
        run["watched"] = True
        run["aids"] |= reading.get("aids") or set()
        run["recent"] = [(at, kmh) for at, kmh in run["recent"] if now - at <= HIT_BEFORE_S] + [(now, speed)]
        if reading.get("jolt") is not None:
            run["jolted"] = True
            fastest = max(kmh for _, kmh in run["recent"])
            if reading["jolt"] > HIT_G and fastest >= HIT_KMH:
                run["jolts"].append((now, fastest, run["clock"], run["metres"]))
        while run["jolts"] and now - run["jolts"][0][0] >= HIT_S:
            at, fastest, clock, metres = run["jolts"].pop(0)
            if now - at < 2 * HIT_S and speed <= fastest / 2:
                self.mark(now, "hit", clock, metres)
        if tilt is not None and not run["tilted"] and tilt > ROLL_DEG:
            run["tilted"] = True
            self.mark(now, "roll")
        elif tilt is not None and run["tilted"] and tilt < UPRIGHT_DEG:
            run["tilted"] = False
        if slip is not None and not run["spinning"] and slip > SPIN_DEG and speed > SPIN_KMH and not run["tilted"]:
            run["spinning"] = True
            self.mark(now, "spin")
        elif slip is None or slip < SPUN_DEG:
            run["spinning"] = False
        back = self.put_back(now, reading, jump)
        if back:
            last = run["incidents"][-1] if run["incidents"] else None
            if last and last[1] == "hit" and run["metres"] - last[2] < DRIVEN_ON_M:
                run["incidents"].pop()
                run["hits"] -= 1
            run["offs"] += 1
            run["incidents"].append([round(run["clock"] - run.get("penalty", 0.0), 3), "off", round(run["metres"], 1)])
            run["crash"] = None
        if back or run["tilted"] or run["spinning"]:
            run["last_incident"] = now
        run["before"] = (now, run["clock"], speed, reading.get("heading"), tilt)
        return back

    def roll(self, reading):
        """Marks each wheel that stopped turning, as a wheel does once its tyre is gone: under half of the car's speed
        over 200 m driven above 20 km/h with no brake. A mark is a stage clock, the wheel, the distance driven where
        it stopped and the distance where it last dragged. A wheel that turns again for 50 m ends its mark, and one
        that stops again within 500 m goes on with it.
        """
        run, speed, wheels = self.run, reading["speed_kmh"], reading.get("wheels")
        if not wheels:
            return
        if run["wheels"] is None:
            run["wheels"] = []
        if speed < DRAG_KMH or reading["brake"] > DRAG_BRAKE:
            return
        metres, clock = run["metres"], round(run["clock"] - run.get("penalty", 0.0), 3)
        for i, name in enumerate(WHEELS):
            slow = run["slow"][i]
            if wheels[i] >= DRAG_SHARE * speed:
                if slow and metres - slow["to"] >= ROLLS_M:
                    run["slow"][i] = None
                continue
            if slow is None:
                last = next((mark for mark in reversed(run["wheels"]) if mark[1] == name), None)
                again = last if last and metres - last[3] <= AGAIN_M else None
                slow = run["slow"][i] = {"clock": clock, "from": metres, "to": metres, "mark": again}
            slow["to"] = metres
            if slow["mark"] is None and metres - slow["from"] >= DRAG_M:
                slow["mark"] = [slow["clock"], name, round(slow["from"], 1), 0.0]
                run["wheels"].append(slow["mark"])
            if slow["mark"] is not None:
                slow["mark"][3] = round(metres, 1)

    def sag(self, reading):
        """Marks a flat tyre by the twist it gives the suspension. Twist is front left and rear right against front right
        and rear left. A mark needs over 25 mm on average for 500 m driven above 20 km/h, and ends where twist stays
        under 15 mm for 200 m. Two corners give the same twist, and the mark names the one whose suspension moves more
        against the other side of its axle.
        """
        run, springs = self.run, reading.get("suspension")
        if not springs:
            return
        if run["flats"] is None:
            run["flats"] = []
        if reading["speed_kmh"] < DRAG_KMH:
            return
        part = run["part"]
        if part is None:
            part = run["part"] = {"from": run["metres"], "clock": round(run["clock"] - run.get("penalty", 0.0), 3), "count": 0,
                                  "twist": 0.0, "moved": [0.0] * len(WHEELS), "last": springs}
        part["count"] += 1
        part["twist"] += springs[2] + springs[1] - springs[3] - springs[0]
        part["moved"] = [moved + abs(now - last) for moved, now, last in zip(part["moved"], springs, part["last"])]
        part["last"] = springs
        if run["metres"] - part["from"] < PART_M:
            return
        run["part"], twist, lean = None, part["twist"] / part["count"], run["lean"]
        if lean and twist * lean["side"] < LEVEL_MM:
            lean["level"] += 1
            if lean["level"] > 1:
                lean = run["lean"] = None
        if lean is None:
            if abs(twist) < LEVEL_MM:
                return
            lean = run["lean"] = {"side": 1 if twist > 0 else -1, "from": part["from"], "clock": part["clock"], "parts": 0,
                                  "twist": 0.0, "moved": [0.0] * len(WHEELS), "level": 0, "mark": None}
        lean["parts"] += 1
        lean["twist"] += twist * lean["side"]
        lean["moved"] = [a + b for a, b in zip(lean["moved"], part["moved"])]
        if twist * lean["side"] >= LEVEL_MM:
            lean["level"], lean["to"] = 0, run["metres"]
        if lean["mark"] is None and lean["parts"] >= FLAT_PARTS and lean["twist"] / lean["parts"] >= TWIST_MM:
            lean["mark"] = [lean["clock"], None, round(lean["from"], 1), 0.0]
            run["flats"].append(lean["mark"])
        if lean["mark"]:
            lean["mark"][1], lean["mark"][3] = WHEELS[self.low(lean)], round(lean["to"], 1)

    @staticmethod
    def low(lean):
        """The corner that stands low, of the two that give this twist."""
        pairs = ((0, 1), (3, 2)) if lean["side"] > 0 else ((2, 3), (1, 0))
        return max(pairs, key=lambda pair: lean["moved"][pair[0]] / (lean["moved"][pair[1]] or 1.0))[0]

    @staticmethod
    def flats(run):
        """Marks of flat tyres, each up to where a wheel stopped turning, since a lost tyre gives the same twist."""
        if run["flats"] is None:
            return None
        out = []
        for clock, wheel, metres, to in run["flats"]:
            stops = [mark[2] for mark in run["wheels"] or () if mark[2] < to and mark[3] > metres]
            to = min([to] + stops)
            if to - metres >= FLAT_PARTS * PART_M:
                out.append([clock, wheel, metres, to])
        return out

    def sample(self, now, reading):
        run = self.run
        speed = reading["speed_kmh"]
        run["top_kmh"] = max(run["top_kmh"], speed)
        if run["air_c"] is None:
            run["air_c"] = reading.get("air_c")
        position = reading.get("position")
        jump = math.dist(position, run["last_xyz"]) if position and run["last_xyz"] else None
        recovery = self.watch(now, reading, jump)
        if self.by_distance and reading.get("distance") is not None:
            run["metres"] = max(0.0, reading["distance"])
        elif recovery:
            pass
        elif jump is not None:
            if jump < 50.0:
                run["metres"] += jump
        elif reading.get("distance") is not None and run["origin"] is not None:
            run["metres"] = max(run["metres"], reading["distance"] - run["origin"])
        run["last_xyz"] = position
        self.roll(reading)
        self.sag(reading)
        if reading.get("distance") is not None:
            run["far"] = reading["distance"]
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
            row = [round(run["metres"], 1), round(run["clock"] - run.get("penalty", 0.0), 3), round(speed, 1),
                   round(reading["throttle"], 3), round(reading["brake"], 3), round(reading["steer"], 3), reading["gear"],
                   int(reading["rpm"])]
            if position or "slip" in reading:
                row += [round(position[0], 1), round(position[2], 1)] if position else [None, None]
            if "slip" in reading:
                row.append(None if reading["slip"] is None else round(reading["slip"], 1))
            run["trace"].append(row)


class LapFollower(Follower):
    """A stage clock of a game that reports each finish itself, with its time, and gives distance along the stage.

    Where a game counts sectors passed, a finished run keeps the driven time at each new sector as its splits.
    """

    by_distance = True

    SIGNATURE = ("length", "max_rpm", "idle_rpm", "gears")

    def feed(self, now, reading):
        clock, done, run = reading.get("stage_time"), reading.get("finished_s"), self.run
        if (reading.get("laps") or 0) > 1:
            return self.close(False) if run else None
        if run is not None and reading.get("length") and any(
                abs((reading.get(key) or 0) - (run["signature"].get(key) or 0)) > (0.5 if key == "gears" else 1.0)
                for key in self.SIGNATURE):
            ended = self.close(False)
            self.feed(now, reading)
            return ended
        if run is None:
            if reading.get("length") and clock is not None and not done:
                self.begin(now, reading)
                self.run.update(penalty=0.0, seen=now, shown=None, start=now - clock, sector=reading.get("sector") or 0,
                                splits=[], signature={key: reading.get(key) for key in self.SIGNATURE}, drive=None, pulls=0, spun=[0, 0])
                self.run["signature"]["start_z"] = (reading.get("position") or (None, None, None))[2]
            return None
        if done:
            run["shown"] = int(done * 1000 + 1e-6)
            return self.close(True)
        if not reading.get("length") or clock is None or clock < run["clock"] - 1.0:
            ended = self.close(False)
            if reading.get("length") and clock is not None:
                self.feed(now, reading)
            return ended
        gap, moved = now - run["seen"], clock - run["clock"]
        if moved - gap > 0.5:
            run["penalty"] += round(moved - gap, 1)
        elif gap > 2.0 and moved < 0.5:
            run["pauses"] += 1
        run["seen"] = now
        if moved:
            if run["clock"] <= 0:
                run["start"] = now - (clock - run["penalty"])
                run["last_xyz"] = reading.get("position")
                run["signature"]["start_z"] = (run["last_xyz"] or (None, None, None))[2]
            run["clock"], run["changed"] = clock, now
            self.sample(now, reading)
            self.pull(reading)
            sector = reading.get("sector")
            if sector and sector > run["sector"]:
                run["sector"] = sector
                run["splits"].append(int(round((clock - run["penalty"]) * 1000)))
        return None

    def close(self, finished):
        run = self.run
        shown = run["shown"] if finished else int(round(run["clock"] * 1000))
        penalty = int(round(run["penalty"] * 1000))
        ended = super().close(finished)
        ended.update(time_ms=shown - penalty, penalty_ms=penalty, shown_ms=shown, signature=run["signature"], drive=run["drive"],
                     splits_ms=[ms for ms in run["splits"] if ms < shown - penalty] if finished else [])
        return ended

    def pull(self, reading):
        """Finds which wheels drive the car, fwd, rwd or awd, from its first 500 readings at full throttle and no brake
        from 20 to 100 km/h. A driven axle then turns over 5 % faster than the car goes, and one that is not does not.
        It reads on where that is no clear sign yet, and no further once it is, since a lost tyre gives a false one.
        """
        run, speed, wheels = self.run, reading["speed_kmh"], reading.get("wheels")
        if run["drive"] or not wheels or not SPUN_KMH[0] <= speed <= SPUN_KMH[1] or \
                reading["throttle"] < SPUN_THROTTLE or reading["brake"] > DRAG_BRAKE:
            return
        run["pulls"] += 1
        for axle in (0, 1):
            run["spun"][axle] += sum(wheels[2 * axle:2 * axle + 2]) / 2 > SPUN_SHARE * speed
        if run["pulls"] >= SPUN_READINGS:
            sure = [share >= SPUN_MOST or (False if share <= SPUN_LEAST else None) for share in (n / run["pulls"] for n in run["spun"])]
            run["drive"] = {(False, True): "fwd", (True, False): "rwd", (True, True): "awd"}.get(tuple(sure))


SLIDE_DEG = 10.0
BACKWARD_KMH, BACKWARD_DEG = 2.0, 135.0


def slips(rows):
    """Heading against travel of each row of a trace that has one."""
    return [row[10] for row in rows if len(row) > 10 and row[10] is not None]


def backward(row):
    """A trace row driven in reverse gear, or rolling the wrong way: over 135 degrees from travel under 30 km/h."""
    if row[2] < BACKWARD_KMH:
        return False
    return row[6] == "R" or (len(row) > 10 and row[10] is not None and row[10] >= BACKWARD_DEG and row[2] < SPIN_KMH)


def measures(trace):
    """Throttle and brake use of a trace as shares of its rows, its heading against travel where it has one, and
    the times and metres it went backwards."""
    if not trace:
        return None
    count, throttle, slid = len(trace), sorted(row[3] for row in trace), sorted(slips(trace))
    back = [backward(row) for row in trace]
    return {"reversing": sum(1 for i, on in enumerate(back) if on and (i == 0 or not back[i - 1])),
            "reverse_m": round(sum(trace[i][0] - trace[i - 1][0] for i in range(1, count) if back[i])),
            "sliding": sum(1 for angle in slid if angle > SLIDE_DEG) / len(slid) if slid else None,
            "median_slip": slid[len(slid) // 2] if slid else None,
            "median_throttle": throttle[count // 2],
            "full_throttle": sum(1 for row in trace if row[3] > 0.9) / count,
            "coasting": sum(1 for row in trace if row[3] < 0.05 and row[4] < 0.05) / count,
            "brake_applications": sum(1 for i, row in enumerate(trace)
                                      if row[4] > 0.1 and (i == 0 or trace[i - 1][4] <= 0.1))}


def clock_at(trace, marks, metres):
    """A trace's clock at a distance, on a straight line between its two nearest rows."""
    hi = bisect.bisect_right(marks, metres)
    if hi <= 0:
        return trace[0][1]
    if hi >= len(trace):
        return trace[-1][1]
    a, b = trace[hi - 1], trace[hi]
    return a[1] + (b[1] - a[1]) * (metres - a[0]) / ((b[0] - a[0]) or 1.0)


def sections(trace, other, size=SECTION_M):
    """Seconds lost (above zero) or gained against another trace, for each stretch of the distance both cover."""
    if not trace or not other:
        return []
    marks, theirs = [row[0] for row in trace], [row[0] for row in other]
    end, out, start = min(marks[-1], theirs[-1]), [], 0.0
    while start < end:
        stop = min(start + size, end)
        if stop - start < size / 5 and out:
            break
        mine = clock_at(trace, marks, stop) - clock_at(trace, marks, start)
        ref = clock_at(other, theirs, stop) - clock_at(other, theirs, start)
        out.append({"from": round(start), "to": round(stop), "seconds": round(mine - ref, 3)})
        start = stop
    return out


def along(trace, reference, behind=10, ahead=60):
    """Distance along a reference trace's path for each row of a trace, by nearest point of that path.

    Never decreases, so time spent going back counts where it happened. Rows need x and z, as positions 8 and 9.
    """
    path = [(row[8], row[9], row[0]) for row in reference]
    at, out, most = None, [], 0.0
    for row in trace:
        span = range(len(path)) if at is None else range(max(0, at - behind), min(len(path), at + ahead))
        at = min(span, key=lambda j: (path[j][0] - row[8]) ** 2 + (path[j][1] - row[9]) ** 2)
        most = max(most, path[at][2])
        out.append(most)
    return out


def stretches(traces, size=STRETCH_M, edge=2 * SAMPLE_M):
    """Seconds through each stretch of a stage over several traces: the best, the median, and how many traces cover it.

    Each trace is a list of [metres, clock] rows. A trace counts for a stretch it covers from start to end. A stretch
    that fewer than two traces cover has no best and no median. Stretches run to the end of the longest trace, and
    there are none where no stretch has two traces.
    """
    lists = [(rows, [row[0] for row in rows]) for rows in traces if rows and len(rows) > 1]
    end, out, start = max((marks[-1] for _, marks in lists), default=0.0), [], 0.0
    while start + size <= end + edge:
        stop = start + size
        times = sorted(clock_at(rows, marks, stop) - clock_at(rows, marks, start) for rows, marks in lists
                       if marks[0] <= start + edge and marks[-1] >= stop - edge)
        part = {"from": round(start), "to": round(stop), "best": None, "typical": None, "runs": len(times)}
        if len(times) >= 2:
            middle = len(times) // 2
            part.update(best=round(times[0], 3), typical=round(times[middle] if len(times) % 2 else (times[middle - 1] + times[middle]) / 2, 3))
        out.append(part)
        start = stop
    return out if any(part["best"] is not None for part in out) else []


def typical_slip(traces, start, stop):
    """Median over traces of each one's mean heading against travel between two marks, or None under two traces.

    Each trace is a list of [metres, clock, slip] rows.
    """
    means = []
    for rows in traces:
        angles = [row[2] for row in rows if row[2] is not None and start <= row[0] < stop]
        if len(angles) >= 2:
            means.append(sum(angles) / len(angles))
    if len(means) < 2:
        return None
    means.sort()
    middle = len(means) // 2
    return round(means[middle] if len(means) % 2 else (means[middle - 1] + means[middle]) / 2, 1)


SLOW_SHARE, BACK_SHARE, REACH_M, REACH_S = 0.85, 0.9, 500.0, 60.0
LATER_M = 100.0


def incident_costs(trace, marks, reference=None):
    """Seconds lost to each incident of a run, with the stretch each one took.

    A stretch runs from where the car fell below 85 % of the usual speed before an incident to where it was back at
    90 % of it, up to 500 m or 60 s after. Seconds lost are the time the run took there less the usual time. Usual
    speed and time come from a reference trace of the same stage, followed along its path. Without one, they come
    from the run's median speed 200 m to 30 m before the incident.

    Incidents whose stretches meet count as one. An incident with the car still at speed has no stretch
    of its own. It joins a next one within 100 m, whose stretch then counts for both.

    Each mark is [clock, kind, metres]. Trace rows need metres, clock and km/h, and x and z to follow a reference.
    """
    if not trace or not marks:
        return []
    clocks, speeds = [row[1] for row in trace], [row[2] for row in trace]
    placed = reference and all(len(row) >= 10 and row[8] is not None for row in trace + reference)
    pos = along(trace, reference) if placed else [row[0] for row in trace]
    if reference:
        marks_ref = [row[0] for row in reference]
    windows = []
    for clock, kind, *_ in sorted(marks):
        k = max(0, bisect.bisect_right(clocks, clock) - 1)
        if reference:
            def usual(i):
                return reference[min(len(reference) - 1, bisect.bisect_left(marks_ref, pos[i]))][2]
        else:
            before = sorted(s for s, p in zip(speeds, pos) if pos[k] - 200.0 <= p <= pos[k] - 30.0 and s > 5.0)
            if not before:
                continue
            kmh = before[len(before) // 2]

            def usual(i):
                return kmh
        o = k
        while o > 0 and speeds[o] < SLOW_SHARE * usual(o) and clocks[k] - clocks[o] < REACH_S:
            o -= 1
        r = k
        while r < len(trace) - 1 and speeds[r] < BACK_SHARE * usual(r) and pos[r] - pos[k] < REACH_M \
                and clocks[r] - clocks[k] < REACH_S:
            r += 1
        if windows and windows[-1]["o"] == windows[-1]["r"] and pos[k] - pos[windows[-1]["k"]] <= LATER_M:
            windows[-1].update(o=o, r=r)
            windows[-1]["kinds"].append(kind)
        elif windows and o <= windows[-1]["r"]:
            windows[-1]["r"] = max(windows[-1]["r"], r)
            windows[-1]["kinds"].append(kind)
        else:
            windows.append({"o": o, "k": k, "r": r, "kinds": [kind], "clock": clock, "kmh": None if reference else kmh})
    out = []
    for w in windows:
        o, r = w["o"], w["r"]
        if reference:
            took = clock_at(reference, marks_ref, pos[r]) - clock_at(reference, marks_ref, pos[o])
        else:
            took = (pos[r] - pos[o]) / (w["kmh"] / 3.6)
        out.append({"kinds": w["kinds"], "clock": w["clock"], "metres": trace[w["k"]][0], "from": trace[o][0],
                    "to": trace[r][0], "seconds": round(max(0.0, clocks[r] - clocks[o] - took), 1)})
    return out


def thin(trace, step):
    """A trace with one row for each step metres: the first row of each step, and the last row."""
    out, due = [], None
    for row in trace:
        if due is None or row[0] >= due:
            out.append(row)
            due = row[0] + step
    if trace and out[-1] is not trace[-1]:
        out.append(trace[-1])
    return out


def pack(trace):
    """A trace as compressed bytes for one database field."""
    return zlib.compress(json.dumps(trace, separators=(",", ":")).encode("ascii"), 6)


def unpack(blob):
    return json.loads(zlib.decompress(blob).decode("ascii"))
