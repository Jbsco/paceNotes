#!/bin/bash
# Test gate: unit tests.
exec >&2
python3 -W error::ResourceWarning -m unittest discover -s tests || exit 1
[ -n "${3:-}" ] && touch "$3"
exit 0
