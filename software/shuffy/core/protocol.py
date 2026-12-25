"""Messages between the core and an app, over a Unix socket. See docs/apps/protocol.md.

One message: length of the content (4 bytes, big-endian), kind (1 byte), content.
Kind "J" is a JSON object with a text "type". Kind "F" is one screen: 128x64, one bit
per pixel, row by row, the leftmost pixel in the highest bit of each byte.
"""

import json

VERSION = 1
FRAME_BYTES = 128 * 64 // 8
MAX_MESSAGE = 65536
_HEAD = 5


class ProtocolError(ValueError):
    """The other side sent something that is not a message."""


def _pack(kind: bytes, content: bytes) -> bytes:
    if len(content) > MAX_MESSAGE:
        raise ValueError(f"message of {len(content)} bytes, the limit is {MAX_MESSAGE}")
    return len(content).to_bytes(4, "big") + kind + content


def encode_json(message: dict) -> bytes:
    return _pack(b"J", json.dumps(message, ensure_ascii=False).encode("utf-8"))


def encode_frame(frame: bytes) -> bytes:
    if len(frame) != FRAME_BYTES:
        raise ValueError(f"a frame has {FRAME_BYTES} bytes, not {len(frame)}")
    return _pack(b"F", bytes(frame))


def _decode_json(content: bytes) -> dict:
    try:
        message = json.loads(content.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise ProtocolError(f"not JSON: {exc}") from None
    if not isinstance(message, dict) or not isinstance(message.get("type"), str):
        raise ProtocolError("a JSON message must be an object with a text \"type\"")
    return message


class Decoder:
    """Turns a stream of bytes, cut anywhere, back into messages."""

    def __init__(self):
        self._buffer = bytearray()

    def feed(self, data: bytes) -> list[dict | bytes]:
        self._buffer += data
        out: list[dict | bytes] = []
        while len(self._buffer) >= _HEAD:
            size, kind = int.from_bytes(self._buffer[:4], "big"), self._buffer[4:5]
            if kind not in (b"J", b"F"):
                raise ProtocolError(f"unknown message kind {bytes(kind)!r}")
            if size > MAX_MESSAGE or (kind == b"F" and size != FRAME_BYTES):
                raise ProtocolError(f"wrong message size {size}")
            if len(self._buffer) < _HEAD + size:
                break
            content = bytes(self._buffer[_HEAD:_HEAD + size])
            del self._buffer[:_HEAD + size]
            out.append(content if kind == b"F" else _decode_json(content))
        return out
