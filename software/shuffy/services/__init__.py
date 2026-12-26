"""The real services: what shuffy does with music, volume, radios and the device itself.

They have the calls and states of the simulator's pretend ones (sim/pretend.py).
"""

from collections.abc import Callable

from ..core.services import Service
from ..core.settings import Settings
from ..manifest import Manifest


def real_services(settings: Settings, apps: Callable[[], list[Manifest]], bus=None) -> list[Service]:
    from ..bus import Bus       # not above: the simulator needs parts of this folder, but not jeepney
    from .bluetooth import BluetoothService
    from .music import MusicService
    from .sound import SoundService
    from .system import SystemService
    from .volume import VolumeService
    from .wifi import WifiService
    bus = bus or Bus()
    volume = VolumeService()
    music = MusicService(volume)
    music.begin()
    bluetooth = BluetoothService(bus, volume, music)
    bluetooth.begin()           # at once: known headphones may connect by themselves
    return [volume, SoundService(volume), music, WifiService(bus), bluetooth, SystemService(settings, apps, bus)]
