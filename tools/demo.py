#!/usr/bin/env python3
"""Builds a static copy of the page with sample data, for a host that serves files only.

    tools/demo.py OUT_DIR [VERSION [REPOSITORY_URL]]

OUT_DIR gets the page's own files, the answers it asks for as JSON files under data/, and demo.js, which
gives the page those answers and refuses every write.
"""
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import imports  # noqa: E402
import pace_notes  # noqa: E402
import sample  # noqa: E402


def storage(panel, folder, now):
    """The storage view of the sample, at the paths of a usual install, with invented captures."""
    panel.paths.update(database=os.path.join(folder, "sample.db"), timing=os.path.join(folder, "timing.json"),
                       config=os.path.join(folder, "config.json"))
    doc = json.loads(json.dumps(panel.storage()).replace(folder, "~/.local/state/pace-notes"))
    doc["files"][1]["path"] = "~/.config/pace-notes/config.json"
    doc["database"]["path"] = "~/.local/state/pace-notes/pace-notes.db"
    caps = doc["captures"]
    caps["files"] = [{"name": "%s-%s.pncap.gz" % (game, time.strftime("%Y%m%d-%H%M%S", time.localtime(now - back))), "game": game,
                      "bytes": size, "at": now - back, "kept": back > 100000}
                     for game, back, size in (("acr", 900, 13644698), ("acr", 4200, 14181761), ("dr2", 90000, 9710233),
                                              ("acr", 176000, 15106749), ("acr", 181000, 14403384))]
    caps["bytes"] = sum(row["bytes"] for row in caps["files"])
    caps["share"] = caps["bytes"] / (caps["keep_mb"] * 1e6)
    return doc


def sources(state):
    """Game files as a usual install finds them, with figures of the sample."""
    day = time.strftime("%d %b %Y", time.localtime(state["now"]))
    sittings = len([row for row in state["seat"] if row["start"]])
    steam = "~/.local/share/Steam"
    return {"sources": [
        {"key": "acr.save", "label": "Assetto Corsa Rally save", "path": steam + "/" + imports.ACR_SAVE % "3917090", "from": "usual",
         "set": False, "ok": True, "detail": "%d stage records, latest %s" % (len([run for run in state["runs"] if run["game"] == "acr"]), day)},
        {"key": "steam_logs", "label": "Steam process logs", "path": steam + "/logs/gameprocess_log*.txt", "from": "usual", "set": False,
         "ok": True, "detail": "3 log files, %d sittings of these games, latest %s" % (sittings, day)},
        {"key": "steam_localconfig", "label": "Steam play time", "path": steam + "/userdata/*/config/localconfig.vdf", "from": "usual",
         "set": False, "ok": True, "detail": "play time of Assetto Corsa Rally and DiRT Rally 2.0"}],
        "steam": {"folders": [steam], "libraries": [steam]}}


def build(out, version="", repository="", now=None):
    """Writes the site into out and returns the names of its data files."""
    os.makedirs(os.path.join(out, "data"), exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        made = sample.build(os.path.join(folder, "sample.db"), now)
        config = pace_notes.load_config(os.devnull + ".none")
        config.update(steam_localconfig="", steam_logs="")
        store = pace_notes.Store(os.path.join(folder, "sample.db"))
        panel = pace_notes.Panel(config, store)
        panel.version = version
        state = panel.state()
        state.update(update=None, imports={}, repository=repository, read_only=True,
                     steam={game: {"minutes": minutes + 7, "last_played": None} for game, minutes in made["minutes"].items()},
                     telemetry={"acr": {"port": 20778, "packets": 48210, "bytes": 0, "last": state["now"], "rate": 100.0, "fault": None,
                                        "faults": 0, "capture": None, "bridge": "running inside the game's container"},
                                "dr2": {"port": 20777, "packets": 0, "bytes": 0, "last": None, "rate": 0.0, "fault": None,
                                        "faults": 0, "capture": None, "bridge": None}})
        files = {"state": state, "timing": panel.timing_rows(), "library": panel.library_view(), "storage": storage(panel, folder, state["now"]),
                 "sources": sources(state)}
        runs = {run["id"]: run for run in state["runs"]}
        pairs = {}
        for ident in state["traced"]:
            files["trace-%s" % ident] = panel.trace(ident)
            run = runs[int(ident)]
            pairs.setdefault((run["stage"], run["car"]), []).append(run)
        for (stage, car), found in pairs.items():
            if len(found) > 1:
                files["heat-%d-%d" % (stage, car)] = panel.heat({"stage": stage, "car": car})
        latest = max((run for run in runs.values() if str(run["id"]) in state["traced"] or run["id"] in state["traced"]),
                     key=lambda run: run["at"])
        rows = files["trace-%s" % latest["id"]]["rows"]
        files["live"] = {"about": {"game": "acr", "status": "live", "max_rpm": 6500, "decoded": True}, "rate": 100,
                         "before": sample.driven(rows), "rows": sample.drive(rows, rate=100)}
        store.db.close()
    for name, doc in files.items():
        with open(os.path.join(out, "data", name + ".json"), "w", encoding="utf-8") as fh:
            json.dump(doc, fh, separators=(",", ":"))
    for name, _ in pace_notes.STATIC.values():
        shutil.copy(os.path.join(ROOT, name), os.path.join(out, name))
    shutil.copy(os.path.join(ROOT, "tools", "demo.js"), os.path.join(out, "demo.js"))
    with open(os.path.join(out, "index.html"), encoding="utf-8") as fh:
        page = fh.read()
    tag = '<script src="app.js"></script>'
    if page.count(tag) != 1:
        raise SystemExit("demo: index.html does not load app.js in one place")
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(page.replace(tag, '<script src="demo.js"></script>\n' + tag))
    open(os.path.join(out, ".nojekyll"), "w").close()
    return sorted(files)


if __name__ == "__main__":
    if not 2 <= len(sys.argv) <= 4:
        sys.exit("usage: demo.py OUT_DIR [VERSION [REPOSITORY_URL]]")
    print("demo: %d data files in %s" % (len(build(*sys.argv[1:4])), sys.argv[1]))
