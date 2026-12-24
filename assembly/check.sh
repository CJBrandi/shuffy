#!/bin/sh
# Real-part collision check. Needs a python with cadquery, trimesh, manifold3d, python-fcl, scipy (CQ_PY).
cd "$(dirname "$0")" || exit 1; P=${CQ_PY:-python3}; K=/Applications/KiCad/KiCad.app/Contents; B=../hardware/shuffy.kicad_pcb; mkdir -p work
$K/Frameworks/Python.framework/Versions/Current/bin/python3 -B pads.py $B work/pads.json 2>/dev/null
$K/MacOS/kicad-cli pcb export step --board-only -f -o work/board.step $B > /dev/null 2>&1
$P -B cache.py && $P -B place.py && $P -B check_fit.py "$@"
