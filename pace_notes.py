#!/usr/bin/env python3
"""paceNotes service: store, seat time watch and HTTP API on the loopback address."""
import bisect
import collections
import datetime
import glob
import gzip
import io
import ipaddress
import json
import math
import socket
import os
import re
import shutil
import sqlite3
import statistics
import tarfile
import tempfile
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import imports  # noqa: E402
import names_dr2  # noqa: E402
import recorder  # noqa: E402
import telemetry  # noqa: E402
import update  # noqa: E402

DEFAULT_PORT = 8772
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/look.js": ("look.js", "text/javascript; charset=utf-8"),
}
DEFAULT_CONFIG = {
    "port": DEFAULT_PORT,
    "games": [
        {"id": "acr", "name": "Assetto Corsa Rally", "processes": ["acr.exe"], "steam_app": "3917090",
         "telemetry": {"kind": "ac-shm", "port": 20778},
         "save": {"kind": "acr-gvas", "path": "~/.local/share/Steam/steamapps/compatdata/3917090/pfx/drive_c/users/"
                                              "steamuser/AppData/Local/acr/Saved/SaveGames/PlayerDataSaveSlot.sav"}},
        {"id": "dr2", "name": "DiRT Rally 2.0", "processes": ["dirtrally2.exe"], "steam_app": "690790",
         "telemetry": {"kind": "udp", "port": 20777}},
    ],
    "steam_localconfig": "~/.local/share/Steam/userdata/*/config/localconfig.vdf",
    "steam_logs": "~/.local/share/Steam/logs/gameprocess_log*.txt",
    "telemetry": {"capture": True, "keep_mb": 2000, "bridge": ""},
    "lan": {"address": "", "port": None, "names": [], "writes": False},
}
DR2_APP = "690790"
TIMING = [
    ("reload_s", "Page", "Reload data", "s", 5, 1, 600, "How often an open page asks for new rows. Default 5 s."),
    ("watch_s", "Seat time", "Look for a running game", "s", 15, 2, 300,
     "How often the panel checks whether a game runs. Default 15 s."),
    ("live_hz", "Page", "Live values", "a second", 125, 5, 250,
     "The most live values a second that a page is sent while a game sends telemetry. The live strip draws every "
     "frame of its display between them. Default 125, which is each value today's games send."),
    ("gap_s", "Seat time", "Join sittings closer than", "s", 120, 0, 3600,
     "A game that starts again within this time continues its sitting. Default 120 s."),
    ("import_s", "Imports", "Look for past sittings and saved times", "s", 60, 10, 3600,
     "How often the panel reads Steam's process log and each game's save. Default 60 s."),
    ("update_h", "Updates", "Look for a newer version", "h", 6, 0, 168,
     "How often the panel asks its origin or the AUR for a newer version. 0 means never. Default 6 h."),
]
DRIVES = ("fwd", "rwd", "awd")
GEARS = ("auto", "sequential", "h-pattern", "paddles")
RUN_KINDS = ("all", "finished", "clean")
COUNTS = ("offs", "spins", "rolls", "hits")
AIDS = ("abs", "tcs", "gears")
FILLS = ("runs", "seat", "changes", "notes")
SINCE = ("any", "added")
VERDICTS = ("better", "worse", "same")
STATUSES = ("todo", "active", "done")
CHANGE_KINDS = ("setup", "rig")
NOTE_KINDS = ("lesson", "goal", "note")
SEAT_SOURCES = ("manual", "steam")
AROUND = 2  # cars shown on each side of the player's in a rally's standings
TABLES = ("cars", "stages", "rallies", "runs", "seat", "changes", "plan", "notes", "regimens", "lessons", "setups", "fitted")

SCHEMA = """
CREATE TABLE IF NOT EXISTS cars(id INTEGER PRIMARY KEY, game TEXT NOT NULL, name TEXT NOT NULL, drive TEXT,
  cls TEXT, note TEXT, who TEXT, created REAL, UNIQUE(game, name));
CREATE TABLE IF NOT EXISTS stages(id INTEGER PRIMARY KEY, game TEXT NOT NULL, name TEXT NOT NULL, location TEXT,
  km REAL, surface TEXT, note TEXT, who TEXT, created REAL, UNIQUE(game, name));
CREATE TABLE IF NOT EXISTS rallies(id INTEGER PRIMARY KEY, at REAL NOT NULL, game TEXT NOT NULL, name TEXT NOT NULL,
  car INTEGER, note TEXT, who TEXT, created REAL, position INTEGER, field INTEGER, legs INTEGER, entered INTEGER,
  standings TEXT);
CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY, at REAL NOT NULL, game TEXT NOT NULL, car INTEGER NOT NULL,
  stage INTEGER NOT NULL, time_ms INTEGER, finished INTEGER NOT NULL, position INTEGER, field INTEGER,
  ref_ms INTEGER, offs INTEGER, spins INTEGER, rolls INTEGER, abs TEXT, tcs TEXT, gears TEXT, conditions TEXT,
  difficulty TEXT, focus TEXT, rally INTEGER, leg INTEGER, penalty_ms INTEGER, note TEXT, who TEXT, created REAL);
CREATE TABLE IF NOT EXISTS seat(id INTEGER PRIMARY KEY, game TEXT NOT NULL, start REAL, last_seen REAL,
  seconds REAL NOT NULL, source TEXT NOT NULL, is_open INTEGER NOT NULL DEFAULT 0, note TEXT, who TEXT,
  created REAL);
CREATE TABLE IF NOT EXISTS changes(id INTEGER PRIMARY KEY, at REAL NOT NULL, kind TEXT NOT NULL, game TEXT,
  car INTEGER, area TEXT NOT NULL, was TEXT, now TEXT NOT NULL, why TEXT, verdict TEXT, verdict_note TEXT,
  verdict_at REAL, who TEXT, created REAL);
CREATE TABLE IF NOT EXISTS plan(id INTEGER PRIMARY KEY, pos INTEGER NOT NULL, game TEXT, car INTEGER,
  title TEXT NOT NULL, drill TEXT, criterion TEXT, status TEXT NOT NULL, who TEXT, created REAL, changed REAL);
CREATE TABLE IF NOT EXISTS dropped(ext TEXT PRIMARY KEY, at REAL);
CREATE TABLE IF NOT EXISTS lessons(id INTEGER PRIMARY KEY, kind TEXT NOT NULL, top TEXT NOT NULL, sub TEXT NOT NULL,
  level INTEGER NOT NULL, title TEXT NOT NULL, text TEXT NOT NULL, criterion TEXT, which TEXT, who TEXT, created REAL);
CREATE TABLE IF NOT EXISTS placements(item TEXT PRIMARY KEY, top TEXT, sub TEXT, hidden INTEGER NOT NULL DEFAULT 0, changed REAL);
CREATE TABLE IF NOT EXISTS completions(item TEXT PRIMARY KEY, at REAL NOT NULL, plan INTEGER);
CREATE TABLE IF NOT EXISTS regimens(id INTEGER PRIMARY KEY, title TEXT NOT NULL, text TEXT, steps TEXT NOT NULL, who TEXT,
  created REAL);
CREATE TABLE IF NOT EXISTS traces(run INTEGER PRIMARY KEY, data BLOB NOT NULL, metres REAL, pauses INTEGER,
  stops INTEGER, top_kmh REAL);
CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY, at REAL NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL,
  game TEXT, car INTEGER, stage INTEGER, who TEXT, created REAL);
CREATE TABLE IF NOT EXISTS setups(id INTEGER PRIMARY KEY, game TEXT NOT NULL, car INTEGER NOT NULL, name TEXT NOT NULL,
  surface TEXT, sheet TEXT, sheet_at REAL, note TEXT, who TEXT, created REAL);
CREATE TABLE IF NOT EXISTS fitted(id INTEGER PRIMARY KEY, at REAL NOT NULL, game TEXT NOT NULL, car INTEGER NOT NULL,
  setup INTEGER, who TEXT, created REAL);
"""


CAPTURE_NAME = re.compile(r"^[a-z0-9_]+-\d{8}-\d{6}\.pncap\.gz$")
KEPT_NAME = re.compile(r"^pace-notes-before-restore-\d{8}-\d{6}\.tar\.gz$")
KEEP_MB = (10, 1000000)
TRACES_HELD = 48
AGE_DAYS = (1, 36500)
TRACE_STEPS = (25, 100)
CONFIRMED = "(ext LIKE 'save:%' OR who NOT IN ('telemetry', 'import'))"
AGEING = {"capture_days": None, "pinned": [], "trace_days": None, "trace_step": 25, "keep_best": True, "keep_incidents": True}
BACKUP_FILES = ("manifest.json", "pace-notes.db", "timing.json", "storage.json", "config.json")
BACKUP_MAX = 20 * 1000 ** 3


class Problem(Exception):
    """A request the panel refuses, with the step that corrects it."""

    def __init__(self, error, fix, status=400):
        super().__init__(error)
        self.error, self.fix, self.status = error, fix, status


def release_version(here=HERE):
    """Version of a released install, from its VERSION file. A checkout has none."""
    try:
        with open(os.path.join(here, "VERSION"), encoding="utf-8") as fh:
            return fh.read(40).strip()
    except OSError:
        return ""


def config_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "pace-notes", "config.json")


def state_dir():
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return os.path.join(base, "pace-notes")


def load_config(path=None):
    config = json.loads(json.dumps(DEFAULT_CONFIG))
    path = path or config_path()
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            given = json.load(fh)
        if not isinstance(given, dict):
            raise ValueError("%s: top level is not an object" % path)
        for part in ("telemetry", "lan"):
            if isinstance(given.get(part), dict):
                given[part] = dict(config[part], **given[part])
        config.update(given)
    port = config.get("port")
    if not isinstance(port, int) or not 1024 <= port <= 65535:
        raise ValueError("port %r is not a number from 1024 to 65535" % (port,))
    games = config.get("games")
    if not isinstance(games, list) or not games:
        raise ValueError("games is not a list with at least one game")
    seen = set()
    for game in games:
        if not isinstance(game, dict) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,15}", str(game.get("id", ""))):
            raise ValueError("a game needs an id of lower-case letters, digits and dashes: %r" % (game,))
        if game["id"] in seen:
            raise ValueError("game id %s appears twice" % game["id"])
        seen.add(game["id"])
        if not isinstance(game.get("name"), str) or not game["name"].strip():
            raise ValueError("game %s needs a name" % game["id"])
        processes = game.get("processes", [])
        if not isinstance(processes, list) or not all(isinstance(p, str) and p for p in processes):
            raise ValueError("game %s: processes is not a list of names" % game["id"])
        want = game.get("telemetry")
        if want is not None:
            if not isinstance(want, dict) or want.get("kind") not in telemetry.KINDS:
                raise ValueError("game %s: telemetry kind is not one of %s" % (game["id"], ", ".join(telemetry.KINDS)))
            if not isinstance(want.get("port"), int) or not 1024 <= want["port"] <= 65535 or want["port"] == port:
                raise ValueError("game %s: telemetry port is not a free number from 1024 to 65535" % game["id"])
        save = game.get("save")
        if save is not None and (not isinstance(save, dict) or save.get("kind") != "acr-gvas"
                                 or not isinstance(save.get("path"), str)):
            raise ValueError("game %s: save needs kind acr-gvas and a path" % game["id"])
    options = config.get("telemetry")
    if not isinstance(options, dict) or not isinstance(options.get("keep_mb", 0), (int, float)):
        raise ValueError("telemetry is not an object with capture, keep_mb and bridge")
    lan = config.get("lan")
    if not isinstance(lan, dict):
        raise ValueError("lan is not an object with address, port, names and writes")
    if lan.get("address"):
        try:
            address = ipaddress.ip_address(str(lan["address"]))
        except ValueError:
            raise ValueError("lan address %r is not an IP address; give this machine's address on its network"
                             % (lan["address"],)) from None
        if address.is_unspecified or address.is_multicast:
            raise ValueError("lan address %s is no one machine's address; give this machine's address on its network"
                             % address)
        lan["address"] = str(address)
    if lan.get("port") is not None and (not isinstance(lan["port"], int) or not 1024 <= lan["port"] <= 65535):
        raise ValueError("lan port %r is not a number from 1024 to 65535" % (lan["port"],))
    names = lan.get("names") or []
    if not isinstance(names, list) or not all(isinstance(name, str) and re.fullmatch(r"[a-z0-9.-]{1,253}", name.lower())
                                                for name in names):
        raise ValueError("lan names is not a list of host names")
    lan["names"] = [name.lower() for name in names]
    if not isinstance(lan.get("writes", False), bool):
        raise ValueError("lan writes is not true or false")
    return config


def parse_time_ms(value, what="time"):
    """Milliseconds from text such as 8:32.088, 8:32:088, 1:02:03.5 or 512.3, or from a number of milliseconds."""
    fix = "give %s as M:SS.mmm, H:MM:SS.mmm or seconds, such as 8:32.088" % what
    if isinstance(value, bool) or value is None:
        raise Problem("%s is missing" % what, fix)
    if isinstance(value, (int, float)):
        ms = int(round(value))
    else:
        parts = str(value).strip().replace(",", ".").split(":")
        try:
            millis = 0
            if len(parts) >= 3 and re.fullmatch(r"\d{3}", parts[-1]) and all(p.isdigit() for p in parts):
                millis = int(parts.pop())
            if not 1 <= len(parts) <= 3 or any(not re.fullmatch(r"\d+(\.\d+)?", p) for p in parts):
                raise ValueError
            if any("." in p for p in parts[:-1]) or (millis and "." in parts[-1]):
                raise ValueError
            numbers = [float(p) for p in parts]
            if any(n >= 60 for n in numbers[1:]):
                raise ValueError
            seconds = 0.0
            for n in numbers:
                seconds = seconds * 60 + n
            ms = int(round(seconds * 1000)) + millis
        except ValueError:
            raise Problem("%s %r is not understood" % (what, value), fix) from None
    if not 0 < ms <= 24 * 3600 * 1000:
        raise Problem("%s %r is outside 0 to 24 hours" % (what, value), fix)
    return ms


def weather_text(text):
    """A run's weather and start time from the save, as in "clear 09:00", or "" where it has none."""
    try:
        weather = json.loads(text) if text else None
        return "%s %02d:%02d" % ("random weather" if weather["random"] else weather["type"],
                                 weather["time_s"] // 3600, weather["time_s"] % 3600 // 60) if weather else ""
    except (ValueError, KeyError, TypeError):
        return ""


def format_ms(ms):
    if ms is None:
        return "-"
    total, millis = divmod(int(ms), 1000)
    minutes, seconds = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return "%d:%02d:%02d.%03d" % (hours, minutes, seconds, millis)
    return "%d:%02d.%03d" % (minutes, seconds, millis)


def penalty_note(ended):
    return "Penalty of %.1f s. The game shows %s." % (ended["penalty_ms"] / 1000, format_ms(ended["shown_ms"]))


def parse_at(value, now=None):
    """Seconds since 1970 from ISO 8601 text (local time without an offset) or from a number. Empty means now."""
    if value is None or value == "":
        return time.time() if now is None else now
    if isinstance(value, bool):
        value = str(value)
    if isinstance(value, (int, float)):
        at = float(value)
    else:
        text = str(value).strip()
        try:
            at = float(text)
        except ValueError:
            try:
                at = datetime.datetime.fromisoformat(text).timestamp()
            except (ValueError, OverflowError):
                raise Problem("time %r is not understood" % value,
                              "give ISO 8601 such as 2026-01-31T18:30, or seconds since 1970") from None
    if not 946684800 <= at <= 4102444800:
        raise Problem("time %r is outside 2000 to 2100" % (value,),
                      "give ISO 8601 such as 2026-01-31T18:30, or seconds since 1970")
    return at


def clean(body, key, limit=200, required=False):
    value = body.get(key)
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise Problem("%s is missing" % key, "send %s as text" % key)
        return None
    if isinstance(value, (dict, list, bool)):
        raise Problem("%s is not text" % key, "send %s as text" % key)
    text = " ".join(str(value).split())
    if len(text) > limit:
        raise Problem("%s is longer than %d characters" % (key, limit), "shorten it")
    return text


def count(body, key, low=0, high=100000):
    value = body.get(key)
    if value is None or value == "":
        return None
    try:
        if isinstance(value, bool) or int(value) != float(value):
            raise ValueError
        number = int(value)
    except (TypeError, ValueError):
        raise Problem("%s %r is not a whole number" % (key, value), "send %s as a whole number" % key) from None
    if not low <= number <= high:
        raise Problem("%s %d is outside %d to %d" % (key, number, low, high), "correct %s" % key)
    return number


def choice(body, key, allowed, required=False):
    value = clean(body, key, 40, required)
    if value is None:
        return None
    value = value.lower()
    if value not in allowed:
        raise Problem("%s %r is not one of %s" % (key, value, ", ".join(allowed)), "use one of those words")
    return value


def fitted_at(line, at):
    """The setup in use at a time, from a car's rows of time and setup id, oldest first. None without one."""
    found = None
    for since, setup in line:
        if since > at:
            break
        found = setup
    return found


def with_value(pairs, area, value):
    """A setup's values with one of them set. An area keeps its place and its first spelling."""
    same = [pair[0].lower() for pair in pairs]
    if area.lower() in same:
        return [[name, value if name.lower() == area.lower() else old] for name, old in pairs]
    return pairs + [[area, value]]


class Store:
    """Rows in one SQLite file, with a revision number that each write raises."""

    def __init__(self, path):
        self.lock = threading.RLock()
        self.rev = 1
        if path != ":memory:":
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.migrate()
        if path != ":memory:":
            os.chmod(path, 0o600)

    def migrate(self):
        """Adds the tables and columns that this version has and the file does not."""
        self.db.executescript(SCHEMA)
        for table, column, kind in (("cars", "code", "TEXT"), ("stages", "code", "TEXT"), ("runs", "splits", "TEXT"),
                                    ("runs", "source", "TEXT"), ("runs", "ext", "TEXT"), ("seat", "ext", "TEXT"),
                                    ("rallies", "position", "INTEGER"), ("rallies", "field", "INTEGER"),
                                    ("rallies", "legs", "INTEGER"), ("rallies", "entered", "INTEGER"), ("rallies", "standings", "TEXT"), ("plan", "lesson", "TEXT"), ("plan", "which", "TEXT"),
                                    ("traces", "incidents", "TEXT"), ("runs", "step", "INTEGER"), ("traces", "costs", "TEXT"),
                                    ("traces", "figures", "TEXT"), ("traces", "step", "INTEGER"), ("traces", "wheels", "TEXT"), ("traces", "flats", "TEXT"), ("runs", "place", "TEXT"),
                                    ("runs", "tyres", "TEXT"), ("runs", "hits", "INTEGER"), ("runs", "air_c", "REAL"),
                                    ("runs", "weather", "TEXT"), ("runs", "length_m", "REAL"), ("runs", "heard", "TEXT"),
                                    ("runs", "own_setup", "INTEGER")):
            if column not in {row[1] for row in self.db.execute("PRAGMA table_info(%s)" % table)}:
                self.db.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, column, kind))
        self.db.commit()

    def snapshot(self, path):
        """Writes a whole copy of the database to a file."""
        with self.lock:
            target = sqlite3.connect(path)
            try:
                self.db.backup(target)
            finally:
                target.close()

    def take(self, path):
        """Replaces every row with those of another database file, then adds what this version needs."""
        source = sqlite3.connect(path)
        with self.lock:
            try:
                source.backup(self.db)
            finally:
                source.close()
            self.migrate()
            self.rev += 1

    def rows(self, sql, args=()):
        with self.lock:
            return [dict(row) for row in self.db.execute(sql, args)]

    def one(self, sql, args=()):
        found = self.rows(sql, args)
        return found[0] if found else None

    def keep(self, sql, args=()):
        """Writes a figure worked out from rows already stored, with no new revision, since nothing a person sees changed."""
        with self.lock:
            self.db.execute(sql, args)
            self.db.commit()

    def write(self, sql, args=()):
        with self.lock:
            cursor = self.db.execute(sql, args)
            self.db.commit()
            self.rev += 1
            return cursor.lastrowid

    def insert(self, table, values):
        keys = list(values)
        sql = "INSERT INTO %s(%s) VALUES(%s)" % (table, ", ".join(keys), ", ".join("?" for _ in keys))
        return self.write(sql, [values[k] for k in keys])


def running_names():
    """Lower-case names of the programs that run now, from each process's name and first argument."""
    names = set()
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open("/proc/%s/comm" % pid, "rb") as fh:
                names.add(fh.read().decode("utf-8", "replace").strip().lower())
            with open("/proc/%s/cmdline" % pid, "rb") as fh:
                first = fh.read(4096).split(b"\0")[0].decode("utf-8", "replace")
        except OSError:
            continue
        if first:
            names.add(re.split(r"[\\/]", first)[-1].lower())
    return names


class Watcher:
    """Opens a seat row while a game's program runs and adds the time it stays up."""

    def __init__(self, store, games, timing, reader=running_names):
        self.store, self.games, self.timing, self.reader = store, games, timing, reader

    def tick(self, now):
        names = self.reader()
        watch, gap = self.timing["watch_s"], self.timing["gap_s"]
        for game in self.games:
            wanted = {p.lower() for p in game.get("processes", [])}
            # Compares long program names cut to the kernel's 15 characters.
            up = bool(wanted & names) or any(len(p) > 15 and p[:15] in names for p in wanted)
            row = self.store.one("SELECT * FROM seat WHERE game = ? AND is_open = 1 ORDER BY id DESC", (game["id"],))
            if row and now - row["last_seen"] > max(gap, 2 * watch):
                self.store.write("UPDATE seat SET is_open = 0 WHERE id = ?", (row["id"],))
                row = None
            if not up:
                continue
            if row is None:
                self.store.insert("seat", {"game": game["id"], "start": now, "last_seen": now, "seconds": 0.0,
                                           "source": "watch", "is_open": 1, "who": "watch", "created": now})
            else:
                step = now - row["last_seen"]
                added = step if step <= 2 * watch else 0.0
                self.store.write("UPDATE seat SET seconds = ?, last_seen = ? WHERE id = ?",
                                 (row["seconds"] + added, now, row["id"]))

    def run(self):
        while True:
            try:
                self.tick(time.time())
            except Exception as error:
                print("watch: %s" % error, file=sys.stderr)
            time.sleep(self.timing["watch_s"])


class Panel:
    def __init__(self, config, store, timing_path=None):
        self.config, self.store, self.timing_path = config, store, timing_path
        self.paths = {"database": None, "timing": timing_path, "config": None}
        self.home = None
        self.games = {game["id"]: game for game in config["games"]}
        self.timing = {key: default for key, _, _, _, default, _, _, _ in TIMING}
        self.version = release_version()
        if timing_path and os.path.exists(timing_path):
            try:
                with open(timing_path, encoding="utf-8") as fh:
                    saved = json.load(fh)
                self.set_timing({key: value for key, value in saved.items() if key in self.timing}, save=False)
            except (OSError, ValueError, AttributeError, Problem):
                pass
        self.steam_cache = (0.0, {})
        self.library = load_library()
        self.telemetry = None
        self.importer = None
        self.updater = None
        self.aligned = collections.OrderedDict()
        self.started = time.time()
        self.traced = collections.OrderedDict()
        self.costed = {}
        self.slid = {}

    def game(self, body, required=True):
        value = clean(body, "game", 20, required)
        if value is None:
            return None
        if value not in self.games:
            raise Problem("game %r is not known" % value, "use one of: %s" % ", ".join(self.games), 404)
        return value

    def resolve(self, table, game, ref, required=True):
        """A car or stage row from its id, its full name, or text that only one name of that game contains.

        Digits that are no row's id match a name only as a whole number in it, so an old id finds nothing.
        """
        what = table[:-1]
        if ref is None or ref == "":
            if required:
                raise Problem("%s is missing" % what, "name the %s or give its id" % what)
            return None
        rows = self.store.rows("SELECT * FROM %s WHERE game = ? ORDER BY name" % table, (game,))
        text = str(ref).strip()
        found = [row for row in rows if row["id"] == int(text)] if text.isdigit() else []
        if not found:
            found = [row for row in rows if row["name"].lower() == text.lower()]
        if not found and text.isdigit():
            found = [row for row in rows if re.search(r"(?<!\d)%s(?!\d)" % text, row["name"])]
        elif not found:
            found = [row for row in rows if text.lower() in row["name"].lower()]
        if len(found) == 1:
            return found[0]
        listed = ", ".join("%d %s" % (row["id"], row["name"]) for row in (found or rows)[:12]) or "none yet"
        if found:
            raise Problem("%s %r matches several: %s" % (what, text, listed), "give the id or the full name", 404)
        raise Problem("%s %r is not known for game %s" % (what, text, game),
                      "known: %s. Add one with POST /api/%s (command: pace-notes %s add)" % (listed, table, what), 404)

    def row(self, table, ident):
        try:
            found = self.store.one("SELECT * FROM %s WHERE id = ?" % table, (int(ident),))
        except (TypeError, ValueError):
            found = None
        if not found:
            raise Problem("%s row %r is not known" % (table, ident), "list rows with GET /api/%s" % table, 404)
        return found

    def add_car(self, body, who):
        game, name = self.game(body), clean(body, "name", 80, True)
        if self.store.one("SELECT id FROM cars WHERE game = ? AND lower(name) = lower(?)", (game, name)):
            raise Problem("car %r is already known for game %s" % (name, game), "use it as it is", 409)
        ident = self.store.insert("cars", {
            "game": game, "name": name, "drive": choice(body, "drive", DRIVES), "cls": clean(body, "class", 40),
            "note": clean(body, "note", 400), "who": who, "created": time.time()})
        return self.row("cars", ident)

    def add_stage(self, body, who):
        game, name = self.game(body), clean(body, "name", 120, True)
        if self.store.one("SELECT id FROM stages WHERE game = ? AND lower(name) = lower(?)", (game, name)):
            raise Problem("stage %r is already known for game %s" % (name, game), "use it as it is", 409)
        km = body.get("km")
        if km in (None, ""):
            km = None
        else:
            try:
                km = float(km)
                if not 0 < km < 1000:
                    raise ValueError
            except (TypeError, ValueError):
                raise Problem("km %r is not a length" % (body.get("km"),), "send km as a number above 0") from None
        ident = self.store.insert("stages", {
            "game": game, "name": name, "location": clean(body, "location", 80), "km": km,
            "surface": clean(body, "surface", 40), "note": clean(body, "note", 400), "who": who,
            "created": time.time()})
        return self.row("stages", ident)

    def add_rally(self, body, who):
        game = self.game(body)
        car = self.resolve("cars", game, body.get("car"), required=False)
        ident = self.store.insert("rallies", {
            "at": parse_at(body.get("at")), "game": game, "name": clean(body, "name", 120, True),
            "car": car["id"] if car else None, "note": clean(body, "note", 600), "who": who,
            "created": time.time()})
        return self.with_running(self.row("rallies", ident))

    def add_run(self, body, who):
        game = self.game(body)
        car = self.resolve("cars", game, body.get("car"))
        stage = self.resolve("stages", game, body.get("stage"))
        given = body.get("time")
        finished = not (isinstance(given, str) and given.strip().lower() == "dnf")
        time_ms = parse_time_ms(given, "time") if finished else None
        at = parse_at(body.get("at"))
        rally = None
        if body.get("rally") not in (None, ""):
            rally = self.row("rallies", body.get("rally"))
            if rally["game"] != game:
                raise Problem("rally %d belongs to game %s" % (rally["id"], rally["game"]),
                              "give a rally of game %s" % game)
        values = {
            "at": at, "game": game, "car": car["id"], "stage": stage["id"], "time_ms": time_ms,
            "finished": 1 if finished else 0, "position": count(body, "position", 1, 999),
            "field": count(body, "field", 1, 999),
            "ref_ms": parse_time_ms(body["ref"], "ref") if body.get("ref") not in (None, "") else None,
            "offs": count(body, "offs", 0, 999), "spins": count(body, "spins", 0, 999),
            "rolls": count(body, "rolls", 0, 999), "hits": count(body, "hits", 0, 999),
            "abs": clean(body, "abs", 20), "tcs": clean(body, "tcs", 20),
            "gears": choice(body, "gears", GEARS), "conditions": clean(body, "conditions", 80),
            "difficulty": clean(body, "difficulty", 80), "focus": clean(body, "focus", 200),
            "rally": rally["id"] if rally else None, "leg": count(body, "leg", 1, 999),
            "penalty_ms": parse_time_ms(body["penalty"], "penalty") if body.get("penalty") not in (None, "") else None,
            "note": clean(body, "note", 600), "who": who, "created": time.time(),
            "step": self.step_of(body, game, car["id"]), "own_setup": self.own_setup(body, car["id"])}
        if not body.get("again") and values["finished"]:
            twin = self.store.one(
                "SELECT id FROM runs WHERE game = ? AND car = ? AND stage = ? AND finished = ? AND time_ms IS ? "
                "AND abs(at - ?) < 43200", (game, car["id"], stage["id"], values["finished"], time_ms, at))
            if twin:
                raise Problem("this run is already recorded as row %d" % twin["id"],
                              "send again=true (command: --again) to record it a second time", 409)
        return self.row("runs", self.store.insert("runs", values))

    def step_for(self, game, car):
        """The plan's first active step of runs that fits a run's game and car, or None. A step whose calendar counts
        seat time, changes or notes is not one a run is driven for."""
        for step in self.store.rows("SELECT id, which FROM plan WHERE status = 'active' AND (game IS NULL OR game = ?) AND "
                                    "(car IS NULL OR car = ?) ORDER BY pos, id", (game, car)):
            if (json.loads(step["which"]) if step["which"] else {}).get("fill", "runs") == "runs":
                return step["id"]
        return None

    def step_of(self, body, game, car):
        """A run's plan step from a request: a step's id, none, or left out for the active step that fits."""
        given = body.get("step")
        if given in (None, ""):
            return self.step_for(game, car)
        if str(given).strip().lower() == "none":
            return None
        return self.row("plan", given)["id"]

    def set_step(self, ident, body):
        """Names the plan step a run was driven for, or none."""
        run = self.row("runs", ident)
        if body.get("step") in (None, ""):
            raise Problem("step is missing", "send step as a plan step's id, or none")
        step = self.step_of(body, run["game"], run["car"])
        self.store.write("UPDATE runs SET step = ? WHERE id = ?", (step, run["id"]))
        return self.row("runs", run["id"])

    def add_seat(self, body, who):
        game = self.game(body)
        try:
            minutes = float(body.get("minutes"))
            if isinstance(body.get("minutes"), bool) or not 0 < minutes <= 600000:
                raise ValueError
        except (TypeError, ValueError):
            raise Problem("minutes %r is not a length of time" % (body.get("minutes"),),
                          "send minutes as a number above 0") from None
        now = time.time()
        seconds = minutes * 60
        if body.get("undated"):
            if body.get("at") not in (None, ""):
                raise Problem("a row cannot be undated and have a time", "send at or undated, not both")
            start = None
        else:
            if minutes > 1440:
                raise Problem("a dated sitting of %g minutes is longer than a day" % minutes,
                              "send undated=true (command: --undated) for a total whose days are not known")
            start = parse_at(body["at"]) if body.get("at") not in (None, "") else now - seconds
            if start + seconds > now + 60:
                raise Problem("this sitting would end in the future", "give its start time with at")
        ident = self.store.insert("seat", {
            "game": game, "start": start, "last_seen": None if start is None else start + seconds,
            "seconds": seconds, "source": choice(body, "source", SEAT_SOURCES) or "manual", "is_open": 0,
            "note": clean(body, "note", 400), "who": who, "created": now})
        return self.row("seat", ident)

    def add_change(self, body, who):
        kind = choice(body, "kind", CHANGE_KINDS, True)
        game = self.game(body, required=False)
        car = None
        if body.get("car") not in (None, ""):
            if not game:
                raise Problem("a car needs its game", "send game with car")
            car = self.resolve("cars", game, body.get("car"))
        at, name = parse_at(body.get("at")), None
        if body.get("new_setup") not in (None, ""):
            if kind != "setup" or not car:
                raise Problem("a new setup needs a change of kind setup with its car", "send kind setup, game and car")
            name = self.setup_name(body, "new_setup", car["id"])
        ident = self.store.insert("changes", {
            "at": at, "kind": kind, "game": game, "car": car["id"] if car else None,
            "area": clean(body, "area", 80, True), "was": clean(body, "was", 120),
            "now": clean(body, "now", 120, True), "why": clean(body, "why", 400), "who": who,
            "created": time.time()})
        change = self.row("changes", ident)
        if name:
            before = self.store.one("SELECT * FROM setups WHERE id = ?", (fitted_at(self.fits().get(car["id"], []), at),))
            values = self.setup_values(before, at, but=ident) if before else []
            made = self.store.insert("setups", {
                "game": game, "car": car["id"], "name": name, "surface": before and before["surface"],
                "sheet": json.dumps(with_value(values, change["area"], change["now"])), "sheet_at": at, "who": who, "created": time.time()})
            self.fit(game, car["id"], made, at, who)
        return change

    def fits(self):
        """For each car, when which setup went in use: rows of time and setup id, oldest first."""
        lines = {}
        for row in self.store.rows("SELECT car, at, setup FROM fitted ORDER BY at, id"):
            lines.setdefault(row["car"], []).append((row["at"], row["setup"]))
        return lines

    def fit(self, game, car, setup, at, who):
        """Puts a setup, or none, in use on a car from a time on."""
        if fitted_at(self.fits().get(car, []), at) != setup:
            self.store.insert("fitted", {"at": at, "game": game, "car": car, "setup": setup, "who": who, "created": time.time()})

    def setup_name(self, body, key, car, but=0):
        name = clean(body, key, 80, True)
        if name.lower() in ("none", "auto"):
            raise Problem("a setup cannot be named %s" % name, "choose another name")
        if self.store.one("SELECT id FROM setups WHERE car = ? AND lower(name) = lower(?) AND id != ?", (car, name, but)):
            raise Problem("that car has a setup named %r already" % name, "choose another name", 409)
        return name

    def setup_ref(self, car, ref):
        """A setup of one car from its id, its name, or text that only one of its names contains. None for the word none."""
        text = str(ref).strip()
        if text.lower() == "none":
            return None
        rows = self.store.rows("SELECT * FROM setups WHERE car = ? ORDER BY name", (car,))
        found = ([row for row in rows if text.isdigit() and row["id"] == int(text)] or [row for row in rows if row["name"].lower() == text.lower()]
                 or [row for row in rows if text and text.lower() in row["name"].lower()])
        if len(found) != 1:
            raise Problem("setup %r %s" % (text, "matches several" if found else "is not known for that car"),
                          "its setups: %s. Or send none" % (", ".join("%d %s" % (row["id"], row["name"]) for row in rows) or "none yet"), 404)
        return found[0]

    def own_setup(self, body, car):
        """What a run row keeps of its setup: None where the setup in use at its time counts, 0 for none, or an id."""
        given = body.get("setup")
        if given in (None, "") or str(given).strip().lower() == "auto":
            return None
        found = self.setup_ref(car, given)
        return found["id"] if found else 0

    def sheet_of(self, given):
        """A setup's values as pairs of area and value, from an object or from lines such as Rear springs: 30 N/mm."""
        if isinstance(given, str):
            lines = [line.strip() for line in given.splitlines() if line.strip()]
            if any(not re.fullmatch(r"[^:]*[^:\s][^:]*:\s*\S.*", line) for line in lines):
                raise Problem("a line of values has no area and value", "write each line as Rear springs: 30 N/mm")
            pairs = [line.split(":", 1) for line in lines]
        elif isinstance(given, dict):
            pairs = list(given.items())
        else:
            raise Problem("values are not understood", "send an object of area and value, or lines such as Rear springs: 30 N/mm")
        if len(pairs) > 100:
            raise Problem("%d values are more than 100" % len(pairs), "keep the ones that differ from the car's standard setup")
        out = []
        for area, value in pairs:
            out = with_value(out, clean({"area": area}, "area", 80, True), clean({"value": value}, "value", 120, True))
        return out

    def setup_values(self, setup, until=None, but=0, line=None, changes=None):
        """A setup's values: those typed, then each setup change of its car made after that while it was in use."""
        values = json.loads(setup["sheet"]) if setup["sheet"] else []
        line = self.fits().get(setup["car"], []) if line is None else line
        if changes is None:
            changes = self.store.rows("SELECT * FROM changes WHERE kind = 'setup' AND car = ? ORDER BY at, id", (setup["car"],))
        for change in changes:
            if (change["id"] != but and (setup["sheet"] is None or change["at"] > setup["sheet_at"]) and (until is None or change["at"] <= until)
                    and fitted_at(line, change["at"]) == setup["id"]):
                values = with_value(values, change["area"], change["now"])
        return values

    def setup_rows(self, rows):
        """Setups with their values, whether and since when each is in use, and how many runs used it."""
        lines, changes, used, now = self.fits(), {}, collections.Counter(), time.time()
        for change in self.store.rows("SELECT * FROM changes WHERE kind = 'setup' AND car IS NOT NULL ORDER BY at, id"):
            changes.setdefault(change["car"], []).append(change)
        for run in self.with_setups(self.store.rows("SELECT id, at, car, own_setup FROM runs")):
            used[run["setup"]] += 1
        for row in rows:
            line = lines.get(row["car"], [])
            row["values"] = self.setup_values(row, line=line, changes=changes.get(row["car"], []))
            row["in_use"] = fitted_at(line, now) == row["id"]
            row["since"] = max(at for at, setup in line if setup == row["id"] and at <= now) if row["in_use"] else None
            row["runs"] = used[row["id"]]
            del row["sheet"], row["sheet_at"]
        return rows

    def with_setups(self, runs):
        """Runs with the setup each one used: its own, or the one in use on its car at its time."""
        lines = self.fits()
        for run in runs:
            run["setup"] = fitted_at(lines.get(run["car"], []), run["at"]) if run["own_setup"] is None else run["own_setup"] or None
        return runs

    def add_setup(self, body, who):
        """A named setup of one car. It is in use from its time on, unless use is false."""
        game = self.game(body)
        car = self.resolve("cars", game, body.get("car"))
        name, at, now = self.setup_name(body, "name", car["id"]), parse_at(body.get("at")), time.time()
        source = self.setup_ref(car["id"], body["from"]) if body.get("from") not in (None, "") else None
        sheet, sheet_at = None, None
        if body.get("values"):
            sheet, sheet_at = self.sheet_of(body["values"]), now
        elif source:
            sheet, sheet_at = self.setup_values(source, at), at
        ident = self.store.insert("setups", {
            "game": game, "car": car["id"], "name": name, "surface": clean(body, "surface", 40) or (source and source["surface"]),
            "sheet": None if sheet is None else json.dumps(sheet), "sheet_at": sheet_at, "note": clean(body, "note", 600), "who": who, "created": now})
        if body.get("use") is not False:
            self.fit(game, car["id"], ident, at, who)
        return self.setup_rows([self.row("setups", ident)])[0]

    def set_setup(self, ident, body):
        """Changes a setup's name, surface, note or values. Values sent are how it stands now."""
        row, values = self.row("setups", ident), {}
        if "name" in body:
            values["name"] = self.setup_name(body, "name", row["car"], row["id"])
        for key, limit in (("surface", 40), ("note", 600)):
            if key in body:
                values[key] = clean(body, key, limit)
        if body.get("values") is not None:
            values.update(sheet=json.dumps(self.sheet_of(body["values"])), sheet_at=time.time())
        if not values:
            raise Problem("nothing to change", "send one or more of name, surface, note and values")
        self.store.write("UPDATE setups SET %s WHERE id = ?" % ", ".join(key + " = ?" for key in values), tuple(values.values()) + (row["id"],))
        return self.setup_rows([self.row("setups", row["id"])])[0]

    def use_setup(self, body, who):
        """Puts one of a car's setups in use from a time on, or none. Runs from then on have it."""
        car = self.resolve("cars", self.game(body), body.get("car"))
        if body.get("setup") in (None, ""):
            raise Problem("setup is missing", "send setup as one of the car's setups, or none")
        setup, at = self.setup_ref(car["id"], body["setup"]), parse_at(body.get("at"))
        self.fit(car["game"], car["id"], setup and setup["id"], at, who)
        return {"car": car["id"], "setup": setup and setup["id"], "name": setup and setup["name"], "at": at}

    def set_run_setup(self, ident, body):
        """Names the setup one run used, or none, or with auto leaves it to the setup in use at its time."""
        run = self.row("runs", ident)
        if body.get("setup") in (None, ""):
            raise Problem("setup is missing", "send setup as one of the car's setups, none, or auto")
        self.store.write("UPDATE runs SET own_setup = ? WHERE id = ?", (self.own_setup(body, run["car"]), run["id"]))
        return self.with_setups([self.row("runs", run["id"])])[0]

    def adopt(self, table, game, placeholder, code, name):
        """Gives a car or stage row known by its figures alone the code of the list entry now found for it.

        A name a person gave stays. A placeholder name becomes the list's name, unless a row of that name exists.
        """
        row = self.store.one("SELECT * FROM %s WHERE game = ? AND code = ?" % table, (game, placeholder))
        if not row or self.store.one("SELECT id FROM %s WHERE game = ? AND code = ?" % table, (game, code)):
            return None
        keep = not re.match(r"(Stage of [0-9.]+ km|Car of [0-9]+ rpm and [0-9]+ gears)$", row["name"])
        taken = self.store.one("SELECT id FROM %s WHERE game = ? AND lower(name) = lower(?) AND id != ?" % table,
                               (game, name, row["id"]))
        self.store.write("UPDATE %s SET code = ?, name = ? WHERE id = ?" % table,
                         (code, row["name"] if keep or taken else name, row["id"]))
        return row["id"]

    def rename(self, table, ident, body):
        """Gives a car or a stage another name. Its runs and what telemetry knows it by stay with it."""
        row, name = self.row(table, ident), clean(body, "name", 80, True)
        if self.store.one("SELECT id FROM %s WHERE game = ? AND lower(name) = lower(?) AND id != ?" % table,
                          (row["game"], name, row["id"])):
            raise Problem("%s is a name in that game already" % name, "choose another name, or log runs under that one", 409)
        self.store.write("UPDATE %s SET name = ? WHERE id = ?" % table, (name, row["id"]))
        if table == "stages" and body.get("location") not in (None, ""):
            self.store.write("UPDATE stages SET location = ? WHERE id = ?", (clean(body, "location", 80), row["id"]))
        return self.row(table, row["id"])

    def set_rally_place(self, ident, body):
        """Records a rally's place among its field, for a result that no save keeps."""
        rally = self.row("rallies", ident)
        place = count(body, "position", 1, 9999)
        if place is None:
            raise Problem("position is missing", "send position as a whole number")
        field = count(body, "field", 1, 9999)
        if field is not None and field < place:
            raise Problem("field %d is smaller than position %d" % (field, place), "correct field or position")
        legs = self.store.one("SELECT count(*) AS n FROM runs WHERE rally = ?", (rally["id"],))["n"]
        note = clean(body, "note", 600)
        self.store.write("UPDATE rallies SET position = ?, field = ?, legs = ?, note = ?, entered = 1 WHERE id = ?",
                         (place, field, legs or None, note if note is not None else rally["note"], rally["id"]))
        return self.with_running(self.row("rallies", rally["id"]))

    def set_run_rally(self, ident, body):
        """Puts a logged run in a rally as a leg, or takes it out with rally none."""
        run = self.row("runs", ident)
        given = body.get("rally")
        if given in (None, "") or str(given).strip().lower() == "none":
            self.store.write("UPDATE runs SET rally = NULL, leg = NULL WHERE id = ?", (run["id"],))
            self.store.write("INSERT OR REPLACE INTO dropped(ext, at) VALUES(?, ?)", ("leg:%d" % run["id"], time.time()))
            return self.row("runs", run["id"])
        rally = self.row("rallies", given)
        if rally["game"] != run["game"]:
            raise Problem("rally %d belongs to game %s" % (rally["id"], rally["game"]),
                          "give a rally of game %s" % run["game"])
        leg = count(body, "leg", 1, 999)
        if leg is None:
            last = self.store.one("SELECT max(leg) AS leg FROM runs WHERE rally = ? AND id != ?", (rally["id"], run["id"]))
            leg = (last["leg"] or 0) + 1
        penalty = run["penalty_ms"]
        if "penalty" in body:
            penalty = parse_time_ms(body["penalty"], "penalty") if body["penalty"] not in (None, "") else None
        self.store.write("UPDATE runs SET rally = ?, leg = ?, penalty_ms = ? WHERE id = ?",
                         (rally["id"], leg, penalty, run["id"]))
        self.store.write("DELETE FROM dropped WHERE ext = ?", ("leg:%d" % run["id"],))
        return self.row("runs", run["id"])

    def set_counts(self, ident, body):
        """Sets a run's offs, spins, rolls and hits as a person counted them, and adds a note to its own."""
        row = self.row("runs", ident)
        values = {key: count(body, key, 0, 999) for key in COUNTS if body.get(key) not in (None, "")}
        if not values:
            raise Problem("no count given", "send one or more of offs, spins, rolls and hits")
        note = clean(body, "note", 600)
        if note:
            values["note"] = (row["note"] + " " + note if row["note"] else note)[:1200]
        self.store.write("UPDATE runs SET %s WHERE id = ?" % ", ".join(key + " = ?" for key in values),
                         tuple(values.values()) + (row["id"],))
        return self.row("runs", row["id"])

    def set_verdict(self, ident, body):
        row = self.row("changes", ident)
        verdict = choice(body, "verdict", VERDICTS + ("none",), True)
        self.store.write("UPDATE changes SET verdict = ?, verdict_note = ?, verdict_at = ? WHERE id = ?",
                         (None if verdict == "none" else verdict, clean(body, "note", 400),
                          None if verdict == "none" else time.time(), row["id"]))
        return self.row("changes", row["id"])

    def which_of(self, which, game):
        """What fills a plan step's calendar: runs, seat time, changes of a kind or notes, and for runs a stage, runs
        (all, finished or clean) and a time to beat, since the step was added or ever. Returns the stored text, or None
        when every part is left at its default."""
        if which in (None, "", {}):
            return None
        if isinstance(which, str):
            try:
                which = json.loads(which)
            except ValueError:
                which = None
        if not isinstance(which, dict):
            raise Problem("which is not an object", "send which as an object of stage, runs, under and since")
        out = {}
        fill = choice(which, "fill", FILLS)
        if fill and fill != "runs":
            out["fill"] = fill
        if fill == "changes" and which.get("kind") not in (None, ""):
            out["kind"] = choice(which, "kind", CHANGE_KINDS)
        if which.get("stage") not in (None, ""):
            if not game:
                raise Problem("a stage needs its game", "send game with which.stage")
            out["stage"] = self.resolve("stages", game, which["stage"])["id"]
        runs = choice(which, "runs", RUN_KINDS)
        if runs and runs != "all":
            out["runs"] = runs
        if which.get("under") not in (None, ""):
            out["under_ms"] = parse_time_ms(which["under"], "which.under")
        elif which.get("under_ms") not in (None, ""):
            out["under_ms"] = count(which, "under_ms", 1, 36000000)
        since = choice(which, "since", SINCE)
        if since == "added":
            out["since"] = since
        return json.dumps(out, separators=(",", ":")) if out else None

    def add_plan(self, body, who):
        game = self.game(body, required=False)
        car = None
        if body.get("car") not in (None, ""):
            if not game:
                raise Problem("a car needs its game", "send game with car")
            car = self.resolve("cars", game, body.get("car"))
        lesson = None
        if body.get("lesson") not in (None, ""):
            lesson = next((item for item in self.library_view()["items"] if item["id"] == body.get("lesson")), None)
            if not lesson:
                raise Problem("library item %r is not known" % body.get("lesson"), "GET /api/library lists each item", 404)
            body = dict({"title": lesson["title"], "drill": lesson["text"], "criterion": lesson.get("criterion"),
                         "which": dict(lesson.get("which") or {}, since="added")},
                        **{key: value for key, value in body.items() if value not in (None, "")})
        last = self.store.one("SELECT max(pos) AS pos FROM plan")["pos"] or 0
        now = time.time()
        ident = self.store.insert("plan", {
            "pos": last + 1, "game": game, "car": car["id"] if car else None,
            "title": clean(body, "title", 120, True), "drill": clean(body, "drill", 600),
            "criterion": clean(body, "criterion", 300), "status": choice(body, "status", STATUSES) or "todo",
            "lesson": lesson["id"] if lesson else None, "which": self.which_of(body.get("which"), game),
            "who": who, "created": now, "changed": now})
        self.step_done(self.row("plan", ident))
        return self.row("plan", ident)

    def step_done(self, step, was=None):
        """Marks a plan step's library item done when the step becomes done, and takes back that step's own mark when
        it stops being done. A mark set by hand stays."""
        if not step["lesson"]:
            return
        if step["status"] == "done" and was != "done":
            self.store.write("INSERT OR IGNORE INTO completions(item, at, plan) VALUES(?, ?, ?)",
                             (step["lesson"], time.time(), step["id"]))
        elif was == "done" and step["status"] != "done":
            self.store.write("DELETE FROM completions WHERE item = ? AND plan = ?", (step["lesson"], step["id"]))

    def mark_done(self, body):
        """Marks a library item done, or not done, by hand."""
        item = next((one for one in self.library_view()["items"] if one["id"] == body.get("item")), None)
        if not item:
            raise Problem("library item %r is not known" % body.get("item"), "GET /api/library lists each item", 404)
        if not isinstance(body.get("done"), bool):
            raise Problem("done is not true or false", "send done as true or false")
        if body["done"]:
            self.store.write("INSERT OR REPLACE INTO completions(item, at, plan) VALUES(?, ?, NULL)", (item["id"], time.time()))
        else:
            self.store.write("DELETE FROM completions WHERE item = ?", (item["id"],))
        return next(one for one in self.library_view()["items"] if one["id"] == item["id"])

    def reset_done(self, body):
        """Clears every done mark of the library, when the request confirms it."""
        if body.get("confirm") != "reset":
            raise Problem("reset not confirmed", 'send confirm as "reset" to clear every done mark')
        cleared = self.store.one("SELECT count(*) AS n FROM completions")["n"]
        self.store.write("DELETE FROM completions")
        return {"cleared": cleared}

    def library_view(self):
        """The library as this panel shows it: included items and a person's own, each in its category or the one
        a person moved it to, with hidden ones marked."""
        places = {row["item"]: row for row in self.store.rows("SELECT * FROM placements")}
        done = {row["item"]: row for row in self.store.rows("SELECT * FROM completions")}
        items = [dict(item) for item in self.library["items"]]
        items += [{"id": "own-%d" % row["id"], "kind": row["kind"], "path": [row["top"], row["sub"]], "level": row["level"],
                   "title": row["title"], "text": row["text"], "criterion": row["criterion"],
                   "which": json.loads(row["which"]) if row["which"] else None, "own": True}
                  for row in self.store.rows("SELECT * FROM lessons ORDER BY id")]
        for item in items:
            place = places.get(item["id"])
            if place and place["top"]:
                item.update(path=[place["top"], place["sub"]], moved=True)
            if place and place["hidden"]:
                item["hidden"] = True
            mark = done.get(item["id"])
            item["done"] = mark["at"] if mark else None
            if mark and mark["plan"]:
                item["done_step"] = mark["plan"]
        return dict(self.library, items=items)

    def lesson_values(self, body, required):
        values = {"kind": choice(body, "kind", tuple(self.library["kinds"]), required),
                  "top": clean(body, "top", 60, required), "sub": clean(body, "sub", 60, required),
                  "level": count(body, "level", 1, 5), "title": clean(body, "title", 120, required),
                  "text": clean(body, "text", 600, required), "criterion": clean(body, "criterion", 300)}
        if "which" in body:
            values["which"] = self.which_of({key: value for key, value in (body["which"] or {}).items() if key != "stage"}
                                            if isinstance(body["which"], dict) else body["which"], None)
        return values

    def add_lesson(self, body, who):
        """Adds an item of a person's own to the library."""
        values = self.lesson_values(body, True)
        values.update(level=values["level"] or 1, who=who, created=time.time())
        ident = self.store.insert("lessons", values)
        return next(item for item in self.library_view()["items"] if item["id"] == "own-%d" % ident)

    def set_lesson(self, ident, body):
        """Changes the fields given of an item of a person's own."""
        if not str(ident).startswith("own-"):
            raise Problem("only items of your own can be edited", "move or hide an included item instead", 409)
        row = self.row("lessons", str(ident)[4:])
        values = {key: value for key, value in self.lesson_values(body, False).items() if key in body and value is not None}
        if "criterion" in body and not values.get("criterion"):
            values["criterion"] = None
        if values:
            self.store.write("UPDATE lessons SET %s WHERE id = ?" % ", ".join(key + " = ?" for key in values),
                             tuple(values.values()) + (row["id"],))
        return next(item for item in self.library_view()["items"] if item["id"] == "own-%d" % row["id"])

    def place(self, body):
        """Moves a library item to another category, back to its own with empty names, or hides or shows it."""
        item = next((one for one in self.library_view()["items"] if one["id"] == body.get("item")), None)
        if not item:
            raise Problem("library item %r is not known" % body.get("item"), "GET /api/library lists each item", 404)
        found = self.store.one("SELECT * FROM placements WHERE item = ?", (item["id"],)) or {"top": None, "sub": None, "hidden": 0}
        top, sub, hidden = found["top"], found["sub"], found["hidden"]
        if "top" in body or "sub" in body:
            top, sub = clean(body, "top", 60), clean(body, "sub", 60)
            if bool(top) != bool(sub):
                raise Problem("a category needs a subcategory", "send top and sub, or both empty to put the item back")
        if "hidden" in body:
            if not isinstance(body["hidden"], bool):
                raise Problem("hidden is not true or false", "send hidden as true or false")
            hidden = int(body["hidden"])
        self.store.write("INSERT OR REPLACE INTO placements(item, top, sub, hidden, changed) VALUES(?, ?, ?, ?, ?)",
                         (item["id"], top, sub, hidden, time.time()))
        return next(one for one in self.library_view()["items"] if one["id"] == item["id"])

    def regimen(self, ident):
        """A regimen as title, text and steps: an included one by its id, or a saved one by its number."""
        shipped = next((one for one in self.library["regimens"] if one["id"] == str(ident)), None)
        if shipped:
            items = {item["id"]: item for item in self.library["items"]}
            return {"title": shipped["title"], "text": shipped["text"], "steps": [
                {"lesson": step, "title": items[step]["title"], "drill": items[step]["text"], "criterion": items[step].get("criterion"),
                 "which": items[step].get("which")}
                for step in shipped["steps"]]}
        row = self.row("regimens", ident)
        return {"title": row["title"], "text": row["text"], "steps": json.loads(row["steps"])}

    def steps_of(self, steps):
        """Steps of a regimen sent in a request, each checked, with library ids that are not known left out."""
        if not isinstance(steps, list) or not 0 < len(steps) <= 60:
            raise Problem("steps is not a list of 1 to 60 steps", "send steps as a list of objects with a title")
        known, out = {item["id"] for item in self.library_view()["items"]}, []
        for step in steps:
            if not isinstance(step, dict):
                raise Problem("a step is not an object", "send each step as an object with a title")
            which = step.get("which")
            if isinstance(which, str):
                try:
                    which = json.loads(which)
                except ValueError:
                    which = None
            which = {key: value for key, value in which.items() if key != "stage"} if isinstance(which, dict) else None
            which = self.which_of(which, None)
            out.append({"lesson": step.get("lesson") if step.get("lesson") in known else None,
                        "title": clean(step, "title", 120, True), "drill": clean(step, "drill", 600),
                        "criterion": clean(step, "criterion", 300), "which": json.loads(which) if which else None})
        return out

    def add_regimen(self, body, who):
        if body.get("plan"):
            rows = self.store.rows("SELECT lesson, title, drill, criterion, which FROM plan ORDER BY pos, id")
            if not rows:
                raise Problem("the plan has no steps", "add steps to the plan first, or send steps")
            steps = [dict(row) for row in rows]
        else:
            steps = body.get("steps")
        ident = self.store.insert("regimens", {"title": clean(body, "title", 120, True), "text": clean(body, "text", 600),
                                               "steps": json.dumps(self.steps_of(steps)), "who": who, "created": time.time()})
        return self.row("regimens", ident)

    def apply_regimen(self, body, who):
        """Adds each step of a regimen to the end of the plan, for a game and car when given."""
        regimen = self.regimen(body.get("regimen"))
        return [self.add_plan(dict({key: value for key, value in step.items() if value is not None},
                                   game=body.get("game"), car=body.get("car")), who) for step in regimen["steps"]]

    def export_regimen(self, ident):
        regimen = self.regimen(ident)
        return {"paceNotes": "regimen", "version": 1, "title": regimen["title"], "text": regimen["text"], "steps": regimen["steps"]}

    def import_regimen(self, body, who):
        doc = body.get("document")
        if isinstance(doc, str):
            try:
                doc = json.loads(doc)
            except ValueError:
                doc = None
        if not isinstance(doc, dict) or doc.get("paceNotes") != "regimen" or doc.get("version") != 1:
            raise Problem("this is not a paceNotes regimen", "send document as a regimen that Export wrote")
        return self.add_regimen({"title": doc.get("title"), "text": doc.get("text"), "steps": doc.get("steps")}, who)

    def set_plan(self, ident, body):
        row = self.row("plan", ident)
        if any(key in body for key in ("game", "car", "which")):
            game = row["game"]
            if "game" in body:
                game = self.game(body, required=False) if body["game"] not in (None, "") else None
            car = row["car"] if game == row["game"] else None
            if "car" in body:
                car = None
                if body["car"] not in (None, ""):
                    if not game:
                        raise Problem("a car needs its game", "send game with car")
                    car = self.resolve("cars", game, body["car"])["id"]
            which = row["which"] if game == row["game"] else None
            if "which" in body:
                which = self.which_of(body["which"], game)
            self.store.write("UPDATE plan SET game = ?, car = ?, which = ?, changed = ? WHERE id = ?",
                             (game, car, which, time.time(), row["id"]))
        if body.get("status") not in (None, ""):
            self.store.write("UPDATE plan SET status = ?, changed = ? WHERE id = ?",
                             (choice(body, "status", STATUSES), time.time(), row["id"]))
            self.step_done(self.row("plan", row["id"]), row["status"])
        if body.get("pos") not in (None, ""):
            order = [item["id"] for item in self.store.rows("SELECT id FROM plan ORDER BY pos, id")]
            order.remove(row["id"])
            order.insert(count(body, "pos", 1, 100000) - 1, row["id"])
            for pos, item in enumerate(order, 1):
                self.store.write("UPDATE plan SET pos = ? WHERE id = ?", (pos, item))
        return self.row("plan", row["id"])

    def add_note(self, body, who):
        game = self.game(body, required=False)
        car = stage = None
        if body.get("car") not in (None, "") or body.get("stage") not in (None, ""):
            if not game:
                raise Problem("a car or stage needs its game", "send game with it")
            car = self.resolve("cars", game, body.get("car"), required=False)
            stage = self.resolve("stages", game, body.get("stage"), required=False)
        ident = self.store.insert("notes", {
            "at": parse_at(body.get("at")), "kind": choice(body, "kind", NOTE_KINDS) or "note",
            "text": clean(body, "text", 1200, True), "game": game, "car": car["id"] if car else None,
            "stage": stage["id"] if stage else None, "who": who, "created": time.time()})
        return self.row("notes", ident)

    def delete(self, body):
        table = clean(body, "table", 20, True)
        if table not in TABLES:
            raise Problem("table %r is not known" % table, "use one of: %s" % ", ".join(TABLES), 404)
        row = self.row(table, body.get("id"))
        users = {"cars": ("runs", "plan", "changes", "notes", "rallies", "setups"), "stages": ("runs", "notes"),
                 "rallies": ("runs",)}.get(table, ())
        for other in users:
            column = table[:-1] if table != "rallies" else "rally"
            used = self.store.one("SELECT count(*) AS n FROM %s WHERE %s = ?" % (other, column), (row["id"],))["n"]
            if used:
                raise Problem("%d rows of %s name this row" % (used, other), "delete those rows first", 409)
        if table == "seat" and row["is_open"]:
            raise Problem("this sitting is still open", "close the game first")
        gone = row.get("ext")
        if table == "seat" and not gone and row["start"] is not None:
            gone = "span:%s:%d:%d" % (row["game"], row["start"], max(row["last_seen"] or 0, row["start"] + row["seconds"]))
        if table == "seat" and row["source"] == "steam-rest":
            gone = "rest:%s" % row["game"]
        if table == "runs" and not gone and row["finished"]:
            gone = "run:%s:%d:%d" % (row["game"], row["time_ms"], row["at"])
        if gone:
            self.store.write("INSERT OR REPLACE INTO dropped(ext, at) VALUES(?, ?)", (gone, time.time()))
        if table == "lessons":
            self.store.write("DELETE FROM completions WHERE item = ?", ("own-%d" % row["id"],))
        if table == "plan":
            self.store.write("UPDATE runs SET step = NULL WHERE step = ?", (row["id"],))
        if table == "setups":
            self.store.write("UPDATE runs SET own_setup = 0 WHERE own_setup = ?", (row["id"],))
            self.store.write("UPDATE fitted SET setup = NULL WHERE setup = ?", (row["id"],))
        if table == "cars":
            self.store.write("DELETE FROM fitted WHERE car = ?", (row["id"],))
        if table == "runs":
            self.store.write("DELETE FROM traces WHERE run = ?", (row["id"],))
            self.store.write("DELETE FROM dropped WHERE ext = ?", ("leg:%d" % row["id"],))
            self.traced.pop(row["id"], None)
            self.slid.pop(row["id"], None)
            self.costed.clear()
        self.store.write("DELETE FROM %s WHERE id = ?" % table, (row["id"],))
        return row

    def record(self, game, ended, capture=None):
        """Stores a run that telemetry saw end: its trace on a matching run, or a new run.

        A stage left before 30 s is no run, unless it had an off, a spin, a roll or a hit.

        A run read back from a kept capture names that capture. Its car and stage then come from the names the
        capture has and from its course.
        """
        store, now = self.store, time.time()
        if not ended["finished"] and ended["time_ms"] < 30000 and not any(ended.get(key) for key in COUNTS):
            return None
        if ended["finished"]:
            twin = store.one("SELECT id FROM runs WHERE game = ? AND finished = 1 AND abs(time_ms - ?) <= 2 AND "
                             "abs(at - ?) < (CASE WHEN source = 'telemetry' THEN 5 ELSE 1800 END) ORDER BY abs(at - ?)",
                             (game, ended["time_ms"], ended["start"], ended["start"]))
        else:
            twin = store.one("SELECT id FROM runs WHERE game = ? AND finished = 0 AND source = 'telemetry' AND "
                             "abs(at - ?) < 5 ORDER BY abs(at - ?)", (game, ended["start"], ended["start"]))
        if not twin and ended["finished"] and ended.get("penalty_ms"):
            twin = self.part_penalty(game, ended)
        names = ended.get("names") or (None, None)
        if twin:
            run = twin["id"]
            self.narrow(game, run, ended)
            if names[0]:
                store.write("UPDATE runs SET heard = ? WHERE id = ? AND heard IS NULL", (names[0], run))
            if names[1]:
                store.write("UPDATE runs SET place = ? WHERE id = ? AND place IS NULL", (names[1], run))
            if ended.get("splits_ms"):
                store.write("UPDATE runs SET splits = ? WHERE id = ? AND splits IS NULL", (json.dumps(ended["splits_ms"]), run))
            if ended.get("offs") is not None:
                store.write("UPDATE runs SET offs = ?, spins = ?, rolls = ?, hits = ? WHERE id = ? AND offs IS NULL AND "
                            "spins IS NULL AND rolls IS NULL AND hits IS NULL",
                            (ended["offs"], ended["spins"], ended["rolls"], ended.get("hits"), run))
            for key in AIDS:
                if ended.get(key):
                    store.write("UPDATE runs SET %s = ? WHERE id = ? AND %s IS NULL" % (key, key), (ended[key], run))
            if ended.get("air_c") is not None:
                store.write("UPDATE runs SET air_c = ? WHERE id = ? AND air_c IS NULL", (ended["air_c"], run))
            if ended.get("length_m"):
                store.write("UPDATE runs SET length_m = ? WHERE id = ? AND length_m IS NULL", (ended["length_m"], run))
        else:
            chosen = None
            if self.importer and not capture:
                saved = self.importer.saved_run(game, ended["time_ms"], ended["start"]) if ended["finished"] else None
                chosen = saved or self.importer.selection(game)
                if chosen and not saved:
                    chosen = (self.car_named(game, names[0]) if names[0] else chosen[0],
                              self.stage_unnamed(game, ended, names[1], chosen[1]))
            sign = ended.get("signature") or {}
            if sign.get("length"):
                km = sign["length"] / 1000
                engine, where, model, shared = self.listed(game, ended)
                if where:
                    self.adopt("stages", game, "length-%d" % round(sign["length"]), "listed-" + " ".join(where), where[1])
                if model:
                    self.adopt("cars", game, "engine-%d-%d-%d" % engine, "listed-" + model, model)
                    self.adopt_shared(game, model, shared)
                stage = self.importer.named("stages", game, "listed-" + " ".join(where) if where else "length-%d" % round(sign["length"]),
                                            where[1] if where else "Stage of %.2f km" % km,
                                            {"km": round(km, 3), "location": where[0] if where else None})
                car = self.importer.named("cars", game, "listed-" + model if model else "engine-%d-%d-%d" % engine,
                                          model or "Car of %d rpm and %d gears" % (engine[0], engine[2]), {})
            elif chosen:
                car, stage = chosen
            else:
                car = self.car_named(game, names[0]) if names[0] else \
                    self.importer.named("cars", game, "UnknownCar", "Unknown car", {})
                stage = self.stage_unnamed(game, ended, names[1]) or (self.place_stage(game, names[1]) if names[1] else
                                                                      self.importer.named("stages", game, "UnknownStage", "Unknown stage", {}))
            whole = (store.one("SELECT km FROM stages WHERE id = ?", (stage,)) or {"km": None})["km"]
            notes = ["" if ended["finished"] else "Left the stage at %s after %.1f km%s." % (
                format_ms(ended["time_ms"]), ended["metres"] / 1000, " of %.1f km" % whole if whole else ""),
                penalty_note(ended) if ended.get("penalty_ms") else "",
                "Lap %d." % ended["lap"] if ended.get("lap") else "",
                "Read back from capture %s." % capture if capture else ""]
            run = store.insert("runs", {
                "at": ended["start"], "game": game, "car": car, "stage": stage,
                "time_ms": ended["time_ms"] if ended["finished"] else None, "finished": 1 if ended["finished"] else 0,
                "penalty_ms": ended.get("penalty_ms") or None,
                "offs": ended.get("offs"), "spins": ended.get("spins"), "rolls": ended.get("rolls"), "hits": ended.get("hits"),
                "abs": ended.get("abs"), "tcs": ended.get("tcs"), "gears": ended.get("gears"), "air_c": ended.get("air_c"),
                "length_m": ended.get("length_m"),
                "splits": json.dumps(ended["splits_ms"]) if ended.get("splits_ms") else None, "source": "telemetry",
                "heard": names[0], "place": names[1],
                "note": " ".join(note for note in notes if note) or None, "who": "telemetry",
                "created": now, "step": None if capture else self.step_for(game, car)})
        marks = None if ended.get("incidents") is None else json.dumps(ended["incidents"])
        wheels, flats = (None if ended.get(key) is None else json.dumps(ended[key]) for key in ("wheels", "flats"))
        if ended["trace"] and not store.one("SELECT run FROM traces WHERE run = ?", (run,)):
            store.insert("traces", {"run": run, "data": recorder.pack(ended["trace"]), "metres": ended["metres"],
                                    "pauses": ended["pauses"], "stops": ended["stops"], "top_kmh": ended["top_kmh"],
                                    "incidents": marks, "wheels": wheels, "flats": flats})
        elif marks is not None and store.one("SELECT run FROM traces WHERE run = ? AND incidents IS NULL", (run,)):
            store.write("UPDATE traces SET incidents = ? WHERE run = ?", (marks, run))
            self.traced.pop(run, None)
            self.slid.pop(run, None)
        if wheels is not None:
            store.write("UPDATE traces SET wheels = ? WHERE run = ? AND wheels IS NULL", (wheels, run))
        if flats is not None:
            store.write("UPDATE traces SET flats = ? WHERE run = ? AND flats IS NULL", (flats, run))
        self.settle_places(game)
        self.settle_cars(game)
        self.measure_stages(game)
        return run

    def listed(self, game, ended):
        """What a run's figures say of its car and stage: engine figures, the stage's place and name, the car's name, and
        names of every car with that engine. Each but the first is None where no list has it."""
        sign = ended.get("signature") or {}
        engine = (round(sign.get("max_rpm") or 0), round(sign.get("idle_rpm") or 0), sign.get("gears") or 0)
        if not sign.get("length") or str(self.games.get(game, {}).get("steam_app")) != DR2_APP:
            return engine, None, None, None
        where = names_dr2.stage(sign["length"], sign.get("start_z"))
        found = names_dr2.cars(*engine, where[0] if where else None, ended.get("drive"))
        return engine, where, " or ".join(found) or None, names_dr2.cars(*engine) or None

    def adopt_shared(self, game, model, shared):
        """Gives the row of cars that share an engine the code of the one car now found, where a person renamed it.

        A row renamed to another of those cars stays as it is, and so does one with all their names.
        """
        joint = " or ".join(shared)
        row = self.store.one("SELECT name FROM cars WHERE game = ? AND code = ?", (game, "listed-" + joint))
        others = {name.lower() for name in shared if name != model} | {joint.lower()}
        if model != joint and row and row["name"].lower() not in others:
            self.adopt("cars", game, "listed-" + joint, "listed-" + model, model)

    def narrow(self, game, run, ended):
        """Moves a logged run from a row that names cars together to the one its telemetry now tells, and deletes that
        row once nothing names it."""
        model, shared = self.listed(game, ended)[2:]
        joint = " or ".join(shared or ())
        row = self.store.one("SELECT cars.id, cars.name FROM runs JOIN cars ON cars.id = runs.car WHERE runs.id = ? AND cars.code = ?",
                             (run, "listed-" + joint))
        if not row or model == joint or row["name"] != joint:
            return
        car = self.importer.named("cars", game, "listed-" + model, model, {})
        self.store.write("UPDATE runs SET car = ? WHERE id = ?", (car, run))
        self.costed.clear()
        if not any(self.store.one("SELECT 1 AS x FROM %s WHERE car = ?" % table, (row["id"],))
                   for table in ("runs", "plan", "changes", "notes", "rallies", "setups", "fitted")):
            self.store.write("DELETE FROM cars WHERE id = ?", (row["id"],))

    def part_penalty(self, game, ended):
        """Takes a penalty out of the time of a telemetry run that was logged with it as driven time, and drops that
        run's splits and trace, which had it too. Returns the run, or None where there is no such run."""
        store = self.store
        run = store.one("SELECT id, stage, car FROM runs WHERE game = ? AND finished = 1 AND source = 'telemetry' AND penalty_ms IS NULL AND "
                        "abs(time_ms - ?) <= 2 AND abs(at - ?) < 5 ORDER BY abs(at - ?)",
                        (game, ended["shown_ms"], ended["start"], ended["start"]))
        if run:
            store.write("UPDATE runs SET time_ms = ?, penalty_ms = ?, splits = NULL, note = COALESCE(note || ' ', '') || ? WHERE id = ?",
                        (ended["time_ms"], ended["penalty_ms"], penalty_note(ended), run["id"]))
            store.write("DELETE FROM traces WHERE run = ?", (run["id"],))
            store.write("UPDATE traces SET costs = NULL WHERE run IN (SELECT id FROM runs WHERE stage = ? AND car = ?)", (run["stage"], run["car"]))
            self.traced.pop(run["id"], None)
            self.slid.pop(run["id"], None)
            self.costed.clear()
        return run

    def car_named(self, game, name):
        """A game's car row for a name that telemetry gives, else a new row.

        The one car that save records confirmed under that name comes first, then a row with that name or code, with
        case and spaces ignored, then the row of earlier runs under that name, which a person may have renamed.
        """
        known = self.cars_heard(game, name)
        if len(known) == 1:
            return known.pop()
        key = re.sub(r"[^a-z0-9]", "", name.lower())
        for row in self.store.rows("SELECT id, name, code FROM cars WHERE game = ? ORDER BY id", (game,)):
            if key in (re.sub(r"[^a-z0-9]", "", row["name"].lower()), re.sub(r"[^a-z0-9]", "", (row["code"] or "").lower())):
                return row["id"]
        earlier = self.store.one("SELECT car FROM runs WHERE game = ? AND heard = ? AND car IN (SELECT id FROM cars WHERE "
                                 "code IS NULL AND who = 'telemetry') ORDER BY at DESC", (game, name))
        if earlier:
            return earlier["car"]
        return self.store.insert("cars", {"game": game, "name": name, "who": "telemetry", "created": time.time()})

    def cars_heard(self, game, name):
        """Cars of runs that a save record joined and that telemetry gave this name."""
        return {row["car"] for row in self.store.rows("SELECT DISTINCT car FROM runs WHERE game = ? AND heard = ? AND "
                                                      "ext LIKE 'save:%'", (game, name))}

    def settle_cars(self, game):
        """Joins each car row that telemetry added to the one car that save records confirmed under its name.

        A row a person renamed stays as it is. Returns the rows joined, each with the car it went to.
        """
        settled = []
        for row in self.store.rows("SELECT * FROM cars WHERE game = ? AND code IS NULL AND who = 'telemetry'", (game,)):
            known = self.cars_heard(game, row["name"]) - {row["id"]}
            if len(known) == 1:
                target = known.pop()
                self.join_car(row, target)
                settled.append((row["id"], target))
        if settled:
            self.costed.clear()
        return settled

    def join_car(self, row, target):
        """Moves everything that names a car row to another car, which takes what it lacks from that row, and deletes the row."""
        store = self.store
        for setup in store.rows("SELECT id, name FROM setups WHERE car = ? AND lower(name) IN "
                                "(SELECT lower(name) FROM setups WHERE car = ?)", (row["id"], target)):
            store.write("UPDATE setups SET name = ? WHERE id = ?", ("%s [%s]" % (setup["name"], row["name"]), setup["id"]))
        for table in ("runs", "plan", "changes", "notes", "rallies", "setups", "fitted"):
            store.write("UPDATE %s SET car = ? WHERE car = ?" % table, (target, row["id"]))
        store.write("UPDATE cars SET drive = coalesce(drive, ?), cls = coalesce(cls, ?), note = coalesce(note, ?) WHERE id = ?",
                    (row["drive"], row["cls"], row["note"], target))
        store.write("DELETE FROM cars WHERE id = ?", (row["id"],))

    def place_stage(self, game, place):
        """A game's stage row for runs at a place named in telemetry, kept under that place when renamed."""
        known = [row["location"] for row in self.store.rows("SELECT DISTINCT location FROM stages WHERE game = ? AND "
                                                            "location IS NOT NULL", (game,))]
        location = next((where for where in known if place.startswith(where + " ")), None)
        return self.importer.named("stages", game, "place-" + place, "Unknown stage at " + place, {"location": location})

    def stage_unnamed(self, game, ended, place, last=None):
        """Stage of a run that no save record names, or None.

        The one stage its place was confirmed on comes first, then the stage of earlier runs on its course. The save's
        last stage comes after those, unless runs confirmed it at other places only: the run is then placed by its place.
        """
        known = self.place_stages(game, place) if place else set()
        if len(known) == 1:
            return known.pop()
        course = self.stage_by_course(game, ended, known)
        if course:
            return course
        if last and place:
            seen = self.stage_places(game, last)
            if seen and place not in seen:
                return self.place_stage(game, place)
        return last

    def settle_places(self, game):
        """Moves runs and notes off each place's placeholder stage once confirmed runs put that place on one stage.

        A placeholder a person renamed stays as it is. A placeholder left empty is deleted. Returns the stages settled.
        """
        settled = []
        for row in self.store.rows("SELECT id, name, code FROM stages WHERE game = ? AND code LIKE 'place-%'", (game,)):
            place = row["code"][len("place-"):]
            if row["name"] != "Unknown stage at " + place:
                continue
            known = self.place_stages(game, place) - {row["id"]}
            if len(known) != 1:
                continue
            target = known.pop()
            self.store.write("UPDATE runs SET stage = ? WHERE stage = ?", (target, row["id"]))
            self.store.write("UPDATE notes SET stage = ? WHERE stage = ?", (target, row["id"]))
            self.store.write("DELETE FROM stages WHERE id = ?", (row["id"],))
            settled.append((row["id"], target))
        if settled:
            self.costed.clear()
        return settled

    def place_stages(self, game, place):
        """Stages of runs at a place that a save record confirmed or a person entered."""
        return {row["stage"] for row in self.store.rows("SELECT DISTINCT stage FROM runs WHERE game = ? AND place = ? AND "
                                                        + CONFIRMED, (game, place))}

    def measure_stages(self, game):
        """Gives each stage without a length the median one of its finished runs that a save record confirmed or a person entered."""
        found = {}
        for row in self.store.rows("SELECT stage, length_m FROM runs WHERE game = ? AND finished = 1 AND length_m IS NOT NULL AND "
                                   "stage IN (SELECT id FROM stages WHERE km IS NULL) AND " + CONFIRMED, (game,)):
            found.setdefault(row["stage"], []).append(row["length_m"])
        for stage, lengths in found.items():
            self.store.write("UPDATE stages SET km = ? WHERE id = ? AND km IS NULL",
                             (round(statistics.median(lengths) / 1000, 3), stage))

    def stage_metres(self, game, place):
        """Length in metres of the one stage confirmed at a place named in telemetry, or None."""
        known = self.place_stages(game, place)
        row = self.store.one("SELECT km FROM stages WHERE id = ?", (known.pop(),)) if len(known) == 1 else None
        return row["km"] * 1000 if row and row["km"] else None

    def stage_places(self, game, stage):
        """Places of runs on a stage that a save record confirmed or a person entered."""
        return {row["place"] for row in self.store.rows("SELECT DISTINCT place FROM runs WHERE game = ? AND stage = ? AND "
                                                        "place IS NOT NULL AND " + CONFIRMED, (game, stage))}

    def stage_by_course(self, game, ended, among=None, near=30.0):
        """Stage of earlier finished runs whose traces start and end within near metres of this run's, or None.

        Each such run must name the same stage, and its trace must be within a tenth of this one's length. Where
        they name several, the one of them in among is taken.
        """
        trace = ended.get("trace") or []
        if not ended["finished"] or len(trace) < 2 or len(trace[0]) < 10 or len(trace[-1]) < 10 or None in (trace[0][8], trace[-1][8]):
            return None
        first, last, found = trace[0][8:10], trace[-1][8:10], set()
        for row in self.store.rows("SELECT r.stage AS stage, t.data AS data FROM traces t JOIN runs r ON r.id = t.run "
                                   "WHERE r.game = ? AND r.finished = 1 AND abs(t.metres - ?) <= ? / 10.0",
                                   (game, ended["metres"], ended["metres"])):
            rows = recorder.unpack(row["data"])
            if len(rows[0]) >= 10 and len(rows[-1]) >= 10 and None not in (rows[0][8], rows[-1][8]) \
                    and math.dist(rows[0][8:10], first) <= near \
                    and math.dist(rows[-1][8:10], last) <= near:
                found.add(row["stage"])
        if among and len(found & among) == 1:
            return (found & among).pop()
        return found.pop() if len(found) == 1 else None

    def trace_of(self, run):
        """A run's trace rows with their figures and its incident marks, or None. The latest 48 read stay in memory."""
        if run in self.traced:
            self.traced.move_to_end(run)
            return self.traced[run]
        found = self.store.one("SELECT * FROM traces WHERE run = ?", (run,))
        if not found:
            return None
        rows = recorder.unpack(found["data"])
        figures = {"metres": found["metres"], "pauses": found["pauses"], "stops": found["stops"],
                   "top_kmh": found["top_kmh"], "step": found["step"]}
        figures.update(json.loads(found["figures"]) if found["figures"] else recorder.measures(rows) or {})
        self.traced[run] = (rows, figures, json.loads(found["incidents"]) if found["incidents"] else [])
        while len(self.traced) > TRACES_HELD:
            self.traced.popitem(last=False)
        return self.traced[run]

    def wheel_marks(self, run, key):
        """Each wheel of a run that stopped turning (key wheels) or whose tyre was flat (key flats), with its stage clock
        and the distances where that began and ended, or None where telemetry has nothing to tell it by."""
        found = self.store.one("SELECT %s FROM traces WHERE run = ?" % key, (run,))
        if not found or found[key] is None:
            return None
        return [{"wheel": wheel, "clock": clock, "metres": metres, "to": to} for clock, wheel, metres, to in json.loads(found[key])]

    def marked(self):
        """Runs whose traces have incident marks."""
        return {row["run"] for row in self.store.rows("SELECT run FROM traces WHERE incidents IS NOT NULL AND incidents != '[]'")}

    def costs(self, run):
        """Seconds lost to each marked incident of a run, against the fastest other finished run of its stage and car
        that has a trace, or against its own speed before each incident where no such run exists. None without marks.
        Each result is kept with its trace until its reference or its marks change.
        """
        kept = self.store.one("SELECT incidents, costs FROM traces WHERE run = ?", (run["id"],))
        marks = json.loads(kept["incidents"]) if kept and kept["incidents"] else []
        if not marks:
            return None
        ref = self.store.one("SELECT runs.id, runs.at, runs.time_ms FROM runs JOIN traces ON traces.run = runs.id WHERE runs.stage = ? "
                             "AND runs.car = ? AND runs.finished = 1 AND runs.id != ? ORDER BY runs.time_ms, runs.at LIMIT 1",
                             (run["stage"], run["car"], run["id"]))
        key = [ref and ref["id"], marks]
        if run["id"] in self.costed and self.costed[run["id"]][0] == key:
            return self.costed[run["id"]][1]
        saved = json.loads(kept["costs"]) if kept["costs"] else None
        if saved and saved.get("key") == key:
            doc = saved["doc"]
        else:
            items = recorder.incident_costs(self.trace_of(run["id"])[0], marks, self.trace_of(ref["id"])[0] if ref else None)
            doc = {"against": dict(ref) if ref else None, "items": items, "seconds": round(sum(item["seconds"] for item in items), 1)}
            self.store.keep("UPDATE traces SET costs = ? WHERE run = ?", (json.dumps({"key": key, "doc": doc}), run["id"]))
        self.costed[run["id"]] = (key, doc)
        return doc

    def trace(self, ident):
        run = self.row("runs", ident)
        found = self.trace_of(run["id"])
        if not found:
            raise Problem("run %d has no trace" % run["id"], "traces come from telemetry of runs driven with it on", 404)
        doc = {"run": run["id"],
               "columns": ["metres", "clock", "speed_kmh", "throttle", "brake", "steer", "gear", "rpm", "x", "z", "slip"],
               "rows": found[0]}
        doc.update(found[1])
        doc["incidents"] = self.costs(run)
        doc["wheels"], doc["flats"] = self.wheel_marks(run["id"], "wheels"), self.wheel_marks(run["id"], "flats")
        return doc

    def heat(self, query):
        """Every traced run of one stage in one car, stretch by stretch: where time is lost against the best of them."""
        stage, car = self.row("stages", query.get("stage")), self.row("cars", query.get("car"))
        runs = self.store.rows("SELECT id, time_ms, finished FROM runs WHERE stage = ? AND car = ? ORDER BY at, id",
                               (stage["id"], car["id"]))
        traced = [(run, self.trace_of(run["id"])) for run in runs]
        traced = [(run, found[0]) for run, found in traced if found]
        done = [(run, rows) for run, rows in traced if run["finished"]]
        best = min(done, key=lambda pair: pair[0]["time_ms"]) if done else None
        key = (best[0]["id"] if best else None, tuple(run["id"] for run, _ in traced))
        if self.aligned.get((stage["id"], car["id"]), (None,))[0] != key:
            placed = [(run, [[row[0], row[1], row[10] if len(row) > 10 else None] for row in rows]) for run, rows in traced]
            if best and all(len(row) >= 10 and row[8] is not None for _, rows in traced for row in rows):
                placed = [(run, [[mark, row[1], row[10] if len(row) > 10 else None] for mark, row in zip(recorder.along(rows, best[1]), rows)])
                          for run, rows in traced]
            self.aligned[(stage["id"], car["id"])] = (key, placed)
            while len(self.aligned) > 4:
                self.aligned.popitem(last=False)
        self.aligned.move_to_end((stage["id"], car["id"]))
        placed = self.aligned[(stage["id"], car["id"])][1]
        parts = recorder.stretches([rows for _, rows in placed])
        for part in parts:
            part["slip"] = recorder.typical_slip([rows for _, rows in placed], part["from"], part["to"])
        gain = None
        if parts and best:
            mine = next(rows for run, rows in placed if run["id"] == best[0]["id"])
            marks = [row[0] for row in mine]
            gain = round(1000 * sum(recorder.clock_at(mine, marks, part["to"]) - recorder.clock_at(mine, marks, part["from"]) - part["best"]
                                    for part in parts if part["best"] is not None and marks[0] <= part["from"] + 10 and marks[-1] >= part["to"] - 10))
            gain = max(0, gain)
        marked = {"wheels": [], "flats": []}
        for run, rows in placed:
            for key, found in marked.items():
                for mark in self.wheel_marks(run["id"], key) or ():
                    near = max(0, bisect.bisect_right([row[1] for row in rows], mark["clock"]) - 1)
                    found.append({"run": run["id"], "wheel": mark["wheel"], "metres": rows[near][0]})
        for found in marked.values():
            found.sort(key=lambda mark: mark["metres"])
        return {"stage": stage["id"], "car": car["id"], "runs": len(traced), "finished": len(done), **marked,
                "size": recorder.STRETCH_M, "best_ms": best[0]["time_ms"] if best else None,
                "best_run": best[0]["id"] if best else None, "gain_ms": gain, "stretches": parts}

    def sliding(self, trace):
        """Share of a trace driven with the car over 10 degrees from its direction of travel, kept while the trace stays as it is."""
        kept = self.slid.get(trace["run"])
        if not kept or kept[0] != trace["size"]:
            kept = self.slid[trace["run"]] = (trace["size"], self.trace_of(trace["run"])[1].get("sliding"))
        return kept[1]

    def by_setup(self, query=None):
        """Stages that a car drove with two or more setups, latest first, and its runs there by setup, first driven first.

        Runs from before a car's setups had names count as one setup without a name. Query may name a game, a car and a stage.
        """
        query = query or {}
        game = self.game(query) if any(query.get(key) for key in ("game", "car", "stage")) else None
        car = self.resolve("cars", game, query.get("car"), required=False) if game else None
        stage = self.resolve("stages", game, query.get("stage"), required=False) if game else None
        names = {row["id"]: row["name"] for row in self.store.rows("SELECT id, name FROM setups")}
        traces = {row["run"]: row for row in self.store.rows("SELECT run, top_kmh, length(data) AS size FROM traces")}
        found = {}
        for run in self.with_setups(self.store.rows("SELECT * FROM runs WHERE car IN (SELECT car FROM setups) ORDER BY at, id")):
            if (not game or run["game"] == game) and (not car or run["car"] == car["id"]) and (not stage or run["stage"] == stage["id"]):
                found.setdefault((run["car"], run["stage"]), {}).setdefault(run["setup"], []).append(run)
        out = []
        for (car_id, stage_id), groups in found.items():
            if len(groups) < 2:
                continue
            rows = []
            for setup, runs in groups.items():
                times = [run["time_ms"] for run in runs if run["finished"]]
                counted = [run for run in runs if any(run[key] is not None for key in COUNTS)]
                traced = [traces[run["id"]] for run in runs if run["id"] in traces]
                slid = [share for share in map(self.sliding, traced) if share is not None]
                rows.append({
                    "setup": setup, "name": names.get(setup), "runs": len(runs), "finished": len(times), "counted": len(counted),
                    "clean": sum(1 for run in counted if run["finished"] and not any(run[key] for key in COUNTS)),
                    "best_ms": min(times, default=None), "median_ms": round(statistics.median(times)) if times else None,
                    "sliding": round(statistics.median(slid), 4) if slid else None,
                    "top_kmh": max((trace["top_kmh"] for trace in traced if trace["top_kmh"] is not None), default=None),
                    "start": runs[0]["at"], "last": runs[-1]["at"]})
            out.append({"car": car_id, "stage": stage_id, "setups": rows})
        out.sort(key=lambda row: max(one["last"] for one in row["setups"]), reverse=True)
        return out

    def cars_on(self, ident):
        """One stage's runs by car, fastest car first: runs, finished runs, best and latest time, the gap from the
        fastest car's best, traced runs, and seconds lost to marked incidents.
        """
        stage = self.row("stages", ident)
        runs = self.store.rows("SELECT runs.*, cars.name AS car_name, cars.drive AS car_drive FROM runs JOIN cars ON "
                               "cars.id = runs.car WHERE runs.stage = ? ORDER BY runs.at, runs.id", (stage["id"],))
        cars, traced = {}, {row["run"] for row in self.store.rows("SELECT run FROM traces")}
        for run in runs:
            cars.setdefault(run["car"], []).append(run)
        out = []
        for car, mine in cars.items():
            done = [run for run in mine if run["finished"]]
            best = min(done, key=lambda run: (run["time_ms"], run["at"])) if done else None
            costs = [self.costs(run) for run in mine]
            out.append({"car": car, "name": mine[0]["car_name"], "drive": mine[0]["car_drive"], "runs": len(mine),
                        "finished": len(done), "best_ms": best and best["time_ms"], "best_run": best and best["id"],
                        "best_at": best and best["at"], "latest_ms": done[-1]["time_ms"] if done else None,
                        "traced": sum(1 for run in mine if run["id"] in traced),
                        "lost_s": round(sum(cost["seconds"] for cost in costs if cost), 1) if any(costs) else None})
        fastest = min((row["best_ms"] for row in out if row["best_ms"] is not None), default=None)
        for row in out:
            row["gap_ms"] = row["best_ms"] - fastest if row["best_ms"] is not None else None
        out.sort(key=lambda row: (row["best_ms"] is None, row["best_ms"] or 0, row["name"]))
        return {"stage": stage["id"], "name": stage["name"], "game": stage["game"], "cars": out}

    def splits(self, ident, car=None):
        """Sector times of one stage's finished runs with splits, in one car or in all: each run's sectors, the best of
        each sector, what the best sectors add up to, and each car's best sectors. Runs count only with the number of
        splits that most of the stage's runs have.
        """
        stage = self.row("stages", ident)
        chosen = self.resolve("cars", stage["game"], car) if car not in (None, "") else None
        runs = self.store.rows("SELECT runs.id, runs.at, runs.car, cars.name AS car_name, runs.time_ms, runs.splits FROM runs "
                               "JOIN cars ON cars.id = runs.car WHERE runs.stage = ? AND runs.finished = 1 AND runs.splits IS NOT NULL"
                               + (" AND runs.car = ?" if chosen else "") + " ORDER BY runs.at, runs.id",
                               (stage["id"], chosen["id"]) if chosen else (stage["id"],))
        found = []
        for run in runs:
            try:
                cut = [int(ms) for ms in json.loads(run["splits"])]
            except (ValueError, TypeError):
                continue
            marks = [0] + cut + [run["time_ms"]]
            if cut and all(b > a for a, b in zip(marks, marks[1:])):
                found.append(dict(run, splits=cut, sectors=[b - a for a, b in zip(marks, marks[1:])]))
        sizes = [len(run["splits"]) for run in found]
        points = max(set(sizes), key=lambda size: (sizes.count(size), size)) if sizes else 0
        found = [run for run in found if len(run["splits"]) == points]
        doc = {"stage": stage["id"], "name": stage["name"], "car": chosen and chosen["id"], "points": points, "runs": found,
               "best": None, "ideal_ms": None, "best_ms": None, "gain_ms": None, "cars": []}
        if not found:
            return doc

        def best_of(rows):
            best = [min(run["sectors"][i] for run in rows) for i in range(points + 1)]
            fastest = min(run["time_ms"] for run in rows)
            return best, sum(best), fastest

        doc["best"], doc["ideal_ms"], doc["best_ms"] = best_of(found)
        doc["gain_ms"] = doc["best_ms"] - doc["ideal_ms"]
        for car_id in sorted({run["car"] for run in found}):
            rows = [run for run in found if run["car"] == car_id]
            best, ideal, fastest = best_of(rows)
            doc["cars"].append({"car": car_id, "name": rows[0]["car_name"], "runs": len(rows), "best": best, "ideal_ms": ideal,
                                "best_ms": fastest})
        doc["cars"].sort(key=lambda row: row["ideal_ms"])
        return doc

    def source_keys(self):
        """Game files the panel reads, as (key, label)."""
        saves = [(game["id"] + ".save", game["name"] + " save") for game in self.config["games"]
                 if (game.get("save") or {}).get("kind") == "acr-gvas"]
        return saves + [("steam_logs", "Steam process logs"), ("steam_localconfig", "Steam play time")]

    def sources_given(self):
        try:
            with open(os.path.join(self.state_folder(), "sources.json"), encoding="utf-8") as fh:
                found = json.load(fh)
            return {key: value for key, value in found.items() if isinstance(value, str) and value} if isinstance(found, dict) else {}
        except (OSError, ValueError, TypeError):
            return {}

    def resolve_source(self, key, given=None):
        """A game file's path and where it came from: set on the page, named in config, or found in a Steam folder.
        A path set on the page is used whether or not it is there, so a wrong one shows as wrong."""
        given = given if given is not None else self.sources_given().get(key)
        if given:
            return os.path.expanduser(given), "page"
        save = key.endswith(".save")
        game = next((one for one in self.config["games"] if one["id"] + ".save" == key), None) if save else None
        if not save and self.config.get(key) == "":
            return None, "off"
        configured = os.path.expanduser((game.get("save") or {}).get("path", "") if game else self.config.get(key) or "")
        if configured and (os.path.isfile(configured) if save else glob.glob(configured)):
            default = next((one for one in DEFAULT_CONFIG["games"] if one["id"] + ".save" == key), {}).get("save", {}).get("path") \
                if save else DEFAULT_CONFIG.get(key)
            return configured, "usual" if default and os.path.expanduser(default) == configured else "config"
        roots = imports.steam_roots(self.home) if self.home else []
        if save:
            found = imports.find_save(game.get("steam_app"), roots)
        else:
            found = imports.find_in_roots(roots, {"steam_logs": "logs/gameprocess_log*.txt",
                                                  "steam_localconfig": "userdata/*/config/localconfig.vdf"}[key])
        return (found, "found") if found else (configured or None, None)

    def source_path(self, key):
        return self.resolve_source(key)[0]

    def source_status(self, key, given=None):
        """One game file: its path, where it came from, whether the panel can read it, and what it found there."""
        label = dict(self.source_keys())[key]
        path, origin = self.resolve_source(key, given)
        status = {"key": key, "label": label, "path": path, "from": origin, "set": bool(given or self.sources_given().get(key)),
                  "ok": False, "detail": "off in the config" if origin == "off" else "not found"}
        day = lambda at: time.strftime("%d %b %Y", time.localtime(at))
        if key.endswith(".save"):
            try:
                with open(path or "", "rb") as fh:
                    data = fh.read()
            except OSError:
                return status
            if data[:4] != b"GVAS":
                return dict(status, detail="not a save this panel reads")
            records = imports.acr_records(data)
            return dict(status, ok=True, detail="%d stage records" % len(records) + (
                ", latest %s" % day(max(one["at"] for one in records)) if records else ""))
        files = sorted(glob.glob(path or ""))
        if not files:
            return status
        if key == "steam_logs":
            apps = {str(game["steam_app"]): game["id"] for game in self.config["games"] if game.get("steam_app")}
            sessions = imports.steam_sessions(files, apps)
            return dict(status, ok=True, detail="%d log files, %d sittings of these games" % (len(files), len(sessions))
                        + (", latest %s" % day(sessions[-1][1]) if sessions else ""))
        played = [game["name"] for game in self.games.values() if self.steam().get(game["id"])] if given is None else []
        return dict(status, ok=True, detail="play time of " + " and ".join(played) if played else "found")

    def sources(self):
        """Every game file the panel reads, and the Steam folders and libraries it looked in."""
        roots = imports.steam_roots(self.home) if self.home else []
        return {"sources": [self.source_status(key) for key, _ in self.source_keys()],
                "steam": {"folders": roots, "libraries": imports.steam_libraries(roots)}}

    def set_source(self, body):
        """Sets the path of one game file, or with path empty or auto goes back to finding it. With dry, says what is
        there and changes nothing."""
        key = body.get("key")
        if key not in dict(self.source_keys()):
            raise Problem("game file %r is not known" % key, "send key as one of: %s" % ", ".join(k for k, _ in self.source_keys()))
        path = body.get("path")
        if path is not None and not isinstance(path, str):
            raise Problem("path is not text", "send path as a file path, or auto")
        path = (path or "").strip()
        path = "" if path.lower() == "auto" else path
        if body.get("dry") is True:
            return self.source_status(key, path or None)
        folder = self.state_folder()
        if not folder:
            raise Problem("this panel has no state folder", "run the service with its state folder", 409)
        given = self.sources_given()
        if path:
            given[key] = path
        else:
            given.pop(key, None)
        os.makedirs(folder, mode=0o700, exist_ok=True)
        target = os.path.join(folder, "sources.json")
        with open(target + ".new", "w", encoding="utf-8") as fh:
            json.dump(given, fh)
        os.replace(target + ".new", target)
        if self.importer:
            self.importer.save_stamp.clear()
        self.steam_cache = (0.0, {})
        return self.sources()

    def state_folder(self):
        found = self.paths.get("database") or self.timing_path
        return os.path.dirname(found) if found else None

    def capture_folder(self):
        if self.telemetry and self.telemetry.folder:
            return self.telemetry.folder
        return os.path.join(self.state_folder(), "captures") if self.state_folder() else None

    def kept(self):
        """What is kept for how long: storage.json beside the database, over the defaults."""
        found = {}
        try:
            with open(os.path.join(self.state_folder(), "storage.json"), encoding="utf-8") as fh:
                found = json.load(fh)
        except (OSError, ValueError, TypeError):
            pass
        return self.ageing_of(found if isinstance(found, dict) else {}, strict=False)

    def ageing_of(self, body, base=None, strict=True):
        """Keeping settings from a request over base: a refused value raises, or is left at base when strict is off."""
        out = dict(AGEING, **(base or {}))
        out.setdefault("keep_mb", None)

        def take(key, check):
            if key not in body:
                return
            value = body[key]
            try:
                out[key] = check(value)
            except (ValueError, TypeError):
                if strict:
                    raise Problem("%s %r is not usable" % (key, value), "see GET /api for what %s takes" % key) from None

        def days(value):
            if value in (None, "", "never"):
                return None
            if isinstance(value, bool) or int(value) != float(value) or not AGE_DAYS[0] <= int(value) <= AGE_DAYS[1]:
                raise ValueError
            return int(value)

        def flag(value):
            if not isinstance(value, bool):
                raise ValueError
            return value

        def keep_mb(value):
            if value is None:
                return None
            if isinstance(value, bool) or int(value) != float(value) or not KEEP_MB[0] <= int(value) <= KEEP_MB[1]:
                raise ValueError
            return int(value)

        def step(value):
            if int(value) not in TRACE_STEPS:
                raise ValueError
            return int(value)

        def names(value):
            if not isinstance(value, list) or not all(isinstance(name, str) and CAPTURE_NAME.match(name) for name in value):
                raise ValueError
            return sorted(set(value))

        for key, check in (("keep_mb", keep_mb), ("capture_days", days), ("trace_days", days), ("trace_step", step),
                           ("keep_best", flag), ("keep_incidents", flag), ("pinned", names)):
            take(key, check)
        return out

    def save_kept(self, settings):
        folder = self.state_folder()
        if not folder:
            raise Problem("this panel has no state folder", "run the service with its state folder", 409)
        os.makedirs(folder, mode=0o700, exist_ok=True)
        path = os.path.join(folder, "storage.json")
        with open(path + ".new", "w", encoding="utf-8") as fh:
            json.dump({key: value for key, value in settings.items() if value is not None}, fh)
        os.replace(path + ".new", path)

    def apply_captures(self, settings):
        keep = self.keep_mb(settings)
        if self.telemetry:
            self.telemetry.keep(keep, settings["capture_days"], settings["pinned"])
        elif self.capture_folder() and os.path.isdir(self.capture_folder()):
            telemetry.trim(self.capture_folder(), keep, days=settings["capture_days"], pinned=set(settings["pinned"]))

    def keep_mb(self, settings=None):
        """Megabytes of capture files kept: the limit set on the page, or the config's."""
        kept = (settings or self.kept())["keep_mb"]
        return kept if kept is not None else (self.config.get("telemetry") or {}).get("keep_mb", 2000)

    def thin_traces(self, settings, apply, now=None):
        """Traces of runs older than trace_days, at one row per trace_step metres: their count and the bytes saved.
        A stage and car's fastest run, and runs with incident marks, keep their whole traces where settings say so.
        Each trace keeps the figures of its whole rows."""
        done = {"traces": 0, "saved": 0}
        if not settings["trace_days"]:
            return done
        cut, step = (now or time.time()) - settings["trace_days"] * 86400, settings["trace_step"]
        best = {}
        for row in self.store.rows("SELECT id, stage, car FROM runs WHERE finished = 1 ORDER BY time_ms, at, id"):
            best.setdefault((row["stage"], row["car"]), row["id"])
        found = self.store.rows("SELECT traces.run, traces.incidents, traces.figures, length(traces.data) AS size FROM traces "
                                "JOIN runs ON runs.id = traces.run WHERE runs.at < ? AND (traces.step IS NULL OR traces.step < ?)",
                                (cut, step))
        keep = set(best.values()) if settings["keep_best"] else set()
        for row in found:
            if row["run"] in keep or (settings["keep_incidents"] and row["incidents"] not in (None, "", "[]")):
                continue
            rows = recorder.unpack(self.store.one("SELECT data FROM traces WHERE run = ?", (row["run"],))["data"])
            packed = recorder.pack(recorder.thin(rows, step))
            done["traces"] += 1
            done["saved"] += max(0, row["size"] - len(packed))
            if apply:
                figures = row["figures"] or json.dumps(recorder.measures(rows))
                self.store.write("UPDATE traces SET data = ?, step = ?, figures = ?, costs = NULL WHERE run = ?",
                                 (packed, step, figures, row["run"]))
                self.traced.pop(row["run"], None)
                self.costed.pop(row["run"], None)
        if apply and done["traces"]:
            self.aligned.clear()
        return done

    def captures_past(self, settings, now=None):
        """Capture files that the age limit removes now: their count and bytes."""
        folder, done = self.capture_folder(), {"files": 0, "bytes": 0}
        if not settings["capture_days"] or not folder or not os.path.isdir(folder):
            return done
        writing = {listener.capture.path for listener in (self.telemetry.listeners.values() if self.telemetry else ())
                   if listener.capture and listener.capture.file is not None}
        cut = (now or time.time()) - settings["capture_days"] * 86400
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            if CAPTURE_NAME.match(name) and name not in settings["pinned"] and path not in writing and os.path.getmtime(path) < cut:
                done["files"] += 1
                done["bytes"] += os.path.getsize(path)
        return done

    def set_ageing(self, body):
        """Sets how long captures and whole traces are kept. With dry, says what that removes and thins now, and
        changes nothing."""
        settings = self.ageing_of(body, self.kept())
        plan = {"captures": self.captures_past(settings), "traces": self.thin_traces(settings, False)}
        if body.get("dry") is True:
            return {"settings": settings, "now": plan}
        self.save_kept(settings)
        self.apply_captures(settings)
        self.thin_traces(settings, True)
        return dict(self.storage(), done=plan)

    def set_pin(self, body):
        """Keeps one capture past every limit, or lets it go."""
        self.capture_file(body.get("name"))
        if not isinstance(body.get("kept"), bool):
            raise Problem("kept is not true or false", "send kept as true or false")
        settings = self.kept()
        settings["pinned"] = sorted((set(settings["pinned"]) | {body["name"]}) if body["kept"] else (set(settings["pinned"]) - {body["name"]}))
        self.save_kept(settings)
        self.apply_captures(settings)
        return self.storage()

    def age_now(self):
        """Thins whole traces past their age, as storage.json says."""
        return self.thin_traces(self.kept(), True)

    def storage(self):
        """Where the panel keeps its data, how large each part is, and how much of the capture limit is in use."""
        def size(path):
            return os.path.getsize(path) if path and os.path.isfile(path) else None
        database, folder = self.paths.get("database"), self.capture_folder()
        files = []
        if folder and os.path.isdir(folder):
            for name in os.listdir(folder):
                path = os.path.join(folder, name)
                if CAPTURE_NAME.match(name) and os.path.isfile(path):
                    files.append({"name": name, "game": name.split("-")[0], "bytes": os.path.getsize(path),
                                  "at": os.path.getmtime(path)})
        files.sort(key=lambda row: row["at"], reverse=True)
        settings = self.kept()
        for row in files:
            row["kept"] = row["name"] in settings["pinned"]
        total, keep = sum(row["bytes"] for row in files), self.keep_mb(settings)
        traces = self.store.one("SELECT count(*) AS n, coalesce(sum(length(data)), 0) AS size, "
                                "sum(CASE WHEN step IS NOT NULL THEN 1 ELSE 0 END) AS thin FROM traces")
        rows = {table: self.store.one("SELECT count(*) AS n FROM %s" % table)["n"] for table in TABLES + ("traces", "completions")}
        state = self.state_folder()
        kept = os.path.join(state, "backups") if state else None
        backups = sorted(({"name": name, "bytes": os.path.getsize(os.path.join(kept, name)), "at": os.path.getmtime(os.path.join(kept, name))}
                          for name in (os.listdir(kept) if kept and os.path.isdir(kept) else ()) if KEPT_NAME.match(name)),
                         key=lambda row: row["at"], reverse=True)
        others = [("Settings", self.paths.get("timing")), ("Config", self.paths.get("config")),
                  ("Keeping", os.path.join(state, "storage.json") if state else None)]
        return {"folder": state,
                "database": {"path": database, "rows": rows,
                             "bytes": sum(size(path) or 0 for path in (database, database + "-wal")) if database else None},
                "captures": {"path": folder, "bytes": total, "files": files, "keep_mb": keep, "share": total / (keep * 1e6),
                             "range_mb": list(KEEP_MB)},
                "files": [{"name": name, "path": path, "bytes": size(path)} for name, path in others if path],
                "backups": {"path": kept, "files": backups},
                "traces": {"count": traces["n"], "bytes": traces["size"], "thinned": traces["thin"] or 0},
                "ageing": dict(settings, range_days=list(AGE_DAYS), steps=list(TRACE_STEPS))}

    def set_keep(self, body):
        """Sets the megabytes of capture files kept, and removes the oldest files above it now."""
        keep = count(body, "keep_mb", *KEEP_MB)
        if keep is None:
            raise Problem("keep_mb is missing", "send keep_mb as a whole number of megabytes from %d to %d" % KEEP_MB)
        settings = dict(self.kept(), keep_mb=keep)
        self.save_kept(settings)
        self.apply_captures(settings)
        return self.storage()

    def backup_file(self, folder, name, captures=False):
        """Writes a backup archive and returns its path: a copy of the database, the Settings intervals, the capture
        limit and the config, with the captures where asked except one still being written."""
        state = self.state_folder()
        if not state:
            raise Problem("this panel has no state folder", "run the service with its state folder", 409)
        os.makedirs(folder, mode=0o700, exist_ok=True)
        path = os.path.join(folder, name)
        writing = {listener.capture.path for listener in (self.telemetry.listeners.values() if self.telemetry else ())
                   if listener.capture and listener.capture.file is not None}
        with tempfile.TemporaryDirectory(dir=state) as work:
            copy = os.path.join(work, "pace-notes.db")
            self.store.snapshot(copy)
            manifest = json.dumps({"paceNotes": "backup", "version": 1, "made": time.time(), "panel": self.version,
                                   "captures": bool(captures)}).encode("utf-8")
            with tarfile.open(path + ".part", "w:gz", compresslevel=6) as tar:
                info = tarfile.TarInfo("manifest.json")
                info.size, info.mtime = len(manifest), int(time.time())
                tar.addfile(info, io.BytesIO(manifest))
                tar.add(copy, "pace-notes.db")
                for member, source in (("timing.json", self.paths.get("timing")), ("storage.json", os.path.join(state, "storage.json")),
                                       ("config.json", self.paths.get("config"))):
                    if source and os.path.isfile(source):
                        tar.add(source, member)
                if captures and self.capture_folder() and os.path.isdir(self.capture_folder()):
                    for entry in sorted(os.listdir(self.capture_folder())):
                        source = os.path.join(self.capture_folder(), entry)
                        if CAPTURE_NAME.match(entry) and source not in writing:
                            tar.add(source, "captures/" + entry)
        os.replace(path + ".part", path)
        os.chmod(path, 0o600)
        return path

    def restore(self, archive):
        """Takes a backup archive in place of the panel's data: its database, Settings intervals and capture limit,
        and the captures this panel lacks. The data before is first kept as a backup in backups/. The config stays."""
        def refuse(why):
            raise Problem("this is not a paceNotes backup: %s" % why, "send a .tar.gz file that Export backup wrote")
        state = self.state_folder()
        try:
            tar = tarfile.open(archive, "r:gz")
        except (tarfile.TarError, OSError, EOFError):
            refuse("it is not a gzip tar file")
        with tar, tempfile.TemporaryDirectory(dir=state) as work:
            members = {}
            try:
                for member in tar.getmembers():
                    if member.isdir():
                        continue
                    if not member.isfile() or not (member.name in BACKUP_FILES or (member.name.startswith("captures/")
                                                                                  and CAPTURE_NAME.match(member.name[9:]))):
                        refuse("it has %r, which a backup never has" % member.name)
                    members[member.name] = member
                read = lambda name: json.loads(tar.extractfile(members[name]).read().decode("utf-8")) if name in members else None
                manifest = read("manifest.json")
                if not isinstance(manifest, dict) or manifest.get("paceNotes") != "backup" or manifest.get("version") != 1:
                    refuse("it has no paceNotes manifest of version 1")
                if "pace-notes.db" not in members:
                    refuse("it has no database")
                timing, kept = read("timing.json"), read("storage.json")
                copy = os.path.join(work, "pace-notes.db")
                with open(copy, "wb") as fh:
                    shutil.copyfileobj(tar.extractfile(members["pace-notes.db"]), fh)
            except (tarfile.TarError, OSError, EOFError, ValueError):
                refuse("it is damaged")
            try:
                check = sqlite3.connect(copy)
                try:
                    whole = check.execute("PRAGMA integrity_check").fetchone()[0]
                    tables = {row[0] for row in check.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                finally:
                    check.close()
            except sqlite3.DatabaseError:
                whole, tables = "not a database", set()
            if whole != "ok" or "runs" not in tables:
                refuse("its database is damaged")
            before = self.backup_file(os.path.join(state, "backups"),
                                      "pace-notes-before-restore-%s.tar.gz" % time.strftime("%Y%m%d-%H%M%S"))
            self.store.take(copy)
            self.traced.clear()
            self.costed.clear()
            self.slid.clear()
            self.aligned.clear()
            if isinstance(timing, dict):
                self.set_timing({key: value for key, value in timing.items() if key in self.timing})
            if isinstance(kept, dict):
                settings = self.ageing_of(kept, strict=False)
                self.save_kept(settings)
                self.apply_captures(settings)
            added, folder = 0, self.capture_folder()
            for name, member in members.items():
                target = os.path.join(folder, name[9:]) if folder and name.startswith("captures/") else None
                if target and not os.path.exists(target):
                    os.makedirs(folder, mode=0o700, exist_ok=True)
                    with open(target + ".part", "wb") as fh:
                        shutil.copyfileobj(tar.extractfile(member), fh)
                    os.replace(target + ".part", target)
                    added += 1
        rows = {table: self.store.one("SELECT count(*) AS n FROM %s" % table)["n"] for table in ("runs", "seat", "plan", "notes")}
        return {"made": manifest.get("made"), "rows": rows, "captures": added, "kept_before": os.path.basename(before)}

    def remove_files(self, body):
        """Deletes captures and backups kept before restores, by name: never a capture still being written."""
        names = body.get("names")
        if not isinstance(names, list) or not names or not all(isinstance(name, str) for name in names):
            raise Problem("names is not a list of file names", "send names as a list of capture or backup names")
        writing = {listener.capture.path for listener in (self.telemetry.listeners.values() if self.telemetry else ())
                   if listener.capture and listener.capture.file is not None}
        paths = [self.kept_file(name) if KEPT_NAME.match(name) else self.capture_file(name) for name in names]
        busy = [os.path.basename(path) for path in paths if path in writing]
        if busy:
            raise Problem("%s is still being written" % busy[0], "delete it once its game has gone quiet", 409)
        freed = sum(os.path.getsize(path) for path in set(paths))
        for path in set(paths):
            os.remove(path)
        return dict(self.storage(), removed={"files": len(set(paths)), "bytes": freed})

    def kept_file(self, name):
        """Path of one backup that a restore kept, by its name."""
        folder = os.path.join(self.state_folder() or "", "backups")
        path = os.path.join(folder, name) if KEPT_NAME.match(name or "") else None
        if not path or not os.path.isfile(path):
            raise Problem("backup %r is not kept" % name, "GET /api/storage lists the backups kept", 404)
        return path

    def capture_file(self, name):
        """Path of one capture file by its name."""
        folder = self.capture_folder()
        path = os.path.join(folder, name) if folder and CAPTURE_NAME.match(name or "") else None
        if not path or not os.path.isfile(path):
            raise Problem("capture %r is not kept" % name, "GET /api/storage lists the captures kept", 404)
        return path

    def lookback(self, game=None, sitting=None):
        """One sitting with its runs, each set against the best run before it on that stage in that car."""
        store = self.store
        if sitting is not None:
            seat = self.row("seat", sitting)
            if seat["start"] is None:
                raise Problem("sitting %d has no start time" % seat["id"], "name a sitting that has one")
        elif game:
            seat = store.one("SELECT * FROM seat WHERE game = ? AND start IS NOT NULL ORDER BY start DESC, id DESC",
                             (game,))
        else:
            seat = store.one("SELECT * FROM seat WHERE start IS NOT NULL ORDER BY start DESC, id DESC")
        if not seat:
            return {"sitting": None, "runs": [], "totals": None}
        end = max(seat["last_seen"] or 0.0, seat["start"] + seat["seconds"])
        runs = store.rows(
            "SELECT runs.*, cars.name AS car_name, stages.name AS stage_name FROM runs JOIN cars ON cars.id = runs.car "
            "JOIN stages ON stages.id = runs.stage WHERE runs.game = ? AND runs.at >= ? AND runs.at <= ? "
            "ORDER BY runs.at, runs.id", (seat["game"], seat["start"] - 120, end + 120))
        out = []
        for run in runs:
            before = store.rows(
                "SELECT id, at, time_ms, finished FROM runs WHERE game = ? AND car = ? AND stage = ? AND "
                "(at < ? OR (at = ? AND id < ?)) ORDER BY time_ms, at",
                (run["game"], run["car"], run["stage"], run["at"], run["at"], run["id"]))
            done = [row for row in before if row["finished"]]
            best = done[0]["time_ms"] if done else None
            item = {key: run[key] for key in ("id", "at", "car", "car_name", "stage", "stage_name", "finished",
                                              "time_ms", "source")}
            item["nth"] = len(before) + 1
            item["best_before_ms"] = best
            item["gap_ms"] = run["time_ms"] - best if run["finished"] and best is not None else None
            item["new_best"] = bool(run["finished"] and best is not None and run["time_ms"] < best)
            mine = self.trace_of(run["id"])
            item["trace"] = mine[1] if mine else None
            item["against"] = None
            ref = next((row for row in done if self.trace_of(row["id"])), None) if mine else None
            if ref:
                item["against"] = {"run": ref["id"], "at": ref["at"], "time_ms": ref["time_ms"],
                                   "sections": recorder.sections(mine[0], self.trace_of(ref["id"])[0])}
            out.append(item)
        traced = [item["trace"] for item in out if item["trace"]]
        totals = {"runs": len(out), "finished": sum(1 for item in out if item["finished"]),
                  "new_bests": sum(1 for item in out if item["new_best"]),
                  "metres": sum(trace["metres"] for trace in traced),
                  "pauses": sum(trace["pauses"] for trace in traced), "stops": sum(trace["stops"] for trace in traced)}
        return {"sitting": {"id": seat["id"], "game": seat["game"], "start": seat["start"], "seconds": seat["seconds"],
                            "open": bool(seat["is_open"]), "source": seat["source"]},
                "runs": out, "totals": totals}

    def replay(self, body):
        game, name = self.game(body), clean(body, "capture", 120, True)
        ended = self.telemetry.replay(game, name) if self.telemetry else None
        if ended is None:
            raise Problem("capture %r of game %s cannot be replayed" % (name, game),
                          "name a file of the captures folder, for a game with shared memory telemetry", 404)
        for run in ended:
            self.record(game, run, os.path.basename(name))
        return {"game": game, "capture": os.path.basename(name), "runs": len(ended)}

    def timing_rows(self):
        return [{"key": key, "group": group, "label": label, "unit": unit, "default": default, "min": low,
                 "max": high, "help": text, "value": self.timing[key]}
                for key, group, label, unit, default, low, high, text in TIMING]

    def set_timing(self, body, save=True):
        if not isinstance(body, dict):
            raise Problem("timing is not an object", "send an object of key and number")
        limits = {key: (low, high) for key, _, _, _, _, low, high, _ in TIMING}
        for key, value in body.items():
            if key not in limits:
                raise Problem("timing key %r is not known" % key, "use one of: %s" % ", ".join(limits), 404)
            low, high = limits[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
                raise Problem("%s %r is outside %s to %s" % (key, value, low, high), "send a number in that range")
        self.timing.update(body)
        if save and self.timing_path:
            os.makedirs(os.path.dirname(self.timing_path), mode=0o700, exist_ok=True)
            with open(self.timing_path, "w", encoding="utf-8") as fh:
                json.dump(self.timing, fh)
        self.store.rev += 1
        return self.timing_rows()

    def steam(self):
        """Steam's play time count for each game, in minutes."""
        stamp, found = self.steam_cache
        if time.time() - stamp < 60:
            return found
        found = {}
        paths = glob.glob(self.source_path("steam_localconfig") or "")
        if paths:
            try:
                with open(max(paths, key=os.path.getmtime), encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
            except OSError:
                text = ""
            for game in self.games.values():
                app = game.get("steam_app")
                for match in re.finditer(r'"%s"\s*\{' % re.escape(str(app)), text) if app else ():
                    depth, end = 1, match.end()
                    while depth and end < len(text):
                        depth += {"{": 1, "}": -1}.get(text[end], 0)
                        end += 1
                    block = text[match.end():end]
                    minutes = re.search(r'"Playtime"\s+"(\d+)"', block)
                    if minutes:
                        played = re.search(r'"LastPlayed"\s+"(\d+)"', block)
                        found[game["id"]] = {"minutes": int(minutes.group(1)),
                                             "last_played": int(played.group(1)) if played else None}
                        break
        self.steam_cache = (time.time(), found)
        return found

    def listing(self, table, query):
        where, args = [], []
        for key in ("game", "kind", "status"):
            if query.get(key) and key in self.columns(table):
                where.append("%s = ?" % key)
                args.append(query[key])
        order = {"cars": "game, name", "stages": "game, name", "plan": "pos, id", "seat": "start IS NULL, start DESC",
                 "regimens": "created DESC, id DESC", "lessons": "id", "setups": "game, car, lower(name)",
                 "fitted": "at DESC, id DESC"}.get(table, "at DESC, id DESC")
        sql = "SELECT * FROM %s%s ORDER BY %s" % (table, " WHERE " + " AND ".join(where) if where else "", order)
        rows = self.store.rows(sql, args)
        if query.get("limit"):
            rows = rows[:count(query, "limit", 1, 100000)]
        if table == "rallies":
            return [self.with_running(row) for row in rows]
        return self.with_setups(rows) if table == "runs" else self.setup_rows(rows) if table == "setups" else rows

    def columns(self, table):
        return {row["name"] for row in self.store.rows("PRAGMA table_info(%s)" % table)}

    def state(self):
        doc = {"rev": self.store.rev, "now": time.time(), "port": self.config["port"], "version": self.version,
               "started": self.started, "update": self.updater.view() if self.updater else None,
               "lan": getattr(self, "lan", None),
               "games": [{"id": game["id"], "name": game["name"]} for game in self.config["games"]],
               "steam": self.steam(), "timing": self.timing,
               "telemetry": self.telemetry.stats() if self.telemetry else {},
               "imports": dict(self.importer.status) if self.importer else {},
               "words": {"drives": DRIVES, "gears": GEARS, "verdicts": VERDICTS, "statuses": STATUSES,
                         "change_kinds": CHANGE_KINDS, "note_kinds": NOTE_KINDS}}
        for table in TABLES:
            doc[table] = self.listing(table, {})
        doc["by_setup"] = self.by_setup()
        doc["traced"] = {row["run"]: {"metres": row["metres"], "pauses": row["pauses"], "stops": row["stops"],
                                      "top_kmh": row["top_kmh"]}
                         for row in self.store.rows("SELECT run, metres, pauses, stops, top_kmh FROM traces")}
        marked = self.marked()
        for run in doc["runs"]:
            lost = self.costs(run) if run["id"] in marked else None
            if lost:
                doc["traced"][run["id"]]["lost_s"] = lost["seconds"]
        doc["lookback"] = {game: self.lookback(game) for game in self.games}
        return doc

    def status(self):
        now = time.time()
        seat = self.store.rows("SELECT * FROM seat")
        week = sum(row["seconds"] for row in seat if row["start"] and row["start"] >= now - 7 * 86400)
        last = self.store.one(
            "SELECT runs.*, cars.name AS car_name, stages.name AS stage_name FROM runs JOIN cars ON cars.id = runs.car "
            "JOIN stages ON stages.id = runs.stage ORDER BY runs.at DESC, runs.id DESC")
        return {"address": "http://127.0.0.1:%d/" % self.config["port"],
                "games": [{"id": game["id"], "name": game["name"]} for game in self.config["games"]],
                "seat_minutes_7_days": round(week / 60, 1),
                "seat_minutes_all": round(sum(row["seconds"] for row in seat) / 60, 1),
                "in_seat_now": [row["game"] for row in seat if row["is_open"]],
                "runs": self.store.one("SELECT count(*) AS n FROM runs")["n"], "last_run": last,
                "active_plan": self.store.rows("SELECT * FROM plan WHERE status = 'active' ORDER BY pos")}

    def standings(self, rally, leg=None):
        """Every driver of a rally's field after a leg, in order of total time, from the times its save kept.

        The leg left out is the latest leg kept. A driver counts after a leg once it has a time for every leg up to it.
        Answers the leg and a list, both None where no times are kept.
        """
        text = rally["standings"] if isinstance(rally, dict) else self.row("rallies", rally)["standings"]
        try:
            drivers = json.loads(text)["drivers"] if text else []
        except (ValueError, KeyError, TypeError):
            drivers = []
        kept = max((len(driver["legs"]) for driver in drivers if driver.get("me")), default=0)
        if leg is None:
            leg = kept
        if not 1 <= leg <= kept:
            return None, None
        rows = sorted(({"name": imports.words(driver["name"].split("(")[0]) if not driver.get("me") else None,
                        "car": driver.get("car"), "me": bool(driver.get("me")), "total_ms": sum(driver["legs"][:leg])}
                       for driver in drivers if len(driver["legs"]) >= leg), key=lambda row: (row["total_ms"], not row["me"]))
        for i, row in enumerate(rows):
            row["place"] = next(k for k, other in enumerate(rows) if other["total_ms"] == row["total_ms"]) + 1
            row["gap_ms"] = row["total_ms"] - rows[0]["total_ms"]
        return leg, rows

    def with_running(self, rally):
        """A rally row with its place after each leg kept, the gaps to the cars next to it, and the cars around it
        after its latest leg, in place of the times those come from."""
        rally = dict(rally)
        rally["running"], rally["around"], rally["around_leg"] = [], [], None
        text, leg = rally.pop("standings", None), 0
        while text:
            leg, rows = self.standings({"standings": text}, leg + 1)
            if not rows:
                break
            at = next(i for i, row in enumerate(rows) if row["me"])
            me = rows[at]
            rally["running"].append({
                "leg": leg, "place": me["place"], "field": len(rows), "total_ms": me["total_ms"], "gap_ms": me["gap_ms"],
                "ahead_ms": me["total_ms"] - rows[at - 1]["total_ms"] if at else None,
                "ahead_place": rows[at - 1]["place"] if at else None,
                "behind_ms": rows[at + 1]["total_ms"] - me["total_ms"] if at + 1 < len(rows) else None,
                "behind_place": rows[at + 1]["place"] if at + 1 < len(rows) else None})
            near = sorted({0} | set(range(max(0, at - AROUND), min(len(rows), at + AROUND + 1))))
            rally["around"], rally["around_leg"] = [rows[i] for i in near], leg
        return rally

    def field_after(self, ident, query):
        rally = self.row("rallies", ident)
        leg, rows = self.standings(rally, count(query, "leg", 1, 999))
        if not rows:
            raise Problem("rally %d has no standings%s" % (rally["id"], " after leg %s" % query["leg"] if query.get("leg") else ""),
                          "standings come from the save of a rally weekend, for each leg but its last", 404)
        return {"rally": rally["id"], "name": rally["name"], "leg": leg, "drivers": rows}

    def rally(self, ident):
        rally = self.with_running(self.row("rallies", ident))
        runs = self.store.rows(
            "SELECT runs.*, stages.name AS stage_name FROM runs JOIN stages ON stages.id = runs.stage "
            "WHERE rally = ? ORDER BY leg IS NULL, leg, at, runs.id", (rally["id"],))
        done = [run for run in runs if run["finished"]]
        rally["runs"] = runs
        rally["total_ms"] = sum(run["time_ms"] + (run["penalty_ms"] or 0) for run in done)
        rally["stages_finished"], rally["stages_not_finished"] = len(done), len(runs) - len(done)
        return rally

    def describe(self):
        return {
            "name": "pace-notes", "address": "http://127.0.0.1:%d/" % self.config["port"],
            "write_header": "every POST needs 'X-Pace-Notes: 1' and a JSON body; 'who' in the body names the writer",
            "times": "at is ISO 8601 (local without an offset) or seconds since 1970; left out, it is now. "
                     "Stage times are text such as 8:32.088, or a number of milliseconds",
            "get": {
                "/api/state": "every table in one document, with rev; ?rev=N answers {same: true} when nothing changed",
                "/api/status": "address, seat time totals, who sits now, last run, active plan items",
                "/api/library": "included lessons, drills, setup lessons and regimens, by category and level, with each item's done mark",
                "/api/regimens/ID/export": "a regimen as a document to share: an included one by its id, or a saved one "
                                           "by its number",
                "/api/live": "decoded live values of each game that sent telemetry in the last 2 s",
                "/api/live/stream": "game and hz, both optional: an event stream of one game's live values, at most "
                                    "hz a second, until that game is quiet for 3 s",
                "/api/telemetry": "for each game with telemetry: port, datagrams received, rate, bridge state, capture file",
                "/api/TABLE": "rows of cars, stages, rallies, runs, seat, changes, plan, notes, setups, or fitted (when which setup "
                              "went in use on a car); ?game= ?kind= ?limit=",
                "/api/rallies/ID": "one rally with its runs in leg order and its total; where its save kept the field's times, "
                                   "running has its place after each leg with the gaps to the cars ahead and behind",
                "/api/rallies/ID/standings": "?leg=N optional: every driver's total after that leg, or after the latest leg kept",
                "/api/runs/ID/trace": "a run's trace from telemetry: one row for each 5 m driven, its figures, and the "
                                      "seconds each incident telemetry marked cost against the fastest other run with a trace; "
                                      "wheels has each wheel that stopped turning, null where telemetry has no wheel speeds, and "
                                      "flats each tyre that looked flat, null where it has no suspension",
                "/api/setups/compare": "?game= ?car= ?stage=: each stage that a car drove with two or more setups, with runs, clean "
                                       "runs, best and median time, median sliding share and top speed for each setup, first driven first",
                "/api/heat": "?stage=ID&car=ID: every traced run of that stage in that car, with the best and the "
                             "typical time through each 100 m stretch, and where wheels stopped turning or tyres looked flat",
                "/api/stages/ID/cars": "one stage's runs by car, fastest first: runs, best and latest time, gap from the "
                                       "fastest car's best, traced runs and seconds lost to incidents",
                "/api/stages/ID/splits": "?car= optional: sector times of a stage's finished runs with splits, the best of each "
                                         "sector, what they add up to, and each car's best sectors",
                "/api/sources": "game files the panel reads: each one's path, where the path came from (page, config or "
                                "found in a Steam folder), whether it reads and what it found, and the Steam folders looked in",
                "/api/storage": "where the panel keeps its data: database with its size and rows, capture files with their "
                                "size and the share of the capture limit in use, and its other files",
                "/api/storage/captures/NAME": "one capture file, as a download",
                "/api/storage/backup": "?captures=1 optional: a backup archive (.tar.gz) of the database, Settings intervals, "
                                       "capture limit and config, with the captures where asked, as a download",
                "/api/storage/backups/NAME": "one backup that a restore kept of the data before it, as a download",
                "/api/lookback": "the latest sitting with its runs, each against the best run before it on that stage "
                                 "in that car; ?game= for a game's latest, ?sitting=ID for another",
                "/timing": "intervals a person may change",
            },
            "post": {
                "/api/cars": "game, name; optional drive (%s), class, note" % "/".join(DRIVES),
                "/api/stages": "game, name; optional location, km, surface, note",
                "/api/runs": "game, car, stage, time (text, or 'dnf'); optional at, position, field, ref, offs, spins, "
                             "rolls, hits, abs, tcs, gears (%s), conditions, difficulty, focus, rally, leg, penalty, note, "
                             "again, step (a plan step's id, or none; left out, the plan's first active step that fits), setup (one of the "
                             "car's setups, or none; left out, the one in use at the run's time)" % "/".join(GEARS),
                "/api/seat": "game, minutes; optional at (start), undated (true for a total with no days), source "
                             "(%s), note" % "/".join(SEAT_SOURCES),
                "/api/changes": "kind (%s), area, now; optional was, game, car, why, at, new_setup (a name: a setup change makes a "
                                "new setup of the one in use, in use from then on)" % "/".join(CHANGE_KINDS),
                "/api/setups": "game, car, name; optional surface, values (an object of area and value, or lines such as "
                               "Rear springs: 30 N/mm), from (a setup of that car to copy), note, at, use (false: not in use yet)",
                "/api/setups/ID": "name, surface, note or values: changes a setup. Values sent are how it stands now",
                "/api/setups/use": "game, car, setup (one of the car's setups, or none); optional at: in use from then on",
                "/api/runs/ID/setup": "setup: the one the run used, none, or auto for the one in use at its time",
                "/api/runs/ID/counts": "offs, spins, rolls and hits as a person counted them, one or more; optional note, added "
                                       "to the run's own",
                "/api/runs/ID/step": "step: the plan step the run was driven for, by its id, or none",
                "/api/changes/ID/verdict": "verdict (%s, or none to clear); optional note" % "/".join(VERDICTS),
                "/api/runs/ID/rally": "rally (an id, or none to take the run out); optional leg (next one when left "
                                      "out), penalty",
                "/api/rallies/ID/place": "position; optional field, note. For a result that no save keeps",
                "/api/plan": "title, or lesson (a library id) that gives title, drill and criterion; optional game, car, drill, "
                             "criterion, status (%s)" % "/".join(STATUSES),
                "/api/plan/ID": "status, pos (1 is first), game, car, or which: what fills the step's calendar, an object of "
                                "fill (%s), kind (%s, for changes), stage, runs (%s), under (a stage time) and since (%s)"
                                % ("/".join(FILLS), "/".join(CHANGE_KINDS), "/".join(RUN_KINDS), "/".join(SINCE)),
                "/api/library/items": "kind, top, sub (category and subcategory), title, text; optional level (1 to 5), "
                                      "criterion, which: an item of your own",
                "/api/library/items/own-N": "any of those fields: changes an item of your own",
                "/api/library/place": "item, and top and sub (empty for its own category) or hidden (true or false): moves or "
                                      "hides any library item",
                "/api/storage/restore": "a backup archive as the body (Content-Type application/gzip, up to 20 GB), in place of "
                                        "JSON: takes its database, Settings intervals and capture limit, and its captures this panel "
                                        "lacks. The data before is kept first in backups/",
                "/api/storage/delete": "names: a list of capture files and backups kept before restores to delete; a capture "
                                       "still being written is refused",
                "/api/storage/age": "capture_days and trace_days (%d to %d, or never), trace_step (%s m), keep_best and "
                                    "keep_incidents (true or false), dry (true: say what it removes and thins now, change "
                                    "nothing): how long captures and whole traces are kept" % (AGE_DAYS + ("/".join(map(str, TRACE_STEPS)),)),
                "/api/storage/keep": "name, kept (true or false): keeps one capture past every limit, or lets it go",
                "/api/sources": "key, path (a file path, or empty or auto to find it again), dry (true: say what is there, "
                                "change nothing): sets where the panel reads one game file",
                "/api/storage/limit": "keep_mb: megabytes of capture files kept, %d to %d; the oldest files above it are removed"
                                      % KEEP_MB,
                "/api/library/done": "item, done (true or false): marks a library item done by hand, or not done. A plan step "
                                     "from the library marks its item done when the step is done",
                "/api/library/reset": 'confirm ("reset"): clears every done mark of the library',
                "/api/regimens": "title, and steps (a list of objects with title, and optional lesson, drill, criterion) or plan "
                                 "(true: the plan's steps); optional text",
                "/api/regimens/apply": "regimen (an included id, or the number of a saved one); optional game, car: "
                                       "adds its steps to the end of the plan",
                "/api/regimens/import": "document: a regimen that Export wrote, as an object or its text",
                "/api/notes": "text; optional kind (%s), game, car, stage, at" % "/".join(NOTE_KINDS),
                "/api/rallies": "game, name; optional car, at, note",
                "/api/delete": "table, id",
                "/api/replay": "game, capture (a file name of the captures folder): record the runs that end in it",
                "/api/cars/ID, /api/stages/ID": "name (and location for a stage): another name for that car or stage",
                "/api/update": "commit (the full commit the page offered): move a checkout to it and restart; page only",
                "/timing": "key and number pairs",
            },
        }


STREAMS = 16
PAGE_POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; "
               "img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


class Handler(BaseHTTPRequestHandler):
    server_version = "pace-notes"
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def names(self):
        port, lan = self.server.server_address[1], self.server.lan
        if lan:
            address = lan["address"] if ":" not in lan["address"] else "[%s]" % lan["address"]
            return {"%s:%d" % (name.lower(), port) for name in [address] + list(lan.get("names") or [])}
        return {"127.0.0.1:%d" % port, "localhost:%d" % port}

    def restore(self, panel):
        """Takes a backup archive sent as the request body, up to 20 GB."""
        if self.looks_only():
            raise Problem("this device may look at the panel and change nothing",
                          "change it on the panel's own machine, or set lan writes to true in its config", 403)
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if not 0 < length <= BACKUP_MAX:
            raise Problem("the body is not a backup of at most 20 GB", "send the .tar.gz file as the request body")
        fd, upload = tempfile.mkstemp(dir=panel.state_folder(), suffix=".upload")
        try:
            with os.fdopen(fd, "wb") as fh:
                left = length
                while left:
                    piece = self.rfile.read(min(left, 1 << 16))
                    if not piece:
                        raise Problem("the backup ended early", "send the whole file")
                    fh.write(piece)
                    left -= len(piece)
            return self.answer(200, panel.restore(upload))
        finally:
            os.remove(upload)

    def send_file(self, path, kind):
        """Sends one file as a download, in pieces."""
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(os.path.getsize(path)))
        self.send_header("Content-Disposition", 'attachment; filename="%s"' % os.path.basename(path))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        with open(path, "rb") as fh:
            shutil.copyfileobj(fh, self.wfile, 1 << 16)

    def looks_only(self):
        return bool(self.server.lan) and not self.server.lan.get("writes")

    def answer(self, status, doc=None, raw=None, kind="application/json; charset=utf-8"):
        body = raw if raw is not None else json.dumps(doc, separators=(",", ":")).encode("utf-8")
        packed = len(body) > 1024 and "gzip" in (self.headers.get("Accept-Encoding") or "")
        if packed:
            body = gzip.compress(body, 5)
        self.send_response(status)
        self.send_header("Content-Type", kind)
        if packed:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        if self.close_connection:
            self.send_header("Connection", "close")
        if kind.startswith("text/html"):
            self.send_header("Content-Security-Policy", PAGE_POLICY)
        self.end_headers()
        self.wfile.write(body)

    def stream(self, panel, query):
        """Sends one game's live values as an event stream, each write in a packet of its own."""
        feed = panel.telemetry.feed if panel.telemetry else None
        game = query.get("game") or (feed.newest() if feed else None)
        if feed is None or game not in panel.telemetry.listeners:
            raise Problem("no game sends live values under that name", "GET /api/telemetry lists each game that can", 404)
        try:
            rate = float(query.get("hz", 125))
        except ValueError:
            rate = 0.0
        if not 1 <= rate <= 250:
            raise Problem("hz is outside 1 to 250", "leave hz out, or send a number in that range")
        if not self.server.streams.acquire(blocking=False):
            raise Problem("too many live streams are open", "close a page that shows the live strip", 503)
        try:
            self.close_connection = True
            self.send_response(200)
            for name, value in (("Content-Type", "text/event-stream"), ("Cache-Control", "no-store"), ("Connection", "close"),
                                ("X-Content-Type-Options", "nosniff"), ("Cross-Origin-Resource-Policy", "same-origin")):
                self.send_header(name, value)
            self.end_headers()
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 8192)
            self.connection.settimeout(5.0)
            for events in feed.follow(game, rate):
                self.wfile.write(events)
        except OSError:
            pass
        finally:
            self.server.streams.release()

    def refuse(self, problem):
        """Answers a refusal and ends the connection, so an unread body is never read as a next request."""
        self.close_connection = True
        self.answer(problem.status, {"error": problem.error, "fix": problem.fix})

    def guarded(self, work):
        try:
            if (self.headers.get("Host") or "").lower() not in self.names():
                raise Problem("this address is not the panel's", "open http://%s/" % sorted(self.names())[0], 403)
            work()
        except Problem as problem:
            self.refuse(problem)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as error:
            self.refuse(Problem("the panel failed: %s" % error, "read journalctl --user -u pace-notes", 500))

    def do_GET(self):
        self.guarded(self.get)

    def do_POST(self):
        self.guarded(self.post)

    def get(self):
        panel, url = self.server.panel, urlparse(self.path)
        query = {key: values[-1] for key, values in parse_qs(url.query).items()}
        path = url.path.rstrip("/") or "/"
        if path in STATIC:
            return self.answer(200, raw=self.server.page_files[path], kind=STATIC[path][1])
        if path == "/api":
            return self.answer(200, panel.describe())
        if path == "/api/state":
            if query.get("rev") == str(panel.store.rev):
                return self.answer(200, {"rev": panel.store.rev, "same": True, "now": time.time(), "started": panel.started,
                                         "telemetry": panel.telemetry.stats() if panel.telemetry else {}})
            doc = panel.state()
            if self.server.lan:
                doc.update(update=None, read_only=self.looks_only())
            return self.answer(200, doc)
        if path == "/api/status":
            return self.answer(200, panel.status())
        if path == "/api/setups/compare":
            return self.answer(200, panel.by_setup(query))
        if path == "/api/heat":
            return self.answer(200, panel.heat(query))
        if path == "/api/lookback":
            game = panel.game(query, required=False) if query.get("game") else None
            return self.answer(200, panel.lookback(game, query.get("sitting")))
        if path == "/timing":
            return self.answer(200, panel.timing_rows())
        if path == "/api/library":
            return self.answer(200, panel.library_view())
        if path == "/api/live":
            return self.answer(200, panel.telemetry.live() if panel.telemetry else {})
        if path == "/api/live/stream":
            return self.stream(panel, query)
        if path == "/api/telemetry":
            return self.answer(200, panel.telemetry.stats() if panel.telemetry else {})
        parts = path.split("/")
        if len(parts) == 3 and parts[1] == "api" and parts[2] in TABLES:
            return self.answer(200, panel.listing(parts[2], query))
        if len(parts) == 4 and parts[1] == "api" and parts[2] == "rallies":
            return self.answer(200, panel.rally(parts[3]))
        if len(parts) == 5 and parts[1:3] == ["api", "rallies"] and parts[4] == "standings":
            return self.answer(200, panel.field_after(parts[3], query))
        if len(parts) == 5 and parts[1:3] == ["api", "regimens"] and parts[4] == "export":
            return self.answer(200, panel.export_regimen(parts[3]))
        if len(parts) == 5 and parts[1:3] == ["api", "runs"] and parts[4] == "trace":
            return self.answer(200, panel.trace(parts[3]))
        if len(parts) == 5 and parts[1:3] == ["api", "stages"] and parts[4] == "cars":
            return self.answer(200, panel.cars_on(parts[3]))
        if path == "/api/storage":
            return self.answer(200, panel.storage())
        if path == "/api/sources":
            return self.answer(200, panel.sources())
        if len(parts) == 5 and parts[1:4] == ["api", "storage", "captures"]:
            if self.looks_only():
                raise Problem("this device may look at the panel and download nothing",
                              "download it on the panel's own machine, or set lan writes to true in its config", 403)
            return self.send_file(panel.capture_file(parts[4]), "application/gzip")
        if path in ("/api/storage/backup",) or (len(parts) == 5 and parts[1:4] == ["api", "storage", "backups"]):
            if self.looks_only():
                raise Problem("this device may look at the panel and download nothing",
                              "download it on the panel's own machine, or set lan writes to true in its config", 403)
            if len(parts) == 5:
                return self.send_file(panel.kept_file(parts[4]), "application/gzip")
            work = tempfile.mkdtemp(dir=panel.state_folder())
            try:
                made = panel.backup_file(work, "paceNotes-backup-%s.tar.gz" % time.strftime("%Y%m%d-%H%M%S"),
                                         query.get("captures") in ("1", "true"))
                return self.send_file(made, "application/gzip")
            finally:
                shutil.rmtree(work, ignore_errors=True)
        if len(parts) == 5 and parts[1:3] == ["api", "stages"] and parts[4] == "splits":
            return self.answer(200, panel.splits(parts[3], query.get("car")))
        raise Problem("no such address: %s" % path, "GET /api lists every address", 404)

    def post(self):
        panel, origin = self.server.panel, self.headers.get("Origin")
        if self.headers.get("X-Pace-Notes") != "1" or (origin and origin not in {"http://" + n for n in self.names()}):
            raise Problem("request refused", "send the header X-Pace-Notes: 1 from this panel's page or command", 403)
        if urlparse(self.path).path.rstrip("/") == "/api/storage/restore":
            return self.restore(panel)
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= 65536:
                raise ValueError
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            raise Problem("the body is not a JSON object of at most 64 kB", "send one JSON object") from None
        who = clean(body, "who", 60) or ("page" if origin else "api")
        path = urlparse(self.path).path.rstrip("/")
        if self.server.lan and path == "/api/update":
            raise Problem("updates are applied on the panel's own machine", "open the panel there", 403)
        if self.looks_only():
            raise Problem("this device may look at the panel and change nothing",
                          "change it on the panel's own machine, or set lan writes to true in its config", 403)
        parts = path.split("/")
        adders = {"/api/cars": panel.add_car, "/api/stages": panel.add_stage, "/api/runs": panel.add_run,
                  "/api/seat": panel.add_seat, "/api/changes": panel.add_change, "/api/plan": panel.add_plan,
                  "/api/notes": panel.add_note, "/api/rallies": panel.add_rally, "/api/setups": panel.add_setup, "/api/regimens": panel.add_regimen,
                  "/api/regimens/import": panel.import_regimen, "/api/library/items": panel.add_lesson}
        if path == "/api/library/place":
            return self.answer(200, panel.place(body))
        if path == "/api/storage/limit":
            return self.answer(200, panel.set_keep(body))
        if path == "/api/sources":
            return self.answer(200, panel.set_source(body))
        if path == "/api/storage/age":
            return self.answer(200, panel.set_ageing(body))
        if path == "/api/storage/keep":
            return self.answer(200, panel.set_pin(body))
        if path == "/api/storage/delete":
            return self.answer(200, panel.remove_files(body))
        if path == "/api/library/done":
            return self.answer(200, panel.mark_done(body))
        if path == "/api/library/reset":
            return self.answer(200, panel.reset_done(body))
        if len(parts) == 5 and parts[:4] == ["", "api", "library", "items"]:
            return self.answer(200, panel.set_lesson(parts[4], body))
        if path == "/api/regimens/apply":
            return self.answer(201, panel.apply_regimen(body, who))
        if path in adders:
            return self.answer(201, adders[path](body, who))
        if path == "/api/delete":
            return self.answer(200, panel.delete(body))
        if path == "/api/replay":
            return self.answer(200, panel.replay(body))
        if path == "/timing":
            body.pop("who", None)
            return self.answer(200, panel.set_timing(body))
        if path == "/api/update":
            if not origin or not panel.updater:
                raise Problem("only the page updates the panel", "click Update on the panel's page", 403)
            try:
                return self.answer(202, panel.updater.apply(body))
            except update.Refused as refusal:
                raise Problem(refusal.error, refusal.fix, refusal.status) from None
        if len(parts) == 5 and parts[:3] == ["", "api", "changes"] and parts[4] == "verdict":
            return self.answer(200, panel.set_verdict(parts[3], body))
        if len(parts) == 5 and parts[:3] == ["", "api", "runs"] and parts[4] == "counts":
            return self.answer(200, panel.set_counts(parts[3], body))
        if len(parts) == 5 and parts[:3] == ["", "api", "runs"] and parts[4] == "step":
            return self.answer(200, panel.set_step(parts[3], body))
        if len(parts) == 5 and parts[:3] == ["", "api", "runs"] and parts[4] == "setup":
            return self.answer(200, panel.set_run_setup(parts[3], body))
        if path == "/api/setups/use":
            return self.answer(200, panel.use_setup(body, who))
        if len(parts) == 4 and parts[:3] == ["", "api", "setups"]:
            return self.answer(200, panel.set_setup(parts[3], body))
        if len(parts) == 5 and parts[:3] == ["", "api", "runs"] and parts[4] == "rally":
            return self.answer(200, panel.set_run_rally(parts[3], body))
        if len(parts) == 5 and parts[:3] == ["", "api", "rallies"] and parts[4] == "place":
            return self.answer(200, panel.set_rally_place(parts[3], body))
        if len(parts) == 4 and parts[:3] == ["", "api", "plan"]:
            return self.answer(200, panel.set_plan(parts[3], body))
        if len(parts) == 4 and parts[:2] == ["", "api"] and parts[2] in ("cars", "stages"):
            return self.answer(200, panel.rename(parts[2], parts[3], body))
        raise Problem("no such address: %s" % path, "GET /api lists every address", 404)


def load_library(path=os.path.join(HERE, "library.json")):
    """The included lessons, drills and setup lessons, checked field by field."""
    try:
        with open(path, encoding="utf-8") as fh:
            found = json.load(fh)
    except (OSError, ValueError) as error:
        print("library: %s" % error, file=sys.stderr)
        return {"levels": {}, "kinds": {}, "items": []}
    seen = set()
    for item in found["items"]:
        if item["id"] in seen or item["kind"] not in found["kinds"] or str(item["level"]) not in found["levels"] \
                or len(item["path"]) != 2 or not item["title"] or not item["text"]:
            raise ValueError("library item %r is not sound" % item.get("id"))
        seen.add(item["id"])
    named = set()
    for regimen in found.get("regimens", []):
        if regimen["id"] in named or not regimen["title"] or not regimen["steps"] or str(regimen["level"]) not in found["levels"] \
                or any(step not in seen for step in regimen["steps"]):
            raise ValueError("library regimen %r is not sound" % regimen.get("id"))
        named.add(regimen["id"])
    found.setdefault("regimens", [])
    return found


def page_files(here=HERE):
    """The page's files as they are at start, so a running service and the page it serves are one version."""
    found = {}
    for path, (name, _) in STATIC.items():
        with open(os.path.join(here, name), "rb") as fh:
            found[path] = fh.read()
    return found


class Server6(ThreadingHTTPServer):
    address_family = socket.AF_INET6


def age_loop(panel, first_s=60, every_s=6 * 3600):
    """Thins whole traces past their age a minute after start, then every six hours."""
    time.sleep(first_s)
    while True:
        try:
            panel.age_now()
        except Exception as error:
            print("ageing: %s" % error, file=sys.stderr)
        time.sleep(every_s)


def serve(config, db_path, timing_path, watch=True):
    store = Store(db_path)
    panel = Panel(config, store, timing_path)
    panel.paths.update(database=db_path, config=config_path())
    server = ThreadingHTTPServer(("127.0.0.1", config["port"]), Handler)
    server.daemon_threads = True
    server.panel = panel
    server.page_files = page_files()
    server.lan = server.lan_server = None
    server.streams = threading.BoundedSemaphore(STREAMS)
    lan = config.get("lan") or {}
    panel.lan = None
    if lan.get("address"):
        kind = Server6 if ":" in lan["address"] else ThreadingHTTPServer
        try:
            other = kind((lan["address"], lan.get("port") or config["port"]), Handler)
        except OSError as error:
            panel.lan = {"address": lan["address"], "fault": error.strerror or str(error)}
            print("lan: %s: %s" % (lan["address"], panel.lan["fault"]), file=sys.stderr)
        else:
            other.daemon_threads = True
            other.panel, other.page_files, other.lan, other.lan_server = panel, server.page_files, lan, None
            other.streams = threading.BoundedSemaphore(STREAMS)
            server.lan_server = other
            address = lan["address"] if ":" not in lan["address"] else "[%s]" % lan["address"]
            panel.lan = {"address": "http://%s:%d/" % (address, other.server_address[1]), "writes": bool(lan.get("writes")),
                         "fault": None}
    if watch:
        panel.home = os.path.expanduser("~")
        watcher = Watcher(store, config["games"], panel.timing)
        threading.Thread(target=watcher.run, daemon=True).start()
        panel.telemetry = telemetry.Telemetry(config, os.path.dirname(db_path), HERE)
        kept = panel.kept()
        panel.telemetry.keep(panel.keep_mb(kept), kept["capture_days"], kept["pinned"])
        panel.telemetry.start()
        panel.importer = imports.Importer(panel, config)
        panel.telemetry.sink, panel.telemetry.stage_metres = panel.record, panel.stage_metres
        threading.Thread(target=panel.importer.run, args=(lambda: panel.timing["import_s"],), daemon=True).start()

        def bump():
            store.rev += 1
        panel.updater = update.Updater(
            HERE, panel.version, changed=bump,
            busy=lambda: any(telemetry.find_process(game.get("processes", [])) is not None for game in config["games"]))
        threading.Thread(target=panel.updater.run, args=(lambda: panel.timing["update_h"],), daemon=True).start()
    if watch:
        threading.Thread(target=age_loop, args=(panel,), daemon=True).start()
    return server


def main(argv):
    try:
        config = load_config()
    except (OSError, ValueError) as error:
        print("error: config not usable: %s. fix: correct %s" % (error, config_path()), file=sys.stderr)
        return 3
    if "--check" in argv:
        print("config ok: port %d, games %s" % (config["port"], ", ".join(g["id"] for g in config["games"])))
        return 0
    server = serve(config, os.path.join(state_dir(), "pace-notes.db"), os.path.join(state_dir(), "timing.json"))
    if server.lan_server:
        threading.Thread(target=server.lan_server.serve_forever, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
