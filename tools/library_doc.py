#!/usr/bin/env python3
"""Writes docs/library.md, the list of included lessons, drills, setup lessons and regimens, from library.json.

    tools/library_doc.py            write the file
    tools/library_doc.py --check    exit 1 when the file differs from what library.json gives
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE, TARGET = os.path.join(ROOT, "library.json"), os.path.join(ROOT, "docs", "library.md")


def anchor(text):
    return "".join(c for c in text.lower().replace(" ", "-") if c.isalnum() or c == "-")


def render(lib):
    levels, kinds, items = lib["levels"], lib["kinds"], lib["items"]
    byid = {item["id"]: item for item in items}
    tops = list(dict.fromkeys(item["path"][0] for item in items))
    out = ["# Included library", "",
           "paceNotes includes these lessons, drills, setup lessons and regimens. The practice plan's Library button opens them, "
           "and `pace-notes library` and `pace-notes regimens` list them. `tools/library_doc.py` writes this file from `library.json`.",
           "", "Levels: " + ", ".join("%s %s" % (key, name.lower()) for key, name in levels.items()) + ".", "", "## Contents", ""]
    out += ["- [%s](#%s)" % (top, anchor(top)) for top in tops] + ["- [Regimens](#regimens)", ""]
    for top in tops:
        out += ["## " + top, ""]
        for sub in dict.fromkeys(item["path"][1] for item in items if item["path"][0] == top):
            out += ["### " + sub, ""]
            for item in (one for one in items if one["path"] == [top, sub]):
                tags = [kinds[item["kind"]].lower(), "level %d" % item["level"]] + (["for " + " or ".join(item["drive"])] if item.get("drive") else [])
                fill = (item.get("which") or {}).get("fill")
                if fill:
                    tags.append("calendar of " + {"seat": "seat time", "notes": "notes"}.get(fill) if fill != "changes"
                                else "calendar of %s changes" % (item["which"].get("kind") or "setup and rig"))
                out += ["**%s**, %s, id `%s`" % (item["title"], ", ".join(tags), item["id"]), "", item["text"], ""]
                if item.get("criterion"):
                    out += ["Move on when: " + item["criterion"], ""]
    out += ["## Regimens", ""]
    for regimen in sorted(lib["regimens"], key=lambda one: one["level"]):
        tags = ["level %d" % regimen["level"]] + (["for " + " or ".join(regimen["drive"])] if regimen.get("drive") else [])
        out += ["### " + regimen["title"], "", "%s, id `%s`. %s" % (", ".join(tags).capitalize(), regimen["id"], regimen["text"]), ""]
        out += ["%d. %s" % (n, byid[step]["title"]) for n, step in enumerate(regimen["steps"], 1)] + [""]
    return "\n".join(out)


def main(args):
    with open(SOURCE, encoding="utf-8") as fh:
        text = render(json.load(fh))
    if args == ["--check"]:
        try:
            with open(TARGET, encoding="utf-8") as fh:
                same = fh.read() == text
        except OSError:
            same = False
        if not same:
            print("docs/library.md differs from library.json. fix: run tools/library_doc.py")
            return 1
        return 0
    if args:
        print(__doc__.strip())
        return 3
    with open(TARGET, "w", encoding="utf-8") as fh:
        fh.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
