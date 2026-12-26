"""Tests with the real MPD, ALSA, NetworkManager, BlueZ and BlueALSA, on pretend radios and a pretend sound card.

They load kernel modules, replace files in /etc and run as root. So only on a computer that is thrown away
afterwards: a virtual machine with Debian, and SHUFFY_REAL=1. Otherwise they are left out.
"""

import os
import subprocess
import time

import pytest

if os.environ.get("SHUFFY_REAL") != "1":
    collect_ignore_glob = ["test_*.py"]


def run(*args, check=True, **options):
    return subprocess.run(args, check=check, capture_output=True, text=True, timeout=30, **options).stdout


def until(condition, seconds=10.0, what="it did not happen"):
    end = time.monotonic() + seconds
    while not (result := condition()):
        assert time.monotonic() < end, what
        time.sleep(0.05)
    return result


@pytest.fixture(scope="session")
def card():
    """What is played on device 0 of this card can be recorded from its device 1."""
    from pathlib import Path
    etc = Path(__file__).parents[2] / "etc"
    run("modprobe", "snd-aloop", "id=sndrpihifiberry", "pcm_substreams=1")     # one, like the real DAC: the mixer needs that
    Path("/etc/asound.conf").write_text((etc / "asound-os.conf").read_text())
    Path("/etc/mpd.conf").write_text((etc / "mpd-os.conf").read_text())
    until(lambda: "sndrpihifiberry" in Path("/proc/asound/cards").read_text())
    return "sndrpihifiberry"
