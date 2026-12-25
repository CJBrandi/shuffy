"""What the firmware gets on Windows, tried out on any system: in a process of its own, because it changes Python."""

import os
import subprocess
import sys
from pathlib import Path

LAYER = Path(__file__).resolve().parents[1] / "shuffy_emulator" / "guest" / "layer"

CODE = r"""
import os, selectors, socket, subprocess, sys, threading
path = os.path.join(sys.argv[1], "app.sock")
server = socket.socket(socket.AF_UNIX); server.setblocking(False); server.bind(path); server.listen()
r, w = os.pipe(); os.set_blocking(r, False); os.set_blocking(w, False)
s = selectors.DefaultSelector(); s.register(r, 1); s.register(server, 1)
threading.Timer(0.05, lambda: os.write(w, b"x")).start()
assert [k.fileobj for k, _ in s.select(5)] == [r] and os.read(r, 10) == b"x" and s.select(0) == []

client = socket.socket(socket.AF_UNIX); client.connect(path); client.sendall(b"hello")
assert [k.fileobj for k, _ in s.select(5)] == [server]
c, _ = server.accept()
import struct
if sys.platform == "darwin": pid = struct.unpack("i", c.getsockopt(0, 2, 4))[0]
else: pid = struct.unpack("3i", c.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[0]
assert pid == os.getpid() and c.recv(5) == b"hello"
try: client.recv(1, socket.MSG_DONTWAIT); assert 0
except BlockingIOError: pass
c.close(); assert client.recv(1) == b""

stranger = socket.create_connection(("127.0.0.1", server.getsockname()[1])); stranger.sendall(b"x" * 20)
s.select(5)
try: server.accept(); assert 0
except OSError: pass
assert subprocess.run([sys.executable, "-c", "print(1)"], capture_output=True).stdout.strip() == b"1"
os.close(r); os.close(w)
print("fine")
"""


def test_layer(tmp_path):
    env = {**os.environ, "PYTHONPATH": str(LAYER), "SHUFFY_EMU": "1:x", "SHUFFY_EMU_LAYER": "1"}
    done = subprocess.run([sys.executable, "-c", CODE, str(tmp_path)], env=env, capture_output=True, text=True, timeout=30)
    assert done.stdout == "fine\n", done.stderr
