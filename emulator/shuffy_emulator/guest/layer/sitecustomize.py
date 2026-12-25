"""Loaded by every Python the firmware starts, itself and its apps.

1. MPD is at the emulator's port, not at 6600: a real MPD on this computer is left alone.
2. On Windows, Python lacks some of what Linux has. This supplies just enough of it:
   Unix sockets, pipes that select() can wait for, process groups.
   SHUFFY_EMU_LAYER=1 switches that on elsewhere, for tests.
"""

import os
import socket
import sys

if "SHUFFY_EMU_MPD" in os.environ:
    _create = socket.create_connection
    _connect = socket.socket.connect

    def _where(address):
        if isinstance(address, tuple) and len(address) >= 2 and address[1] == 6600 and address[0] in ("127.0.0.1", "localhost", "::1"):
            return ("127.0.0.1", int(os.environ["SHUFFY_EMU_MPD"]))
        return address

    def create_connection(address, *args, **kwargs):
        return _create(_where(address), *args, **kwargs)

    class _Routed(socket.socket):
        def connect(self, address):
            return super().connect(_where(address))

    socket.create_connection = create_connection
    socket.socket = _Routed

if os.environ.get("SHUFFY_EMU") and (sys.platform == "win32" or os.environ.get("SHUFFY_EMU_LAYER")):
    import unixlike  # noqa: F401
