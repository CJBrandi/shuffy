#!/bin/sh
# Opens the built app on Linux, on a screen that exists only in memory, and uses the dial with the mouse. For the GitHub job.
#   try_window.sh "emulator/dist/shuffy-emulator"       needs xvfb, xdotool, x11-utils and imagemagick
set -eu
app=$1
fail() { echo "FAILED: $1" >&2; exit 1; }
level() { "$app/emu" status | sed -n 's/.* at \(-[0-9.]*\) dB.*/\1/p'; }
until_seen() {
    for _ in $(seq 60); do "$app/emu" see | grep -q "$1" && return; sleep 0.5; done
    "$app/emu" see; fail "'$1' did not appear"
}
Xvfb :9 -screen 0 1280x1024x24 & screen=$!
export DISPLAY=:9
sleep 2
"$app/shuffy-emulator" & window=$!
trap '"$app/emu" stop; kill $window $screen 2>/dev/null || true' EXIT
for _ in $(seq 60); do xwininfo -name "shuffy emulator" >/dev/null 2>&1 && break; sleep 0.5; done
sleep 5         # emu would start a shuffy that is off, if it came before the window
until_seen "Shuffle"
about=$(xwininfo -name "shuffy emulator")       # xdotool finds no windows where nothing manages them
number() { echo "$about" | sed -n "s/^ *$1: *//p"; }
X=$(number "Absolute upper-left X"); Y=$(number "Absolute upper-left Y")
[ "$(number Width) x $(number Height)" = "915 x 742" ] || fail "the window is $(number Width) x $(number Height)"
xdotool mousemove $((X + 745)) $((Y + 362)); sleep 1
xdotool mousedown 1; sleep 0.1; xdotool mouseup 1
until_seen "30%"
before=$(level)
for _ in 1 2 3 4; do xdotool click 5; sleep 0.1; done
until_seen "38%"
[ "$(printf '%s\n%s\n' "$before" "$(level)" | sort -g | tail -1)" != "$before" ] || fail "turning did not make it louder"
import -window root "$app/../window.png"
color=$(convert "$app/../window.png" -format "%[pixel:p{$((X + 745)),$((Y + 362))}]" info:)
case $color in *"239,106,31"*|*"(206,91,27)"*) ;; *) fail "the dial is $color" ;; esac
echo "the window is fine"
