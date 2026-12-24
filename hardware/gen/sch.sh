#!/bin/sh
# Footprints, project file and schematic from design.py, then ERC and check.py --sch.
set -e
cd "$(dirname "$0")" && . ./env.sh
mkdir -p ../reports
python3 gen_fp.py; python3 gen_pro.py; python3 gen_sch.py
$K sch export netlist -o shuffy.net ../shuffy.kicad_sch > /dev/null
$K sch erc --severity-all --exit-code-violations -o ../reports/erc.rpt ../shuffy.kicad_sch || { cat ../reports/erc.rpt; exit 1; }
