#!/bin/sh
# Order files (Gerbers + drill, zipped), schematic PDF, STEP and pictures into outputs/. Refuses a board that fails DRC or check.py.
cd "$(dirname "$0")" && . ./env.sh; O=$(cd ../.. && pwd)/outputs; B=../shuffy.kicad_pcb; T=$S/fab; rm -rf "$T"; mkdir -p "$T/g" "$T/pic" "$O/pictures"
$K pcb drc --severity-all --schematic-parity --exit-code-violations -o ../reports/drc.rpt $B > /dev/null || { echo "DRC not clean"; exit 1; }
$PY check.py > ../reports/check.txt 2>/dev/null || { cat ../reports/check.txt; exit 1; }
$K pcb export gerbers -o "$T/g/" -l F.Cu,B.Cu,F.Mask,B.Mask,F.SilkS,B.SilkS,Edge.Cuts --subtract-soldermask --no-protel-ext $B > /dev/null || exit 1
$K pcb export drill -o "$T/g/" --format excellon --excellon-separate-th $B > /dev/null || exit 1
rm -f "$O/shuffy_gerbers.zip"; (cd "$T/g" && zip -q "$O/shuffy_gerbers.zip" *)
$PY - 2>/dev/null <<'P'
from pcblib import *
T = os.environ['S'] + '/fab/pic/'
b = pcbnew.LoadBoard(BOARD_FILE)
for f in b.GetFootprints(): f.Models().clear()
pcbnew.SaveBoard(T + 'bare.kicad_pcb', b)
P
cp -R ../shuffy.3dshapes "$T/pic/"
r() { $K pcb render --quality basic -w 1400 -h ${4:-1400} --zoom ${5:-0.95} --background opaque $3 -o "$O/pictures/$2.png" "$T/pic/$1.kicad_pcb" > /dev/null 2>&1 || echo "no picture $2"; }
rm -f "$O"/pictures/board_*.png      # the pictures with parts come from assembly/render/all.sh
mkdir -p "$O/pictures"; r bare board_front "--side top" 900 1.0 & r bare board_back "--side bottom" 900 1.0 & $K sch export pdf -o "$O/shuffy_schematic.pdf" ../shuffy.kicad_sch > /dev/null 2>&1 & wait
unzip -l "$O/shuffy_gerbers.zip" | tail -12; ls "$O/pictures"
