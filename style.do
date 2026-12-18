#!/bin/bash
# Style gate: sources parse and pass lint, markdown passes the prose gate, the design ledger counts up without
# a gap, docs/library.md matches library.json, and tracked files pass a hygiene scan.
exec >&2
FAIL=0

PY="pace_notes.py telemetry.py imports.py decode.py recorder.py update.py names_dr2.py pace-notes tools/*.py tests/*.py"

echo "== 1/4  Sources parse"
for f in $PY; do
    python3 -c "import ast,sys; ast.parse(open(sys.argv[1]).read(), sys.argv[1])" "$f" || FAIL=1
done
if command -v node >/dev/null 2>&1; then
    node --check app.js || FAIL=1
    node --check look.js || FAIL=1
    for f in tools/*.js tools/*.mjs; do
        node --check "$f" || FAIL=1
    done
else
    echo "  node not found - app.js not checked"
fi
for f in install-service.sh bridge/build.sh packaging/*.sh style.do test.do e2e.do verify.do; do
    bash -n "$f" || FAIL=1
done

echo "== 2/4  Lint"
if python3 -c "import pyflakes" >/dev/null 2>&1; then
    # shellcheck disable=SC2086
    python3 -m pyflakes $PY || FAIL=1
else
    echo "  pyflakes not found - Python sources not linted"
fi

echo "== 3/4  Prose gate"
MD=$(git ls-files '*.md')
if [ -n "$MD" ]; then
    # shellcheck disable=SC2086
    python3 tools/prose_check.py $MD || FAIL=1
fi

if [ -f DESIGN.md ]; then
    GOT=$(grep -o -E '^## D[0-9]+\.' DESIGN.md | tr -d '#D. ' | tr '\n' ' ')
    WANT=$(seq -s ' ' 1 "$(echo "$GOT" | wc -w)")
    if [ "$GOT" != "$WANT " ]; then
        echo "  DESIGN.md entries are not D1 to D$(echo "$GOT" | wc -w) in order: $GOT"
        FAIL=1
    fi
fi

python3 tools/library_doc.py --check || FAIL=1

echo "== 4/4  Hygiene scan of tracked files"
FILES=$(git ls-files | grep -v -E '^(LICENSE|style\.do)$')
check () {
    # shellcheck disable=SC2086
    HITS=$(grep -n -I "${@:2}" $FILES 2>/dev/null || true)
    if [ -n "$HITS" ]; then
        echo "  $1:"
        echo "$HITS" | cut -c1-160 | sed 's/^/    /'
        FAIL=1
    fi
}
check "home folder path" -E '(/home|/Users)/[A-Za-z0-9._-]+|[A-Z]:\\Users\\'
check "private network address" -E '(^|[^0-9.])(10\.[0-9]{1,3}|192\.168|172\.(1[6-9]|2[0-9]|3[01]))\.[0-9]{1,3}\.[0-9]{1,3}([^0-9]|$)'
check "mail address" -E '[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}'
check "token or private key" -E 'gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|AKIA[0-9A-Z]{16}|xox[abp]-[A-Za-z0-9-]{10,}|BEGIN [A-Z ]*PRIVATE KEY'

if [ "$FAIL" -ne 0 ]; then
    echo "style: FAILED"
    exit 1
fi
echo "style: clean"
[ -n "${3:-}" ] && touch "$3"
exit 0
