"""Pretend evdev: one input device, the knob's rotary-encoder overlay. One event per detent."""

import collections
import select
import socket
import threading
import time

import link as _link


class ecodes:
    EV_SYN, EV_KEY, EV_REL = 0, 1, 2
    SYN_REPORT, REL_X, REL_Y = 0, 0, 1


_Event = collections.namedtuple("InputEvent", "sec usec type code value")


class InputEvent(_Event):
    def timestamp(self):
        return self.sec + self.usec / 1e6


PATH = "/dev/input/event0"
KEPT = 256          # events nobody has read yet. Older ones are lost


def list_devices(input_device_dir="/dev/input"):
    return [PATH] if _link.link.encoder else []


class InputDevice:
    def __init__(self, dev):
        if str(dev) not in list_devices():
            raise FileNotFoundError(2, "No such file or directory", str(dev))
        self.path, self.name, self.phys = PATH, "rotary@11", ""
        self._out, self._in = socket.socketpair()       # a real file number, so that select() works on it
        self._out.setblocking(False)
        self.fd = self._out.fileno()
        self._waiting: collections.deque[InputEvent] = collections.deque(maxlen=KEPT)
        self._lock = threading.Lock()
        _link.link.on_turn.append(self._turned)

    def _turned(self, steps):
        """Never waits: a program may open the dial only to read its name. Linux drops what nobody reads, too."""
        now = time.time()
        with self._lock:
            if not self._waiting:
                self._in.send(b"!")         # one byte for select(), as long as there is something to read
            for _ in range(abs(steps)):
                for kind, code, value in ((ecodes.EV_REL, ecodes.REL_X, 1 if steps > 0 else -1), (ecodes.EV_SYN, ecodes.SYN_REPORT, 0)):
                    self._waiting.append(InputEvent(int(now), int(now % 1 * 1e6), kind, code, value))

    def fileno(self):
        return self.fd

    def read(self):
        """Everything that is waiting. BlockingIOError if nothing is."""
        with self._lock:
            if not self._waiting:
                raise BlockingIOError(11, "Resource temporarily unavailable")
            events = list(self._waiting)
            self._waiting.clear()
            self._out.recv(1)
        return iter(events)

    def read_one(self):
        with self._lock:
            if not self._waiting:
                return None
            event = self._waiting.popleft()
            if not self._waiting:
                self._out.recv(1)
        return event

    def read_loop(self):
        while True:
            select.select([self._out], [], [])
            yield from self.read()

    def capabilities(self, *args, **kwargs):
        return {ecodes.EV_SYN: [0, 2], ecodes.EV_REL: [ecodes.REL_X]}

    def grab(self):
        pass

    ungrab = grab

    def close(self):
        if self._turned in _link.link.on_turn:
            _link.link.on_turn.remove(self._turned)
        self._out.close()
        self._in.close()
