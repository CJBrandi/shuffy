#!/bin/bash
# Build the shuffy case: STLs, checks, planted-fault self-test, previews. Non-zero exit on any failure.
#   TRIMESH_PY=/path/to/python-with-trimesh ./build.sh      (optional second opinion on the STLs)
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
OPENSCAD=${OPENSCAD:-/opt/homebrew/bin/openscad}
SCR=${SCR:-${TMPDIR:-/tmp}/shuffy-case}
mkdir -p "$HERE/stl" "$HERE/preview" "$SCR"
rm -f "$HERE"/stl/*.stl "$HERE"/preview/*.png
rc=0
python3 -B "$HERE/checks/run_checks.py" "$HERE" "$SCR/check" "$OPENSCAD" || rc=1
echo "---- previews"
python3 -B "$HERE/checks/render.py" "$HERE" "$SCR/render" "$OPENSCAD" || rc=1
exit $rc
