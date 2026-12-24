#!/bin/sh
# One picture. Called by all.sh, which sets BL (Blender), O (output folder), WIDTH, SPP and THREADS.
case "$1" in step*) out="$O/$1.png"; WIDTH=$((WIDTH * 4 / 5)) ;; *) out="$O/render_$1.png" ;; esac
"$BL" -b --factory-startup -P render/scene.py -- "$1" "$out" "$WIDTH" "$SPP" > "work/render_$1.log" 2>&1
if grep -q '^DONE' "work/render_$1.log" && [ -s "$out" ]; then echo "$1 done"; else echo "FAILED $1"; fi
