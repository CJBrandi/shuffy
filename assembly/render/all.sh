#!/bin/sh
# All pictures, two at a time. VIEWS="hero board" picks some. Run check.sh first.
cd "$(dirname "$0")/.." || exit 1; P=${CQ_PY:-python3}; O=${OUT:-$(cd .. && pwd)/outputs/pictures}; mkdir -p work/glb work/render "$O"
BL=${BLENDER:-"$HOME/Library/Application Support/Steam/steamapps/common/Blender/Blender.app/Contents/MacOS/Blender"}
/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli pcb export glb --include-pads --include-tracks --include-zones --include-silkscreen --include-soldermask --board-only -f -o work/glb/pcb_main.glb ../hardware/shuffy.kicad_pcb > /dev/null 2>&1
$P -B screen.py && $P -B render/prep.py || exit 1
WIDTH=${WIDTH:-1400} SPP=${SPP:-20} THREADS=${THREADS:-4}; export BL O WIDTH SPP THREADS
printf '%s\n' ${VIEWS:-hero front ports back left right top_edge low inside exploded board board_nodisplay board_back board_left board_right board_top_edge board_flat board_back_flat step1_small_parts step2_front_modules step3_charger_and_boost_on_back step4_pi_from_behind step5_display} | xargs -P 2 -n 1 sh render/one.sh
