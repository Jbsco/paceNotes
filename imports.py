"""Imports past sittings from Steam's process log and stage records from game saves."""
import glob
import json
import math
import os
import re
import struct
import time

STEAM_LOG = re.compile(r"\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] AppID (\d+) (adding|no longer tracking) PID (\d+)")
LONGEST_S = 36000.0


def sound_marks(rows):
    """Whether (index, total, step) rows count up from a zero start, each total the last one plus its step."""
    totals = [row[1] for row in rows]
    return ([row[0] for row in rows] == list(range(len(rows))) and tuple(rows[0][1:]) == (0.0, 0.0)
            and all(math.isfinite(total) for total in totals) and totals[-1] < LONGEST_S
            and all(b > a for a, b in zip(totals, totals[1:]))
            and all(abs((rows[k][1] - rows[k - 1][1]) - rows[k][2]) <= 0.01 for k in range(1, len(rows))))


STAGE_ID = re.compile(r"([A-Z][A-Za-z]+?)S(\d+)([A-Z][A-Za-z]*?)(Full|Short\d*|Cut\d*)(Forward|Reverse)")
CIRCUIT_ID = re.compile(r"([A-Z][A-Za-z]+?)(TestTrack\d*)(Full|Short\d*|Cut\d*)(Forward|Reverse)")
PLACES = {"Weles": "Wales", "MonteCarlo": "Monte Carlo"}
TICKS_1970 = 621355968000000000
LAP_MS = 20


SESSION_GAP_S = 24 * 3600
TELEMETRY_TWIN = ("SELECT %s FROM runs r LEFT JOIN stages s ON s.id = r.stage WHERE r.game = ? AND r.source = 'telemetry' AND "
                  "r.ext IS NULL AND r.finished = 1 AND abs(r.time_ms - ?) <= ? AND abs(r.at - ?) < 1800 %s ORDER BY abs(r.at - ?)")
RENAMED_PLACEHOLDER = "AND s.code LIKE 'place-%' AND s.name != 'Unknown stage at ' || substr(s.code, 7)"
STEAM_ROOTS = (".local/share/Steam", ".steam/steam", ".var/app/com.valvesoftware.Steam/.local/share/Steam",
               "snap/steam/common/.local/share/Steam")
ACR_SAVE = "steamapps/compatdata/%s/pfx/drive_c/users/steamuser/AppData/Local/acr/Saved/SaveGames/PlayerDataSaveSlot.sav"


def steam_roots(home):
    """Steam folders under a home folder, native, Flatpak and Snap, each once."""
    out, seen = [], set()
    for root in STEAM_ROOTS:
        path = os.path.join(home, root)
        real = os.path.realpath(path)
        if os.path.isdir(real) and real not in seen:
            seen.add(real)
            out.append(path)
    return out


def steam_libraries(roots):
    """The Steam folders and every library folder their libraryfolders.vdf names, each once."""
    out, seen = [], set()
    for root in roots:
        found = [root]
        try:
            with open(os.path.join(root, "steamapps", "libraryfolders.vdf"), encoding="utf-8", errors="replace") as fh:
                found += [match.group(1).replace("\\\\", "\\") for match in re.finditer(r'"path"\s+"([^"]+)"', fh.read())]
        except OSError:
            pass
        for path in found:
            real = os.path.realpath(path)
            if os.path.isdir(real) and real not in seen:
                seen.add(real)
                out.append(path)
    return out


def find_save(app, roots):
    """The Assetto Corsa Rally save in the Steam library that has the game, the newest where several do, or None."""
    found = [path for path in (os.path.join(library, ACR_SAVE % app) for library in steam_libraries(roots)) if os.path.isfile(path)]
    return max(found, key=os.path.getmtime) if found else None


def find_in_roots(roots, pattern):
    """A glob pattern under the first Steam folder where it matches a file, or None."""
    for root in roots:
        if glob.glob(os.path.join(root, pattern)):
            return os.path.join(root, pattern)
    return None


def steam_sessions(paths, apps):
    """Closed sessions of the given Steam app ids as (app, start, end), oldest first."""
    events = []
    for path in paths:
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    m = STEAM_LOG.match(line)
                    if m and m.group(2) in apps:
                        at = time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
                        events.append((at, m.group(2), m.group(3) == "adding", m.group(4)))
        except OSError:
            continue
    events.sort(key=lambda e: e[0])
    sessions, live, started, latest = [], {}, {}, {}
    for at, app, adding, pid in events:
        pids = live.setdefault(app, set())
        if pids and at - latest[app] > SESSION_GAP_S:
            pids.clear()
        latest[app] = at
        if adding:
            if not pids:
                started[app] = at
            pids.add(pid)
        elif pid in pids:
            pids.discard(pid)
            if not pids:
                sessions.append((app, started.pop(app), at))
    seen, unique = set(), []
    for item in sessions:
        if item not in seen:
            seen.add(item)
            unique.append(item)
    return unique


def words(code):
    """Spaced words from a code such as Fiat131Abarth or HafrenNorth."""
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", code)
    text = re.sub(r"(?<=\d)(?=[A-Z][a-z])", " ", text)
    return re.sub(r"(?<=[a-z]{2})(?=\d)", " ", text)


def stage_code(text):
    """Whether a save's text is the code of a rally stage or of a circuit."""
    return bool(text and (STAGE_ID.fullmatch(text) or CIRCUIT_ID.fullmatch(text)))


def stage_name(code):
    """Display name and place of a stage code such as WelesS3HafrenNorthFullForward, or None."""
    m, circuit = STAGE_ID.fullmatch(code), CIRCUIT_ID.fullmatch(code)
    if not m and not circuit:
        return None
    place, _, name, length, way = m.groups() if m else (circuit.group(1), None) + circuit.groups()[1:]
    length = re.sub(r"(\D+)(\d+)", r"\1 \2", length).lower()
    return "%s (%s, %s)" % (words(name), length, way.lower()), PLACES.get(place, words(place))


CODE = re.compile(r"[A-Za-z0-9_]+")
PRINTED = re.compile(r"[ -~\u00a0-\uffff]+")


def read_text(data, off, allowed=CODE, longest=128):
    """A save's text at an offset and the offset after it, or None and that same offset.

    Such a text is a count, its characters and a zero. A count below zero means two bytes for each character.
    """
    if off < 0 or off + 4 > len(data):
        return None, off
    n = struct.unpack_from("<i", data, off)[0]
    wide, n = n < 0, abs(n)
    end = off + 4 + n * (2 if wide else 1)
    if not 2 <= n <= longest + 1 or end > len(data):
        return None, off
    raw = data[off + 4:end]
    try:
        word = raw.decode("utf-16-le" if wide else "ascii")
    except UnicodeDecodeError:
        return None, off
    if word[-1] != "\0" or not allowed.fullmatch(word[:-1]):
        return None, off
    return word[:-1], end


def key_before(data, at):
    """Key of the results that start at an offset of a save and how many it has, or None.

    A key is a text, and a count of its results comes after it. An event's key is its name. Keys of the game's own
    modes start with Default.
    """
    end = at - 4
    for size in range(2, 66):
        name, after = read_text(data, end - 4 - size)
        if name is not None and after == end:
            count = struct.unpack_from("<i", data, end)[0]
            return (name, count) if 1 <= count <= 64 else None
    return None


def acr_records(data):
    """Stage records of an Assetto Corsa Rally save, each checked field by field, with the penalty the game added.

    An entry of a circuit has one record for each lap, in order, with its lap number. Its laps share one date, so
    each lap's time is that date plus the time of the laps before it. A result that follows another one of its key
    has that key as its mode, and that key as its event where an event gave it.
    """
    found, size, at = [], len(data), 0
    key, left, follows = None, 0, None

    while at < size - 8:
        stage, off = read_text(data, at)
        if not stage_code(stage):
            at += 1
            continue
        try:
            count = struct.unpack_from("<i", data, off)[0]
            laps = count if 2 <= count <= 64 else 1
            off += 4
            entry = []
            for lap in range(laps):
                off += 4
                car, off = read_text(data, off)
                if car is None:
                    raise ValueError
                n = struct.unpack_from("<i", data, off)[0]
                off += 4
                if not 2 <= n <= 64:
                    raise ValueError
                rows = []
                for k in range(n):
                    rows.append(struct.unpack_from("<iff", data, off))
                    off += 12
                penalty, zero_a, zero_b = struct.unpack_from("<fii", data, off)
                off += 12
                if not sound_marks(rows) or (zero_a, zero_b) != (0, 0):
                    raise ValueError
                if not (math.isfinite(penalty) and 0 <= penalty < LONGEST_S):
                    penalty = 0.0
                entry.append((car, [row[1] for row in rows], penalty))
            ticks = struct.unpack_from("<q", data, off)[0]
            off += 8
            when = (ticks - TICKS_1970) / 1e7
            if not 1577836800 <= when <= 4102444800:
                raise ValueError
        except (ValueError, struct.error):
            at += 1
            continue
        head = key_before(data, at)
        if head:
            key, left = head
        elif at != follows or left < 1:
            key, left = None, 0
        left, follows, before = left - 1, off, 0.0
        event = None if key is None or key.startswith("Default") else key
        for lap, (car, totals, penalty) in enumerate(entry):
            found.append({"stage": stage, "car": car, "at": when + before, "time_ms": int(round(totals[-1] * 1000)),
                          "splits_ms": [int(round(t * 1000)) for t in totals[1:-1]], "penalty_ms": int(round(penalty * 1000)),
                          "event": event, "mode": key, "lap": lap + 1 if laps > 1 else None})
            before += totals[-1]
        at = off
    return found


def acr_selection(data):
    """Stage and car codes of the event last chosen in an Assetto Corsa Rally save, or None."""
    found, size, at = None, len(data), 0

    while at < size - 8:
        stage, off = read_text(data, at)
        if not stage_code(stage):
            at += 1
            continue
        car, _ = read_text(data, off)
        if car is not None and not stage_code(car):
            found = (stage, car)
        at = off
    return found


WEEKEND_AGE_S = 30 * 86400
TYRES_SETUP = b"LOCAL_PLAYER_TiresSetup\x00"
WEEKEND_RESULTS = b"RaceEventRallyWeekendResultsComponent\x00"
WEEKEND_SETTINGS = b"RaceEventRaceSettingsRallyWeekendComponent\x00"
PLAYER = "LOCAL_PLAYER"


def acr_tyres(data):
    """Compounds of the player's tyres on the four wheels and of the spares, as a weekend save keeps them, or None."""
    at = data.find(TYRES_SETUP)
    if at < 0:
        return None

    def text(off):
        word, end = read_text(data, off, CODE, 64)
        if word is None:
            raise ValueError("no text at %d" % off)
        return word, end

    try:
        off = at + len(TYRES_SETUP)
        size, count = struct.unpack_from("<ii", data, off)
        end, off = off + 4 + size, off + 8
        if not 1 <= count <= 16:
            return None
        known = set()
        for _ in range(count):
            name, off = text(off)
            known.add(name)
            for part in range(2):
                values = struct.unpack_from("<i", data, off)[0]
                if not 0 <= values <= 8:
                    return None
                off += 4 + 4 * values + (4 if part == 0 else 32)
        if struct.unpack_from("<i", data, off)[0] != 0:
            return None
        off += 4

        def pairs(off, most):
            found = struct.unpack_from("<i", data, off)[0]
            if not 0 <= found <= most:
                raise ValueError("count %d" % found)
            off, out = off + 4, []
            for _ in range(found):
                key = struct.unpack_from("<i", data, off)[0]
                name, off = text(off + 4)
                out.append((key, name))
            return out, off

        wheels, off = pairs(off, 4)
        spares, off = pairs(off, 8)
    except (ValueError, struct.error):
        return None
    if off != end or sorted(key for key, _ in wheels) != [0, 1, 2, 3] or \
            not all(name in known for _, name in wheels + spares):
        return None

    def compound(name):
        return re.sub(r"_\d+$", "", name)

    return {"wheels": [compound(name) for _, name in sorted(wheels)], "spares": [compound(name) for _, name in spares]}


WEATHERS = ("clear", "light clouds", "heavy clouds", "light fog", "heavy fog", "light rain", "heavy rain", "storm",
            "light snow", "heavy snow", "blizzard")
RALLY = "DefaultRally"
SETTINGS = {"DefaultFreePractice": b"RaceEventRaceSettingsFreePracticeComponent\x00",
            "DefaultTimeAttack": b"RaceEventRaceSettingsTimeAttackComponent\x00", RALLY: WEEKEND_SETTINGS}
SETTINGS_HEAD, BLOCK = 21, 42


def acr_block(data, off):
    """Weather and start time of one stage, from the 42 bytes an Assetto Corsa Rally save keeps for it, or None.

    A value that the game does not write makes the whole block None. Its seed changes each time the game draws
    the block again.
    """
    if off < 0 or off + BLOCK > len(data):
        return None
    kind, roll, random = struct.unpack_from("<BfI", data, off)
    start, seed, wet, snow, speed, grip = struct.unpack_from("<fiffBB", data, off + 24)
    if kind >= len(WEATHERS) or random > 1 or grip > 4 or speed > 16:
        return None
    if not all(math.isfinite(value) for value in (roll, start, wet, snow)):
        return None
    if not (0 <= roll <= 1 and 0 <= start < 86400 and 0 <= wet <= 1 and 0 <= snow <= 1):
        return None
    return {"type": WEATHERS[kind], "random": bool(random), "time_s": int(round(start)), "wet": round(wet, 3),
            "snow": round(snow, 3), "grip": grip, "time_speed": speed, "seed": seed}


def acr_calendar(data, start, end):
    """[(stage code, block)] of a rally weekend's calendar in its settings, or [] where it does not read to its end."""
    found = re.search(rb"[\x05-\x40]\x00\x00\x00((?!RaceEvent)[A-Za-z0-9]*Weekend[A-Za-z0-9]*)\x00", data[start:end])
    if not found:
        return []
    off, out = start + found.end(), []
    try:
        count = struct.unpack_from("<i", data, off)[0]
        off += 4
        if not 1 <= count <= 100:
            return []
        for _ in range(count):
            stage, off = read_text(data, off + 4)
            block, reset = acr_block(data, off), acr_block(data, off + BLOCK)
            zone, after = read_text(data, off + 2 * BLOCK)
            if not stage_code(stage) or block is None or reset is None or zone is None:
                return []
            out.append((stage, block))
            off = after
    except struct.error:
        return []
    return out if off <= end else []


def acr_settings(data):
    """Weather and start time that an Assetto Corsa Rally save keeps for practice, time attack and a rally weekend.

    Gives {mode: {"next": block, "stages": [(stage code, block)]}}. The game draws a mode's block at START, before
    its stage loads. A weekend's START draws one for each stage of its calendar, and the START of each stage makes
    that stage's block the weekend's own.
    """
    out = {}
    for mode, name in SETTINGS.items():
        at = data.find(name)
        if at < 0 or data.find(name, at + 1) >= 0:
            continue
        off = at + len(name)
        try:
            size = struct.unpack_from("<i", data, off)[0]
        except struct.error:
            continue
        end = off + 4 + size
        block = acr_block(data, off + 4 + SETTINGS_HEAD)
        if not SETTINGS_HEAD + BLOCK <= size <= 65536 or end > len(data) or block is None:
            continue
        out[mode] = {"next": block,
                     "stages": acr_calendar(data, off + 4 + SETTINGS_HEAD + BLOCK, end) if mode == RALLY else []}
    return out


def acr_weather(record, settings, before, since):
    """Weather and start time that a new result of a save was driven with, or None.

    A result takes its mode's block. The game draws that block again at a next START of the mode, and a save has
    results from long before. So a block counts for a result only where the save read before, written at since,
    had an equal block and the result's stage started after that. A weekend's block also has to be the one its
    calendar has for that result's stage.
    """
    mode = record.get("mode")
    if not before or mode not in settings or mode not in before or record["at"] <= since:
        return None
    block = settings[mode]["next"]
    if block != before[mode]["next"]:
        return None
    if mode == RALLY and [stage for stage, one in settings[mode]["stages"] if one == block] != [record["stage"]]:
        return None
    return {key: value for key, value in block.items() if key != "seed"}


def acr_weekend(data):
    """Every driver's stage times of a rally weekend kept in an Assetto Corsa Rally save, or None."""
    at, size = data.find(WEEKEND_RESULTS), len(data)
    if at < 0:
        return None

    def text(off):
        word, end = read_text(data, off, PRINTED, 200)
        if word is None:
            raise ValueError("no text at %d" % off)
        return word, end

    drivers = []
    try:
        off = at + len(WEEKEND_RESULTS)
        length, people = struct.unpack_from("<ii", data, off)
        end, off = off + 4 + length, off + 8
        if not 1 <= people <= 500:
            return None
        for _ in range(people):
            name, off = text(off)
            count = struct.unpack_from("<i", data, off)[0]
            off += 4
            if not 0 <= count <= 100:
                return None
            stages = []
            for _ in range(count):
                off = text(off)[1] + 12
                car, off = text(off)
                marks = struct.unpack_from("<i", data, off)[0]
                off += 4
                if not 2 <= marks <= 64:
                    return None
                rows = [struct.unpack_from("<iff", data, off + 12 * k) for k in range(marks)]
                off += 12 * marks
                penalty = struct.unpack_from("<f", data, off)[0]
                off += 12
                if not sound_marks(rows) or not (math.isfinite(penalty) and 0 <= penalty < LONGEST_S):
                    return None
                clock = [row[1] for row in rows]
                stages.append({"car": car, "time_ms": int(round(clock[-1] * 1000)),
                               "splits_ms": [int(round(value * 1000)) for value in clock[1:-1]],
                               "penalty_ms": int(round(penalty * 1000))})
            drivers.append({"name": name, "stages": stages})
        if off != end:
            return None
        if end < size:
            text(end)
    except (ValueError, struct.error):
        return None
    name, order, settings = None, [], data.find(WEEKEND_SETTINGS)
    if settings >= 0:
        start = settings + len(WEEKEND_SETTINGS)
        found = re.search(rb"[\x05-\x40]\x00\x00\x00((?!RaceEvent)[A-Za-z0-9]*Weekend[A-Za-z0-9]*)\x00",
                          data[start:start + 4096])
        name = found.group(1).decode("ascii") if found else None
        off, texts = start + (found.end() if found else 0), []
        while off < min(size - 5, start + 4096):
            try:
                word, end = text(off)
            except (ValueError, struct.error):
                off += 1
                continue
            if not re.fullmatch(r"[A-Za-z0-9_:]+", word):
                off += 1
                continue
            if re.match(r"E?RaceEvent|Default", word):
                break
            texts.append((off, end, word))
            off = end
        order = [word for i, (_, end, word) in enumerate(texts) if STAGE_ID.fullmatch(word)
                 and not (i + 1 < len(texts) and texts[i + 1][0] == end)]
    return {"name": name, "stages": order, "drivers": drivers, "tyres": acr_tyres(data)}


class Importer:
    """Imports past sittings and saved stage records for each game whose config names a source."""

    def __init__(self, panel, config):
        self.panel, self.config = panel, config
        self.save_stamp = {}
        self.status = {}
        self.weekends = {}
        self.settings = {}

    def steam_logs(self):
        pattern = self.panel.source_path("steam_logs")
        return sorted(glob.glob(pattern)) if pattern else []

    def sittings(self, now):
        """Adds each logged session that no seat row of its game overlaps. Returns how many were added."""
        store = self.panel.store
        apps = {str(g["steam_app"]): g["id"] for g in self.config["games"] if g.get("steam_app")}
        added = 0
        spans = [row["ext"].split(":") for row in store.rows("SELECT ext FROM dropped WHERE ext LIKE 'span:%'")]
        for app, start, end in steam_sessions(self.steam_logs(), apps):
            game = apps[app]
            ext = "steam-log:%s:%d" % (game, start)
            if end - start < 60 or end > now or store.one("SELECT 1 AS x FROM dropped WHERE ext = ?", (ext,)):
                continue
            if any(span[1] == game and start < int(span[3]) and end > int(span[2]) for span in spans):
                continue
            clash = store.one(
                "SELECT id FROM seat WHERE game = ? AND start IS NOT NULL AND start < ? AND "
                "coalesce(last_seen, start + seconds) > ?", (game, end, start))
            if clash:
                continue
            store.insert("seat", {"game": game, "start": start, "last_seen": end, "seconds": end - start,
                                  "source": "steam-log", "is_open": 0, "ext": ext, "who": "import", "created": now})
            added += 1
        return added

    def remainders(self, now):
        """Keeps one undated row per game for play time that Steam counts and no dated row covers."""
        store = self.panel.store
        steam = self.panel.steam()
        for game in self.config["games"]:
            count = steam.get(game["id"])
            if not count or store.one("SELECT 1 AS x FROM dropped WHERE ext = ?", ("rest:%s" % game["id"],)):
                continue
            known = store.one("SELECT coalesce(sum(seconds), 0) AS s FROM seat WHERE game = ? AND "
                              "source != 'steam-rest'", (game["id"],))["s"]
            rest = max(0.0, count["minutes"] * 60 - known)
            row = store.one("SELECT * FROM seat WHERE game = ? AND source = 'steam-rest'", (game["id"],))
            if row is None and rest >= 60:
                store.insert("seat", {"game": game["id"], "start": None, "last_seen": None, "seconds": rest,
                                      "source": "steam-rest", "is_open": 0, "who": "import", "created": now})
            elif row is not None and abs(row["seconds"] - rest) >= 60:
                store.write("UPDATE seat SET seconds = ? WHERE id = ?", (rest, row["id"]))

    def named(self, table, game, code, display, extra):
        """The car or stage row for a game's code, matched by code, then by name, else added.

        A row a person named without a code takes the code where its name is the name the code reads as.
        """
        store = self.panel.store
        row = store.one("SELECT * FROM %s WHERE game = ? AND code = ?" % table, (game, code))
        if row:
            return row["id"]
        key = re.sub(r"[^a-z0-9]", "", code.lower())
        for row in store.rows("SELECT * FROM %s WHERE game = ? AND code IS NULL" % table, (game,)):
            if re.sub(r"[^a-z0-9]", "", row["name"].lower()) == key:
                store.write("UPDATE %s SET code = ? WHERE id = ?" % table, (code, row["id"]))
                return row["id"]
        name = display
        same = store.one("SELECT id, code FROM %s WHERE game = ? AND lower(name) = lower(?)" % table, (game, name))
        if same and same["code"] is None:
            store.write("UPDATE %s SET code = ? WHERE id = ?" % table, (code, same["id"]))
            return same["id"]
        if same:
            name = "%s [%s]" % (display, code)
        values = {"game": game, "name": name, "code": code, "who": "import", "created": time.time()}
        values.update(extra)
        return store.insert(table, values)

    def code_placeholder(self, game, record, near):
        """Gives a save record's stage code to the placeholder a person renamed, where the record's run is on it.

        The placeholder keeps its name. A code that a stage row has already is left with that row.
        """
        store = self.panel.store
        if store.one("SELECT 1 AS x FROM stages WHERE game = ? AND code = ?", (game, record["stage"])):
            return
        row = store.one(TELEMETRY_TWIN % ("s.id", RENAMED_PLACEHOLDER),
                        (game, record["time_ms"], near, record["at"], record["at"]))
        if row:
            store.write("UPDATE stages SET code = ? WHERE id = ?", (record["stage"], row["id"]))

    def saves(self, now):
        """Adds each saved stage record not yet imported. Returns how many were added."""
        store, added = self.panel.store, 0
        for game in self.config["games"]:
            save = game.get("save")
            if not save or save.get("kind") != "acr-gvas":
                continue
            path = self.panel.source_path(game["id"] + ".save") or ""
            try:
                stamp = os.stat(path).st_mtime
            except OSError:
                self.status[game["id"]] = "save not found"
                continue
            if self.save_stamp.get(game["id"]) == stamp:
                continue
            with open(path, "rb") as fh:
                data = fh.read()
            records, weekend = acr_records(data), acr_weekend(data)
            settings, (since, before) = acr_settings(data), self.settings.get(game["id"], (0, None))
            if weekend:
                weekend["written"] = stamp
            self.status[game["id"]] = "%d records in the save" % len(records)
            gone = [row["ext"].split(":") for row in store.rows(
                "SELECT ext FROM dropped WHERE ext LIKE ?", ("run:%s:%%" % game["id"],))]
            for record in records:
                lap = record["lap"]
                near = LAP_MS if lap else 2
                ext = "save:%s:%s:%d" % (record["stage"], record["car"], round(record["at"])) + (":%d" % lap if lap else "")
                penalty = record["penalty_ms"] or None
                if store.one("SELECT id FROM runs WHERE ext = ?", (ext,)):
                    if penalty:
                        store.write("UPDATE runs SET penalty_ms = ? WHERE ext = ? AND penalty_ms IS NULL", (penalty, ext))
                    continue
                if store.one("SELECT 1 AS x FROM dropped WHERE ext = ?", (ext,)):
                    continue
                if any(abs(int(one[-2]) - record["time_ms"]) <= near and abs(int(one[-1]) - record["at"]) < 43200
                       for one in gone):
                    continue
                self.code_placeholder(game["id"], record, near)
                named = stage_name(record["stage"])
                stage = self.named("stages", game["id"], record["stage"], named[0],
                                   {"location": named[1]} if named else {})
                car = self.named("cars", game["id"], record["car"], words(record["car"]), {})
                twin = store.one("SELECT id, source FROM runs WHERE game = ? AND car = ? AND stage = ? AND "
                                 "abs(time_ms - ?) <= ? AND abs(at - ?) < 43200 AND (ext IS NULL OR ext NOT LIKE 'save:%') "
                                 "ORDER BY abs(at - ?)",
                                 (game["id"], car, stage, record["time_ms"], near, record["at"], record["at"]))
                twin = twin or store.one(TELEMETRY_TWIN % ("r.id, r.source", ""),
                                         (game["id"], record["time_ms"], near, record["at"], record["at"]))
                weather = acr_weather(record, settings, before, since)
                weather = json.dumps(weather) if weather else None
                if twin:
                    if twin["source"] == "telemetry":
                        store.write("UPDATE runs SET car = ?, stage = ?, splits = ?, ext = ?, penalty_ms = coalesce(penalty_ms, ?), "
                                    "weather = coalesce(weather, ?) WHERE id = ?",
                                    (car, stage, json.dumps(record["splits_ms"]), ext, penalty, weather, twin["id"]))
                    continue
                store.insert("runs", {"at": record["at"], "game": game["id"], "car": car, "stage": stage,
                                      "time_ms": record["time_ms"], "finished": 1, "weather": weather,
                                      "splits": json.dumps(record["splits_ms"]), "source": "save", "ext": ext, "penalty_ms": penalty,
                                      "note": " ".join(["From the save, event %s." % record["event"] if record["event"] else "",
                                                        "Lap %d." % lap if lap else ""]).strip() or None,
                                      "who": "import", "created": now})
                added += 1
            if weekend:
                self.weekend(game["id"], weekend, now)
            else:
                self.last_leg(game["id"])
            self.panel.settle_places(game["id"])
            self.panel.settle_cars(game["id"])
            self.panel.measure_stages(game["id"])
            self.settings[game["id"]] = (stamp, settings)
            self.save_stamp[game["id"]] = stamp
        return added

    def last_leg(self, game):
        """Adds a weekend's last stage to its rally once the save no longer keeps that weekend.

        The last save that kept the weekend gives that stage's tyres, where it was written after the stage began.
        """
        known = self.weekends.pop(game, None)
        if not known or known["done"] != len(known["stages"]) - 1:
            return
        store = self.panel.store
        stage = store.one("SELECT id FROM stages WHERE game = ? AND code = ?", (game, known["stages"][-1]))
        run = stage and store.one("SELECT id FROM runs WHERE game = ? AND stage = ? AND finished = 1 AND rally IS NULL "
                                  "AND at > ? ORDER BY at", (game, stage["id"], known["at"]))
        if run:
            store.write("UPDATE runs SET rally = ?, leg = ? WHERE id = ?", (known["rally"], known["done"] + 1, run["id"]))
        last = store.one("SELECT id, at FROM runs WHERE rally = ? AND leg = ?", (known["rally"], known["done"] + 1))
        if last and known.get("tyres") and (known.get("written") or 0) > last["at"]:
            store.write("UPDATE runs SET tyres = ? WHERE id = ? AND tyres IS NULL", (json.dumps(known["tyres"]), last["id"]))

    def weekend(self, game, found, now):
        """Puts the player's stages of a rally weekend in one rally, each with its leg, penalty, place and field."""
        store = self.panel.store

        def whole(stage):
            return stage["time_ms"] + stage["penalty_ms"]

        me = next((driver for driver in found["drivers"] if driver["name"] == PLAYER), None)
        rally, done, last = None, 0, now - WEEKEND_AGE_S
        for leg, stage in enumerate(me["stages"] if me else [], 1):
            run = rally and store.one("SELECT * FROM runs WHERE rally = ? AND leg = ? AND abs(time_ms - ?) <= 2",
                                      (rally, leg, stage["time_ms"]))
            run = run or store.one("SELECT * FROM runs WHERE game = ? AND finished = 1 AND abs(time_ms - ?) <= 2 "
                                   "AND at > ? ORDER BY at DESC", (game, stage["time_ms"], last))
            if run and store.one("SELECT 1 AS x FROM dropped WHERE ext = ?", ("leg:%d" % run["id"],)):
                if leg == 1:
                    break
                continue
            if not run or (leg > 1 and rally is None):
                break
            if leg == 1:
                rally = run["rally"] or store.insert("rallies", {
                    "at": run["at"], "game": game, "name": words(found["name"]) if found["name"] else "Rally weekend",
                    "car": run["car"], "who": "import", "created": now})
            times = sorted(whole(driver["stages"][leg - 1]) for driver in found["drivers"]
                           if len(driver["stages"]) >= leg)
            if run["rally"] is None:
                store.write("UPDATE runs SET rally = ?, leg = ?, penalty_ms = ? WHERE id = ?",
                            (rally, leg, stage["penalty_ms"] or None, run["id"]))
            if run["rally"] in (None, rally) and run["position"] is None:
                store.write("UPDATE runs SET position = ?, field = ? WHERE id = ?",
                            (times.index(whole(stage)) + 1, len(times), run["id"]))
            done, last, latest = leg, run["at"], run["id"]
        if rally and done:
            if found.get("tyres"):
                store.write("UPDATE runs SET tyres = ? WHERE id = ? AND tyres IS NULL", (json.dumps(found["tyres"]), latest))
            self.weekends[game] = {"rally": rally, "stages": found.get("stages") or [], "done": done, "at": last,
                                   "tyres": found.get("tyres"), "written": found.get("written")}
            totals = sorted(sum(whole(stage) for stage in driver["stages"][:done]) for driver in found["drivers"]
                            if len(driver["stages"]) >= done)
            place = totals.index(sum(whole(stage) for stage in me["stages"][:done])) + 1
            mine = store.one("SELECT name FROM cars WHERE id = (SELECT car FROM rallies WHERE id = ?)", (rally,))

            def car(driver):
                code = driver["stages"][0]["car"]
                known = store.one("SELECT name FROM cars WHERE game = ? AND code = ?", (game, code))
                return mine["name"] if mine and driver is me else known["name"] if known else words(code)

            kept = json.dumps({"drivers": [
                {"name": driver["name"], "me": driver is me, "car": car(driver),
                 "legs": [whole(stage) for stage in driver["stages"]]} for driver in found["drivers"] if driver["stages"]]})
            row = store.one("SELECT standings FROM rallies WHERE id = ?", (rally,))
            if row["standings"] != kept:
                store.write("UPDATE rallies SET standings = ? WHERE id = ?", (kept, rally))
            row = store.one("SELECT position, field, legs, entered FROM rallies WHERE id = ?", (rally,))
            if not row["entered"] and (row["position"], row["field"], row["legs"]) != (place, len(totals), done):
                store.write("UPDATE rallies SET position = ?, field = ?, legs = ? WHERE id = ?",
                            (place, len(totals), done, rally))
        return done

    def saved_run(self, game_id, time_ms, at):
        """Car and stage rows of a game's saved record of a run of this time that began near at, or None."""
        game = next((g for g in self.config["games"] if g["id"] == game_id), None)
        save = (game or {}).get("save")
        if not save or save.get("kind") != "acr-gvas":
            return None
        try:
            with open(self.panel.source_path(game_id + ".save") or "", "rb") as fh:
                found = [one for one in acr_records(fh.read())
                         if abs(one["time_ms"] - time_ms) <= (LAP_MS if one["lap"] else 2) and abs(one["at"] - at) < 1800]
        except OSError:
            return None
        if not found:
            return None
        one = min(found, key=lambda item: abs(item["at"] - at))
        named = stage_name(one["stage"])
        stage = self.named("stages", game_id, one["stage"], named[0], {"location": named[1]} if named else {})
        return self.named("cars", game_id, one["car"], words(one["car"]), {}), stage

    def selection(self, game_id):
        """Car and stage rows of the last stage and car named in a game's save, added when new, or None."""
        game = next((g for g in self.config["games"] if g["id"] == game_id), None)
        save = (game or {}).get("save")
        if not save or save.get("kind") != "acr-gvas":
            return None
        try:
            with open(self.panel.source_path(game_id + ".save") or "", "rb") as fh:
                chosen = acr_selection(fh.read())
        except OSError:
            return None
        if not chosen:
            return None
        named = stage_name(chosen[0])
        stage = self.named("stages", game_id, chosen[0], named[0], {"location": named[1]})
        return self.named("cars", game_id, chosen[1], words(chosen[1]), {}), stage

    def tick(self, now):
        self.sittings(now)
        self.remainders(now)
        self.saves(now)

    def run(self, every):
        while True:
            try:
                self.tick(time.time())
            except Exception as error:
                self.status["error"] = str(error)
            time.sleep(every())
