"""Telemetry listeners, capture files and the shared memory bridge starter."""
import collections
import glob
import gzip
import json
import math
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time

import decode
import recorder

KINDS = ("udp", "ac-shm")
INHERITED = ("WINESERVERSOCKET", "WINEPRELOADRESERVE", "WINELOADERNOEXEC")
HEADER = b"PNCAP1\n"
COURSE_M, COURSE_ROWS, JUMP_M, PLACE_S = 5.0, 8000, 50.0, 0.045
FRAME = struct.Struct("<dH")


class Capture:
    """One game's datagrams in gzip files, with a new file after each pause in traffic."""

    def __init__(self, folder, game, keep_mb=2000, idle_s=10.0):
        self.folder, self.game, self.keep_mb, self.idle_s = folder, game, keep_mb, idle_s
        self.days, self.pinned = None, set()
        self.file, self.path, self.last, self.lock = None, None, 0.0, threading.Lock()
        self.flushed = 0.0

    def write(self, now, data):
        with self.lock:
            if self.file is None:
                os.makedirs(self.folder, mode=0o700, exist_ok=True)
                stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
                self.path = os.path.join(self.folder, "%s-%s.pncap.gz" % (self.game, stamp))
                self.file = gzip.open(self.path, "wb", compresslevel=1)
                self.file.write(HEADER)
            self.file.write(FRAME.pack(now, len(data)) + data)
            self.last = now
            if now - self.flushed > 5.0:
                self.file.flush()
                self.flushed = now

    def rest(self, now):
        """Closes the open file once traffic has stopped, then removes the oldest files above the size kept."""
        with self.lock:
            if self.file is None or now - self.last < self.idle_s:
                return
            self.file.close()
            self.file = None
        trim(self.folder, self.keep_mb, days=self.days, pinned=self.pinned)


def trim(folder, keep_mb, keep=(), days=None, pinned=(), now=None):
    """Removes capture files older than days, then the oldest until the rest fit in keep_mb. Never removes a file
    named in keep, which is still being written, or one whose name is pinned."""
    every = glob.glob(os.path.join(folder, "*.pncap.gz"))
    files = sorted((path for path in every if path not in keep and os.path.basename(path) not in pinned), key=os.path.getmtime)
    total = sum(os.path.getsize(path) for path in every)
    if days:
        cut = (now or time.time()) - days * 86400
        while files and os.path.getmtime(files[0]) < cut:
            total -= os.path.getsize(files[0])
            os.remove(files.pop(0))
    while files and total > keep_mb * 1e6:
        total -= os.path.getsize(files[0])
        os.remove(files.pop(0))


def read_capture(path):
    """Yields (time, datagram) from a capture file."""
    with gzip.open(path, "rb") as fh:
        if fh.read(len(HEADER)) != HEADER:
            raise ValueError("%s is not a capture file" % path)
        while True:
            head = fh.read(FRAME.size)
            if len(head) < FRAME.size:
                return
            at, size = FRAME.unpack(head)
            yield at, fh.read(size)


class Listener(threading.Thread):
    """Receives one game's datagrams on a loopback port."""

    def __init__(self, game, port, capture=None, heard=None, idle=None):
        super().__init__(daemon=True)
        self.game, self.port, self.capture, self.heard, self.idle = game, port, capture, heard, idle
        self.packets = self.bytes = self.faults = 0
        self.last = None
        self.recent = collections.deque(maxlen=4096)
        self.latest = {}
        self.fault = None
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(1.0)
        try:
            self.sock.bind(("127.0.0.1", port))
            self.port = self.sock.getsockname()[1]
        except OSError as error:
            self.fault = "port %d: %s" % (port, error.strerror or error)

    def run(self):
        while self.fault is None:
            try:
                data, _ = self.sock.recvfrom(65535)
            except socket.timeout:
                self.guard(lambda: self.capture and self.capture.rest(time.time()))
                self.guard(lambda: self.idle and self.idle(self.game, time.time()))
                continue
            except OSError:
                return
            now = time.time()
            self.packets += 1
            self.bytes += len(data)
            self.last = now
            self.recent.append(now)
            self.latest[chr(data[4]) if data[:4] == b"PNSM" and len(data) > 4 else "u"] = (now, data)
            self.guard(lambda: self.capture and self.capture.write(now, data))
            self.guard(lambda: self.heard and self.heard(self.game, now, data))

    def guard(self, work):
        """Runs one step of handling a datagram. A fault in it is counted and printed, and receiving goes on."""
        try:
            work()
        except Exception as error:
            self.faults += 1
            if self.faults <= 5:
                print("telemetry %s: %s: %s" % (self.game, type(error).__name__, error), file=sys.stderr)

    def stats(self, now):
        rate = sum(1 for at in tuple(self.recent) if at >= now - 2.0) / 2.0
        return {"port": self.port, "packets": self.packets, "bytes": self.bytes, "last": self.last,
                "rate": rate, "fault": self.fault, "faults": self.faults,
                "capture": os.path.basename(self.capture.path) if self.capture and self.capture.path else None}


def find_process(names):
    """Process id of the first running program whose name is one of names, lower case, or None."""
    wanted = {name.lower() for name in names}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open("/proc/%s/cmdline" % pid, "rb") as fh:
                first = fh.read(4096).split(b"\0")[0].decode("utf-8", "replace")
        except OSError:
            continue
        if first and re.split(r"[\\/]", first)[-1].lower() in wanted:
            return int(pid)
    return None


def read_environ(pid):
    with open("/proc/%d/environ" % pid, "rb") as fh:
        pairs = (item.split(b"=", 1) for item in fh.read().split(b"\0") if b"=" in item)
        return {key.decode("utf-8", "replace"): value.decode("utf-8", "replace") for key, value in pairs}


def bridge_commands(pid, exe, args, environ=read_environ, readlink=os.readlink, exists=os.path.exists):
    """Ways to start the bridge in a game's Wine server as (label, command, environment), most likely first."""
    env = {key: value for key, value in environ(pid).items() if key not in INHERITED}
    folder = os.path.dirname(readlink("/proc/%d/exe" % pid))
    wine = next((path for path in (os.path.join(folder, name) for name in ("wine64", "wine")) if exists(path)), None)
    ways = []
    if wine:
        try:
            apart = readlink("/proc/%d/ns/mnt" % pid) != readlink("/proc/self/ns/mnt")
        except OSError:
            apart = False
        if apart:
            ways.append(("inside the game's container", ["nsenter", "-t", str(pid), "-U", "-m", "--preserve-credentials",
                                                          "--", wine, exe] + args, env))
        ways.append(("with the game's Wine", [wine, exe] + args, env))
    return ways


def shared_copy(exe, state, home=None):
    """Path of the bridge program that a game's container can read: a copy under the state folder when it is outside the home folder."""
    home = os.path.realpath(home or os.path.expanduser("~"))
    real = os.path.realpath(exe)
    if not state or not os.path.isfile(real) or real.startswith(home + os.sep):
        return exe
    copy = os.path.join(state, "bridge", os.path.basename(exe))
    try:
        source = os.stat(real)
        if not os.path.exists(copy) or (os.stat(copy).st_mtime_ns, os.stat(copy).st_size) != (source.st_mtime_ns, source.st_size):
            os.makedirs(os.path.dirname(copy), mode=0o700, exist_ok=True)
            shutil.copy2(real, copy)
    except OSError:
        return exe
    return copy


class Bridge:
    """Starts the shared memory bridge while its game runs, and stops it after."""

    def __init__(self, game, names, exe, port, state, find=find_process, commands=bridge_commands,
                 spawn=subprocess.Popen, wait_s=10.0, retry_s=60.0):
        self.game, self.names, self.exe, self.port, self.state = game, names, exe, port, state
        self.find, self.commands, self.spawn, self.wait_s, self.retry_s = find, commands, spawn, wait_s, retry_s
        self.child = None
        self.way = self.started = self.pid = None
        self.tried, self.rest_until, self.status = [], 0.0, "waiting for the game"
        self.remember = os.path.join(state, "bridge-%s.json" % game) if state else None

    def log(self, text):
        if not self.state:
            return
        os.makedirs(self.state, mode=0o700, exist_ok=True)
        with open(os.path.join(self.state, "bridge.log"), "a", encoding="utf-8") as fh:
            fh.write("%s %s: %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), self.game, text))

    def stop(self):
        if self.child and self.child.poll() is None:
            self.child.terminate()
        self.child = None

    def tick(self, now, last_packet):
        if not os.path.exists(self.exe):
            self.status = "bridge program is not built"
            return
        pid = self.find(self.names)
        if pid is None:
            if self.child:
                self.log("game ended, bridge stopped")
            self.stop()
            self.pid, self.tried, self.rest_until, self.status = None, [], 0.0, "waiting for the game"
            return
        if pid != self.pid:
            self.stop()
            self.pid, self.tried, self.rest_until = pid, [], 0.0
        flowing = last_packet is not None and now - last_packet < 5.0
        if self.child and self.child.poll() is None:
            if flowing:
                if not self.status.startswith("running"):
                    self.tried = []
                    self.log("pages arrive %s" % self.way)
                    if self.remember:
                        with open(self.remember, "w", encoding="utf-8") as fh:
                            json.dump({"way": self.way}, fh)
                self.status = "running " + self.way
                return
            if now - self.started < self.wait_s:
                return
            self.log("no pages after %.0f s %s" % (self.wait_s, self.way))
            self.stop()
        elif self.child:
            self.log("bridge ended %s with status %s" % (self.way, self.child.poll()))
            self.child = None
        if now < self.rest_until:
            return
        try:
            ways = self.commands(pid, self.exe, ["127.0.0.1", str(self.port)])
        except OSError as error:
            self.status = "cannot read the game's process: %s" % (error.strerror or error)
            return
        first = None
        if self.remember and os.path.exists(self.remember):
            try:
                with open(self.remember, encoding="utf-8") as fh:
                    first = json.load(fh).get("way")
            except (OSError, ValueError):
                first = None
        ways.sort(key=lambda way: way[0] != first)
        left = [way for way in ways if way[0] not in self.tried]
        if not left:
            self.tried, self.rest_until = [], now + self.retry_s
            self.status = "bridge could not reach the game; see bridge.log"
            return
        label, command, env = left[0]
        self.tried.append(label)
        try:
            log = open(os.path.join(self.state, "bridge.log"), "a") if self.state else subprocess.DEVNULL
            self.child = self.spawn(command, env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                    cwd=os.path.dirname(self.exe))
        except OSError as error:
            self.log("could not start %s: %s" % (label, error.strerror or error))
            return
        self.way, self.started, self.status = label, now, "starting " + label
        self.log("started %s" % label)


def event(name, doc):
    """One event of an event stream. Readings have no name."""
    head = b"event:" + name.encode() + b"\n" if name else b""
    return head + b"data:" + json.dumps(doc, separators=(",", ":")).encode() + b"\n\n"


class Feed:
    """Each game's live values as events, made once for every open stream."""

    def __init__(self):
        self.changed = threading.Condition()
        self.began = time.time()
        self.games = {}
        self.courses = 0

    def put(self, game, now, reading, fast=True, slow=True):
        """Takes one reading. fast: speed, engine speed, pedals and gear. slow: clock, progress, status."""
        at = round((now - self.began) * 1000.0, 1)
        with self.changed:
            state = self.games.setdefault(game, {"mark": 0, "about": None, "meta": None, "fast": None, "slow": None,
                                                 "course": None, "placed": 0.0})
            state["mark"] += 1
            state["last"] = now
            about = dict(state["about"] or {"game": game, "status": None, "max_rpm": None}, decoded=reading is not None)
            if reading:
                late = []
                if slow:
                    about.update(status=reading["status"], max_rpm=reading["max_rpm"] and round(reading["max_rpm"]))
                    late = [None if reading[key] is None else round(reading[key], places)
                            for key, places in (("stage_time", 3), ("progress", 4))]
                    place = reading.get("position")
                    if place:
                        here = (round(place[0], 1), round(place[2], 1))
                        self.trail(state, here, reading)
                        if not fast or now - state["placed"] >= PLACE_S:
                            state["placed"] = now
                            late += here
                if fast:
                    state["fast"] = (now, event("", [at, round(reading["speed_kmh"], 1), round(reading["rpm"]),
                                                     round(reading["throttle"], 3), round(reading["brake"], 3),
                                                     reading["gear"]] + late))
                elif slow:
                    state["slow"] = (now, event("clock", [at] + late))
            if about != state["about"]:
                state["about"], state["meta"] = about, event("meta", about)
            self.changed.notify_all()

    def trail(self, state, here, reading):
        """Adds a place to a game's course so far: a row of x, z and km/h each 5 m.

        A new course starts after a jump of 50 m or a clock that steps back, as a restart gives. A course at its
        most rows goes on as a new one with its later half.
        """
        course, clock = state["course"], reading["stage_time"]
        jump = course is not None and (math.dist(here, course["at"]) > JUMP_M or (
            clock is not None and course["clock"] is not None and clock < course["clock"] - 1.0))
        if course is None or jump or len(course["rows"]) >= COURSE_ROWS:
            self.courses += 1
            kept = [] if course is None or jump else course["rows"][COURSE_ROWS // 2:]
            course = state["course"] = {"run": self.courses, "rows": kept, "next": 0.0,
                                        "metres": 0.0 if not kept else course["metres"], "at": here}
        course["metres"] += math.dist(here, course["at"])
        course["at"], course["clock"] = here, clock
        if course["metres"] >= course["next"]:
            course["next"] = course["metres"] + COURSE_M
            course["rows"].append([here[0], here[1], round(reading["speed_kmh"], 1)])

    def newest(self):
        """The game heard last, or None."""
        with self.changed:
            return max(self.games, key=lambda game: self.games[game]["last"], default=None)

    def follow(self, game, per_second, quiet=3.0, clock=time.time):
        """Yields what one stream of a game sends, and ends once the game sent nothing for quiet seconds."""
        stream, seen = Stream(per_second), None
        while True:
            with self.changed:
                self.changed.wait_for(lambda: self.games.get(game, {}).get("mark") != seen, timeout=0.5)
                state = dict(self.games.get(game) or {})
            seen, now = state.get("mark"), clock()
            if not state or now - state["last"] > quiet:
                yield event("end", {})
                return
            out = stream.take(state, now)
            if out:
                yield out


class Stream:
    """What one open stream has sent of a game."""

    def __init__(self, per_second):
        self.gap, self.due = 1.0 / per_second, 0.0
        self.meta = self.fast = self.slow = self.run = None
        self.rows = 0

    def take(self, state, now):
        """The events to send for a game's state: each new reading, at most the stream's rate of fast ones.

        A clock reading goes out with the next fast one, or alone 20 ms after it came. A fast reading that the
        rate held back goes out once none newer came for 250 ms. Rows of the course go out as they are added, and
        a stream's first event of a course has every row of it so far.
        """
        out, fast, slow, course = [], state["fast"], state["slow"], state["course"]
        if state["meta"] is not self.meta:
            self.meta = state["meta"]
            out.append(self.meta)
        if course is not None:
            if course["run"] != self.run:
                self.run, self.rows = course["run"], 0
            rows = course["rows"][self.rows:]
            if rows:
                out.append(event("course", {"run": self.run, "from": self.rows, "metres": round(course["metres"]),
                                            "rows": rows}))
                self.rows += len(rows)
        go = fast is not None and fast is not self.fast and (fast[0] >= self.due - 1e-6 or now - fast[0] >= 0.25)
        if slow is not None and slow is not self.slow and (go or now - slow[0] >= 0.02):
            self.slow = slow
            out.append(slow[1])
        if go:
            self.fast = fast
            self.due = (self.due if fast[0] - self.due < self.gap else fast[0]) + self.gap
            out.append(fast[1])
        return b"".join(out)


class Telemetry:
    """Every game's listener and bridge."""

    def __init__(self, config, state, checkout):
        options = config.get("telemetry") or {}
        folder = os.path.join(state, "captures") if state else None
        self.listeners, self.bridges, self.kinds = {}, {}, {}
        self.followers, self.pages, self.sink, self.folder = {}, {}, None, folder
        self.names, self.looked, self.feed = {}, {}, Feed()
        self.stage_metres, self.shares = None, {}
        for game in config["games"]:
            want = game.get("telemetry")
            if not want:
                continue
            capture = Capture(folder, game["id"], options.get("keep_mb", 2000)) if folder and options.get("capture") else None
            self.listeners[game["id"]] = Listener(game["id"], want["port"], capture, self.heard, self.quiet)
            self.names[game["id"]] = game.get("processes", [])
            self.kinds[game["id"]] = want.get("kind")
            if want.get("kind") == "udp":
                self.followers[game["id"]] = recorder.LapFollower()
            if want.get("kind") == "ac-shm":
                self.followers[game["id"]] = recorder.Follower()
                exe = shared_copy(os.path.expanduser(options.get("bridge") or os.path.join(
                    checkout, "bridge", "build", "pace-notes-bridge.exe")), state)
                self.bridges[game["id"]] = Bridge(game["id"], game.get("processes", []), exe,
                                                  self.listeners[game["id"]].port, state)

    def keep(self, keep_mb, days=None, pinned=()):
        """Sets the megabytes and days of capture files kept and the names always kept, and removes the files past
        those limits now."""
        open_files = []
        for listener in self.listeners.values():
            if listener.capture:
                listener.capture.keep_mb, listener.capture.days, listener.capture.pinned = keep_mb, days, set(pinned)
                if listener.capture.file is not None:
                    open_files.append(listener.capture.path)
        if self.folder and os.path.isdir(self.folder):
            trim(self.folder, keep_mb, open_files, days, set(pinned))

    def start(self):
        for listener in self.listeners.values():
            listener.start()
        if self.bridges:
            threading.Thread(target=self.watch, daemon=True).start()

    def watch(self):
        while True:
            for game, bridge in self.bridges.items():
                try:
                    bridge.tick(time.time(), self.listeners[game].last)
                except Exception as error:
                    print("bridge %s: %s" % (game, error), file=sys.stderr)
            time.sleep(2.0)

    def heard(self, game, now, data, followers=None, pages=None, sink=None):
        """Feeds a game's follower with each graphics page, and hands a run that ended to the sink.

        Each reading of a running game also goes to the live feed. A replay names its own followers and feeds none.
        """
        feed = self.feed if followers is None else None
        followers = self.followers if followers is None else followers
        pages = self.pages if pages is None else pages
        sink = sink or self.sink
        if game not in followers:
            return
        if isinstance(followers[game], recorder.LapFollower):
            reading = decode.dr2(data)
            if feed:
                feed.put(game, now, reading)
            ended = followers[game].feed(now, reading) if reading else None
            if ended and sink:
                sink(game, ended)
            return
        if data[:4] != b"PNSM" or len(data) < 5:
            if feed:
                feed.put(game, now, None)
            return
        latest = pages.setdefault(game, {})
        latest[data[4:5]] = data
        if data[4:5] == b"s":
            latest["names"] = decode.acr_names(data)
        if data[4:5] == b"p":
            latest["jolt"] = max(latest.get("jolt") or 0.0, decode.acr_jolt(data) or 0.0)
            latest["aids"] = latest.get("aids", set()) | decode.acr_aids(data)
        if feed and data[4:5] == b"p":
            feed.put(game, now, decode.acr(data, None), slow=False)
        if data[4:5] != b"g" or b"p" not in latest:
            return
        reading = decode.acr(latest[b"p"], data)
        if reading:
            reading["names"], reading["jolt"] = latest.get("names"), latest.pop("jolt", None)
            reading["aids"] = latest.pop("aids", None)
        if feed:
            if reading:
                reading["progress"] = self.share(game, reading)
            feed.put(game, now, reading, fast=False)
        ended = followers[game].feed(now, reading) if reading else None
        if ended and sink:
            sink(game, ended)

    def share(self, game, reading):
        """Share of the stage driven, from the game's distance and the length known for the run's place, or None.

        The length is asked once for each place of a run. After a finish the last share stays until its clock goes.
        A lap has none, nor has a run joined after its first second.
        """
        run = self.followers[game].run
        if run is None:
            if not (self.followers[game].done and reading["stage_time"]):
                self.shares[game] = None
            return self.shares.get(game)
        place = (run.get("names") or (None, None))[1]
        if place and run.get("asked") != place:
            run["asked"] = place
            run["stage_m"] = self.stage_metres(game, place) if self.stage_metres else None
        if not run.get("stage_m") or run.get("lap") or run["joined"] >= 1.0 or None in (run["origin"], reading["distance"]):
            self.shares[game] = None
        else:
            self.shares[game] = max(0.0, min(1.0, (reading["distance"] - run["origin"]) / run["stage_m"]))
        return self.shares[game]

    def quiet(self, game, now, find=None):
        """Ends a game's open run when its datagrams stopped: after 15 s once the game is closed, else after 10 min."""
        follower, listener = self.followers.get(game), self.listeners.get(game)
        if follower is None or follower.run is None or listener is None or listener.last is None:
            return None
        silent = now - listener.last
        if silent < 15.0 or (silent < 600.0 and now - self.looked.get(game, 0.0) < 5.0):
            return None
        self.looked[game] = now
        if silent < 600.0 and (find or find_process)(self.names.get(game, [])) is not None:
            return None
        ended = follower.expire(now, 15.0)
        if ended and self.sink:
            self.sink(game, ended)
        return ended

    def replay(self, game, name):
        """Feeds one kept capture through a fresh follower. Returns the runs that ended in it, or None."""
        path = os.path.join(self.folder or "", os.path.basename(name))
        if game not in self.followers or not os.path.isfile(path):
            return None
        followers, pages, ended = {game: type(self.followers[game])()}, {}, []
        try:
            for at, data in read_capture(path):
                self.heard(game, at, data, followers, pages, lambda g, run: ended.append(run))
        except EOFError:
            pass
        return ended

    def live(self):
        """Decoded live values of each game that sent telemetry in the last 2 s."""
        now, found = time.time(), {}
        for game, listener in self.listeners.items():
            if listener.last is None or now - listener.last > 2.0:
                continue
            latest = dict(listener.latest)
            fresh = {key: data for key, (at, data) in latest.items() if now - at < 2.0}
            if self.kinds.get(game) == "udp":
                reading = decode.dr2(fresh["u"]) if "u" in fresh else None
            else:
                reading = decode.acr(fresh.get("p"), fresh.get("g"))
                if reading and "g" in fresh:
                    reading["progress"] = self.shares.get(game)
            found[game] = {"age": now - listener.last, "reading": reading}
        return found

    def stats(self):
        now = time.time()
        found = {}
        for game, listener in self.listeners.items():
            found[game] = listener.stats(now)
            found[game]["bridge"] = self.bridges[game].status if game in self.bridges else None
        return found
