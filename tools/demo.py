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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import pace_notes  # noqa: E402
import sample  # noqa: E402


def frames(rows, start=40.0, seconds=80.0, every=0.1):
    """Live readings ten times a second, from one part of a trace."""
    out, clock, at, end = [], start, 0, rows[-1]
    while clock < min(start + seconds, end[1]):
        while at + 1 < len(rows) and rows[at + 1][1] <= clock:
            at += 1
        row = rows[at]
        out.append({"stage_time": round(clock, 2), "distance": row[0], "length": end[0], "speed_kmh": row[2], "throttle": row[3],
                    "brake": row[4], "steer": row[5], "clutch": 0.0, "gear": row[6], "rpm": row[7], "max_rpm": 6500,
                    "progress": round(row[0] / end[0], 4), "status": "live"})
        clock += every
    return out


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
                     telemetry={"acr": {"port": 20778, "packets": 48210, "bytes": 0, "last": state["now"], "rate": 60.0, "fault": None,
                                        "faults": 0, "capture": None, "bridge": "running inside the game's container"},
                                "dr2": {"port": 20777, "packets": 0, "bytes": 0, "last": None, "rate": 0.0, "fault": None,
                                        "faults": 0, "capture": None, "bridge": None}})
        files = {"state": state, "timing": panel.timing_rows()}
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
        files["live"] = frames(files["trace-%s" % latest["id"]]["rows"])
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
