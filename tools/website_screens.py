"""Makes the screens on the website, website/assets/os_*.png:   python tools/website_screens.py

They come from the demo on the page, which a test compares with Shuffy OS pixel by pixel. Run it again after a
screen has changed. It needs Pillow and node.
"""

import json
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

REPO = Path(__file__).resolve().parents[1]
SITE, RUNNER = REPO / "website/assets", REPO / "software/tests/platform/website_demo.js"
GLASS, LIT = (0x1F, 0x22, 0x26), (0xD6, 0xE8, 0xF0)

BACK, MENU, CLICK, SEARCHED = ("hold", 700), ("hold", 3100), ("click",), ("wait", 1300)
JOIN_CAFE = [("turn", 2), CLICK, ("turn", 1), CLICK, SEARCHED, ("turn", 1), CLICK, SEARCHED, CLICK]
SCREENS = {
    "music": [("wait", 71000)],
    "drop": [MENU, *JOIN_CAFE, MENU, ("turn", 2), CLICK],
    "nearby": [MENU, *JOIN_CAFE, MENU, ("turn", 3), CLICK, SEARCHED],
    "settings": [MENU, *JOIN_CAFE, BACK],
    "apps": [MENU, ("turn", 1), CLICK, CLICK, SEARCHED],
    "breakout": [MENU, ("turn", 3), CLICK, CLICK, ("wait", 2300)],
}


def main():
    font = Image.open(SITE / "font.png").convert("RGBA").getchannel("A")
    rows = ["".join("1" if font.getpixel((x, y)) > 127 else "0" for x in range(font.width)) for y in range(font.height)]
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder, "font.json")
        file.write_text(json.dumps(rows))
        for name, steps in SCREENS.items():
            done = subprocess.run(["node", RUNNER, SITE / "player.js", file, json.dumps(steps), "0.284713"], check=True, capture_output=True, text=True)
            lit = Image.frombytes("1", (128, 64), bytes.fromhex(done.stdout.split()[-1]))
            picture = Image.new("P", lit.size, 0)
            picture.putpalette([*GLASS, *LIT])
            picture.paste(1, mask=lit)
            picture.save(SITE / f"os_{name}.png", optimize=True, bits=1)


if __name__ == "__main__":
    main()
