#!/bin/sh
# One routing attempt in its own copy of the project. Usage: one_seed.sh SEED ; result in $S/s<SEED>/
cd "$(dirname "$0")" && . ./env.sh
n=$1; W=$S/s$n; rm -rf "$W"; mkdir -p "$W/hw"; cp -R ../shuffy.pretty ../shuffy.3dshapes ../shuffy.kicad_pro ../shuffy.kicad_sch ../shuffy.kicad_sym ../*-lib-table "$W/hw/"
export SHUFFY_SEED=$n SHUFFY_BOARD=$W/hw/shuffy.kicad_pcb KICAD_CONFIG_HOME=$W/kcfg; mkdir -p "$KICAD_CONFIG_HOME"
{ $PY gen_pcb.py && $PY export_dsn.py $W/b.dsn && (cd $W && java -Xmx1g -jar $FREEROUTING -de b.dsn -do b.ses --router.autorouter.max_passes=${PASSES:-60} -mt 1 --gui.enabled=false --router.optimizer.max_passes=${POLISH:-1}) && $PY finish.py $W/b.ses; } > $W/log 2>&1 || { echo "999 999 $n failed" > $W/score; exit; }
$K pcb drc --severity-all --schematic-parity -o $W/drc.rpt "$SHUFFY_BOARD" > $W/drc.log 2>&1
$PY check.py > $W/check.log 2>/dev/null; c=$(grep -c "^FAIL" $W/check.log); grep -q "rules hold" $W/check.log || c=500
v=$(grep -oE 'Found [0-9]+' $W/drc.log | awk -v c=$c '{s+=$2} END {print s+c}'); [ -s $W/drc.rpt ] || v=998
vias=$(grep -oE 'vias [0-9]+' $W/log | awk '{print $2}'); echo "$v $vias $n" > $W/score
