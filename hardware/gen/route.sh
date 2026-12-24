#!/bin/sh
# Place, route, pour GND, DRC with schematic parity: several seeds at once (JOBS at a time), keeps the clean board with the fewest vias. Run sch.sh first.
cd "$(dirname "$0")" && . ./env.sh
SEEDS=${SEEDS:-"27 25 26 23 22 24"}
for s in $SEEDS; do rm -f $S/s$s/score; done
echo $SEEDS | tr ' ' '\n' | xargs -P ${JOBS:-4} -n 1 ./one_seed.sh
echo "violations vias seed"; best=$(for s in $SEEDS; do cat $S/s$s/score; done | sort -n -k1 -k2 | tee /dev/stderr | head -1)
set -- $best; cp $S/s$3/hw/shuffy.kicad_pcb ../shuffy.kicad_pcb; cp $S/s$3/drc.rpt ../reports/drc.rpt
[ "$1" = 0 ] || { sed -n '5,60p' ../reports/drc.rpt; grep FAIL $S/s$3/check.log; }
cp $S/s$3/check.log ../reports/check.txt
[ "$1" = 0 ]
