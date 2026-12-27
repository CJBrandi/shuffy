"""The list with one entry that Raspberry Pi Imager needs to offer the image and to put its settings on it:
python3 image/manifest.py <version> <date> <address of the .img.xz> <the .img.xz> <the unpacked image>"""

import hashlib
import json
import sys
from pathlib import Path


def sha256(path: Path) -> str:
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def entry(version: str, date: str, url: str, image: Path, unpacked: Path) -> dict:
    return {
        "name": f"Shuffy OS {version}",
        "description": "For the shuffy, with a Raspberry Pi Zero 2 W. Raspberry Pi OS Lite with shuffy installed",
        "icon": "https://downloads.raspberrypi.com/imager/icons/RPi_Zero_2_W.png",
        "url": url,
        "extract_size": unpacked.stat().st_size,
        "extract_sha256": sha256(unpacked),
        "image_download_size": image.stat().st_size,
        "image_download_sha256": sha256(image),
        "release_date": date,
        "devices": ["pi3-64bit"],           # Imager's tag for the Zero 2 W
        "init_format": "cloudinit-rpi",     # the older kind restarts the Pi once, and that switches a shuffy off
    }


# Without this, Imager asks which Pi it is, and offers all of them
SHUFFY = {
    "name": "shuffy",
    "description": "Raspberry Pi Zero 2 W",
    "icon": "https://downloads.raspberrypi.com/imager/icons/RPi_Zero_2_W.png",
    "tags": ["pi3-64bit"],
    "default": True,
    "matching_type": "exclusive",
    "capabilities": [],
}

if __name__ == "__main__":
    version, date, url, image, unpacked = sys.argv[1:]
    print(json.dumps({"imager": {"devices": [SHUFFY]}, "os_list": [entry(version, date, url, Path(image), Path(unpacked))]}, indent=2))
