"""The firmware's side of the wire to the emulator. One per firmware process.

Messages: 1 letter, 4 bytes length, content. "S" = SPI bytes (first byte: the display's
data/command pin), "J" = JSON.
"""

import json
import os
import socket
import struct
import threading

_real_socket = socket.socket


class Link:
    def __init__(self):
        port, token = os.environ["SHUFFY_EMU"].split(":")
        self._sock = _real_socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.connect(("127.0.0.1", int(port)))
        self._sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._sock.sendall(json.dumps({"token": token, "op": "guest"}).encode() + b"\n")
        self._in = self._sock.makefile("rb")
        first = json.loads(self._in.readline())
        self.levels: dict[int, int] = {int(k): v for k, v in first["levels"].items()}
        self.spi: bool = first["spi"]
        self.encoder: bool = first["encoder"]
        self.on_turn = []           # fn(steps)
        self.on_level = []          # fn(pin, level)
        self.on_stop = None
        self._lock = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()

    def _send(self, kind: bytes, content: bytes):
        with self._lock:
            self._sock.sendall(kind + struct.pack(">I", len(content)) + content)

    def json(self, **message):
        self._send(b"J", json.dumps(message).encode())

    def display(self, content: bytes):
        self._send(b"S", bytes((self.levels.get(25, 0),)) + content)

    def _read(self):
        for line in self._in:
            message = json.loads(line)
            if "turn" in message:
                for fn in self.on_turn:
                    fn(message["turn"])
            elif "level" in message:
                pin, level = message["level"]
                self.levels[pin] = level
                for fn in list(self.on_level):
                    fn(pin, level)
            elif "stop" in message and self.on_stop:
                self.on_stop()


link: Link | None = None        # set by start.py
