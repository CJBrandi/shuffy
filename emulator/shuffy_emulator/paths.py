"""Where the emulator keeps its things. Another SHUFFY_EMU_HOME is another, separate shuffy."""

import os
import sys
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
REPO = PACKAGE.parents[1]
HOME = Path(os.environ.get("SHUFFY_EMU_HOME") or Path.home() / ".shuffy-emulator").absolute()
FIRMWARE = HOME / "firmware"        # one folder per version
CARD = HOME / "card"                # what stays when the power goes or the firmware changes, with folders as on Linux
RUN = HOME / "run"                  # the device's memory (/run): empty after every start
FLAGS = HOME / "flags"              # tells the firmware's Python that there is no internet, or that the card is full
DEVICE = HOME / "device.json"       # port and token of the running device
LOG = HOME / "log.txt"
WINDOWS = sys.platform == "win32"
BUNDLED = REPO / "software"         # the firmware that comes along: this repository's, or the app's own copy
