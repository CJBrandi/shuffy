"""The entry for Raspberry Pi Imager (image/manifest.py). The fields are those of Raspberry Pi's own list."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def test_manifest_has_every_field(tmp_path):
    packed, unpacked = tmp_path / "s.img.xz", tmp_path / "s.img"
    packed.write_bytes(b"packed"), unpacked.write_bytes(b"unpacked!" * 1000)
    done = subprocess.run([sys.executable, str(REPO / "image/manifest.py"), "1.2.3", "2026-12-25", "https://example.com/s.img.xz", str(packed), str(unpacked)],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    said = json.loads(done.stdout)
    entry, = said["os_list"]
    device, = said["imager"]["devices"]
    assert set(entry["devices"]) <= set(device["tags"])     # else Imager hides it
    assert set(entry) == {"name", "description", "icon", "url", "extract_size", "extract_sha256", "image_download_size", "image_download_sha256",
                          "release_date", "devices", "init_format"}
    assert entry["extract_size"] == 9000 and entry["extract_sha256"] == hashlib.sha256(unpacked.read_bytes()).hexdigest()
    assert entry["image_download_size"] == 6 and entry["image_download_sha256"] == hashlib.sha256(b"packed").hexdigest()
    assert entry["devices"] == ["pi3-64bit"]            # Imager's tag for the Zero 2 W
    assert entry["init_format"] == "cloudinit-rpi"      # the older one restarts the Pi, which would switch a shuffy off
    assert "1.2.3" in entry["name"] and entry["release_date"] == "2026-12-25" and entry["url"].startswith("https://")


def test_base_is_complete():
    address, digest = (REPO / "image/base.txt").read_text().split()
    assert address.startswith("https://downloads.raspberrypi.com/") and address.endswith("arm64-lite.img.xz") and len(bytes.fromhex(digest)) == 32
