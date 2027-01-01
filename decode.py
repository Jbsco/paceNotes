"""Decoders of a few telemetry fields for the live strip, each range checked."""
import re
import math
import struct

GEARS_DR2 = {-1: "R", 0: "N"}


def plausible(reading, limits):
    """True when each limited value that is present lies in its range."""
    return all(lo <= reading[key] <= hi for key, (lo, hi) in limits.items() if reading.get(key) is not None)


RPM = 60 / (2 * math.pi)


def slip_of(heading, travel, vx, vz):
    """Degrees between where a car points and where it travels, both as headings, or None below 2 m/s."""
    if math.hypot(vx, vz) < 2.0:
        return None
    return abs(math.degrees((heading - travel + math.pi) % (2 * math.pi) - math.pi))


def tilt_of(up_y):
    """Degrees between a car's up direction and straight up, from that direction's vertical part."""
    return math.degrees(math.acos(max(-1.0, min(1.0, up_y))))


def dr2(data):
    """Live values from a DiRT Rally 2.0 UDP packet sent with extradata 3, or None."""
    if len(data) < 256:
        return None
    f = struct.unpack_from("<64f", data) + (struct.unpack_from("<2f", data, 256) if len(data) >= 264 else (0.0, 0.0))
    length = f[61]
    reading = {
        "finished_s": f[62] if f[60] >= 1 and f[59] >= f[60] and f[62] > 0 else None,
        "idle_rpm": f[64] * RPM, "gears": int(round(f[65])), "laps": int(round(f[60])),
        "stage_time": f[1], "distance": f[2], "length": length if length > 0 else None,
        "speed_kmh": f[7] * 3.6, "throttle": f[29], "steer": f[30], "brake": f[31], "clutch": f[32],
        "gear": GEARS_DR2.get(int(round(f[33])), str(int(round(f[33])))), "rpm": f[37] * RPM,
        "max_rpm": f[63] * RPM if f[63] > 0 else None,
        "progress": max(0.0, min(1.0, f[2] / length)) if length > 0 else None, "status": None,
        "position": (f[4], f[5], f[6]), "slip": None, "tilt": None, "heading": None,
        "sector": int(round(f[48])) if 0 <= f[48] <= 64 else None,
        "wheels": tuple(speed * 3.6 for speed in f[25:29]) if any(f[25:29]) else None,
        "suspension": tuple(f[17:21]) if any(f[17:21]) else None,
    }
    right, ahead = f[11:14], f[14:17]
    if abs(math.hypot(*right) - 1.0) < 0.05 and abs(math.hypot(*ahead) - 1.0) < 0.05:
        reading["heading"] = math.atan2(ahead[0], ahead[2])
        reading["slip"] = slip_of(reading["heading"], math.atan2(f[8], f[10]), f[8], f[10])
        reading["tilt"] = tilt_of(ahead[0] * right[2] - ahead[2] * right[0])
    ok = plausible(reading, {"speed_kmh": (-1, 400), "throttle": (0, 1.01), "brake": (0, 1.01), "steer": (-1.01, 1.01),
                             "rpm": (0, 20000), "stage_time": (0, 36000)})
    return reading if ok else None


def acr_names(static):
    """Car and place named on an Assetto Corsa static page as the bridge sends it, each None when blank, or None."""
    if not static or len(static) < 12 + 200:
        return None
    s = static[12:]
    car, place = (s[at:at + 66].decode("utf-16-le", "replace").split("\x00")[0].strip() or None for at in (68, 134))
    return (car, place) if car or place else None


def acr_aids(physics):
    """What an Assetto Corsa physics page as the bridge sends it says of the driving aids, as a set of words.

    "tcs" and "abs" where that aid acts on the page, and "auto" or "manual" for its gears. A blank page says nothing.
    """
    page = physics[12:] if physics else b""
    if len(page) < 268 or not any(page[4:220]):
        return set()
    traction, brakes, auto = struct.unpack_from("<f", page, 204)[0], struct.unpack_from("<f", page, 252)[0], \
        struct.unpack_from("<i", page, 264)[0]
    return ({"tcs"} if traction > 0 else set()) | ({"abs"} if brakes > 0 else set()) | \
        ({"auto"} if auto == 1 else {"manual"} if auto == 0 else set())


def acr_jolt(physics):
    """Size of the acceleration on an Assetto Corsa physics page as the bridge sends it, in g, or None."""
    if not physics or len(physics) < 12 + 56:
        return None
    size = math.hypot(*struct.unpack_from("<fff", physics, 12 + 44))
    return size if math.isfinite(size) else None


AIR_K = (200.0, 340.0)


def acr(physics, graphics):
    """Live values from Assetto Corsa shared memory pages as the bridge sends them, or None."""
    if not physics or len(physics) < 12 + 32:
        return None
    p = physics[12:]
    gas, brake = struct.unpack_from("<ff", p, 4)
    gear, rpm = struct.unpack_from("<ii", p, 16)
    steer, speed = struct.unpack_from("<ff", p, 24)
    reading = {"throttle": gas, "brake": brake, "gear": {0: "R", 1: "N"}.get(gear, str(gear - 1)), "rpm": rpm,
               "steer": steer, "speed_kmh": speed, "stage_time": None, "status": None, "progress": None,
               "length": None, "distance": None, "max_rpm": None, "clutch": None, "position": None, "packet": None,
               "slip": None, "tilt": None, "heading": None, "blank": not any(p[4:220]), "air_c": None}
    if len(p) >= 220 and not reading["blank"]:
        vx, _, vz = struct.unpack_from("<fff", p, 32)
        heading, pitch, roll = struct.unpack_from("<fff", p, 208)
        if all(abs(v) <= 7.0 for v in (heading, pitch, roll)):
            reading["heading"] = heading
            reading["slip"] = slip_of(heading, math.atan2(-vx, vz), vx, vz)
            reading["tilt"] = tilt_of(math.cos(roll) * math.cos(pitch))
    if len(p) >= 292 and not reading["blank"]:
        air, = struct.unpack_from("<f", p, 288)
        if AIR_K[0] <= air <= AIR_K[1]:
            reading["air_c"] = air - 273.15
    if graphics and len(graphics) >= 12 + 160:
        g = graphics[12:]
        reading["packet"], status = struct.unpack_from("<ii", g, 0)
        current_ms, = struct.unpack_from("<i", g, 140)
        distance, = struct.unpack_from("<f", g, 156)
        reading["status"] = {1: "replay", 2: "live", 3: "pause"}.get(status)
        clock = re.fullmatch(r"(\d+):(\d\d)\.(\d{3})", g[12:42].decode("utf-16-le", "replace").split("\x00")[0])
        if clock:
            reading["stage_time"] = int(clock.group(1)) * 60 + int(clock.group(2)) + int(clock.group(3)) / 1000
        elif 0 < current_ms <= 36000 * 1000:
            reading["stage_time"] = current_ms / 1000.0
        if 0 <= distance < 1e6:
            reading["distance"] = distance
        if len(g) >= 268:
            position = struct.unpack_from("<fff", g, 256)
            if any(position) and all(abs(v) < 1e6 for v in position):
                reading["position"] = position
    ok = plausible(reading, {"speed_kmh": (-1, 400), "throttle": (0, 1.01), "brake": (0, 1.01), "rpm": (0, 20000)}) \
        and -1 <= gear <= 12
    return reading if ok else None
