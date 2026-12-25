"""Starts the firmware: `python start.py <module>`, as shuffy.service would, with the pretend Pi modules in reach.

Only this process gets the pins. Apps that the firmware starts do not, as on the real one.
"""

import os
import runpy
import signal
import socket
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[0] = str(HERE)
import link as _link  # noqa: E402


class _Socket(socket.socket):
    """systemd's notify socket goes to the emulator."""

    def sendto(self, data, *rest):
        if rest and rest[-1] == "shuffy-emulator":
            _link.link.json(notify=data.decode())
            return len(data)
        return super().sendto(data, *rest)


def main():
    module = sys.argv[1]
    _link.link = _link.Link()
    if sys.platform == "win32":         # has no real SIGTERM
        import _thread
        _link.link.on_stop = lambda: _thread.interrupt_main(signal.SIGTERM)
    socket.socket = _Socket
    os.environ["NOTIFY_SOCKET"] = "shuffy-emulator"
    sys.path[0:1] = [os.getcwd(), str(HERE / "pi")]
    sys.modules["link"] = _link
    del sys.argv[1]
    threading.current_thread().name = "MainThread"
    runpy.run_module(module, run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
