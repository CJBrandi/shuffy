# tools and scratch folder for the shuffy board scripts
export K=/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli
export PY=/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3
export FREEROUTING=${FREEROUTING:-$HOME/Applications/Freerouting/freerouting-2.5.0.jar}
export S=${SHUFFY_TMP:-${TMPDIR:-/tmp}/shuffy-pcb}
export KICAD_CONFIG_HOME=$S/kcfg PYTHONDONTWRITEBYTECODE=1
mkdir -p "$S" "$KICAD_CONFIG_HOME"
