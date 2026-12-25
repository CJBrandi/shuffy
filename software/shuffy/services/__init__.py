"""The real services: what shuffy does with music, volume and radios on the device.

They have the calls and states of the simulator's pretend ones (sim/pretend.py).
Wi-Fi, Bluetooth and the device's own settings are not built yet.
"""

from ..core.services import Service
from .music import MusicService
from .volume import VolumeService


def real_services() -> list[Service]:
    volume = VolumeService()
    return [volume, MusicService(volume)]
