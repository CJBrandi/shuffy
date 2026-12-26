import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("SHUFFY_EMU_SPEED", "full")      # the tests of the Pi's speed switch it on
sys.path[:0] = [str(ROOT / "emulator"), str(ROOT / "software")]
