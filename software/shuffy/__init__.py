"""shuffy: software for the shuffy pocket computer (Raspberry Pi Zero 2 W). Apps start with: from shuffy import App"""


def __getattr__(name):      # loaded only when asked for: the music player starts without it
    if name == "App":
        from .sdk.app import App
        return App
    if name == "Screen":
        from .sdk.screen import Screen
        return Screen
    raise AttributeError(f"module 'shuffy' has no attribute {name!r}")
