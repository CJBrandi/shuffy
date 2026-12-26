#!/bin/sh
# Does the launcher get what it needs once, and again when requirements.txt has changed?
# Uses ~/.shuffy-emulator/venv, and breaks it for a moment: meant for GitHub's computers, or with another HOME.
#   try_launcher.sh emulator/emu       or emulator/emu.cmd on Windows
set -eu
emu=$1
venv=$HOME/.shuffy-emulator/venv
python=$venv/bin/python
case $emu in *.cmd) python=$venv/Scripts/python.exe ;; esac

fail() { echo "FAILED: $1" >&2; exit 1; }
[ ! -e "$venv/ready" ] || fail "$venv is there already: this needs a computer without it"
"$emu" --help | grep -q "emu do" || fail "no help"
[ ! -e "$venv" ] || fail "asking for help installs something"

gets() { "$emu" stop 2>&1 >/dev/null | grep -c "Getting" || true; }

[ "$(gets)" = 1 ] || fail "the first start does not say that it gets something"
"$python" -c "import jeepney, luma.oled, pygame, tinytag" || fail "something is missing after the first start"
[ "$(gets)" = 0 ] || fail "the second start gets everything again"

"$python" -m pip uninstall -q -y jeepney
echo "an older list" > "$venv/ready"
[ "$(gets)" = 1 ] || fail "a changed requirements.txt is not noticed"
"$python" -c "import jeepney" || fail "the new package was not installed"
[ "$(gets)" = 0 ] || fail "it does not remember that it is up to date"
echo "the launcher is fine"
