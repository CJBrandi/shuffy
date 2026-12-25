# How an app talks to shuffy

For apps written without the Python library. Version 1.

## Connecting

shuffy starts your program in its own folder and sets two environment variables:

| | |
|---|---|
| `SHUFFY_SOCKET` | Path of a Unix stream socket. Connect to it once |
| `SHUFFY_DATA` | Your folder for saved files |

Only the program shuffy started, or a program it started itself, may connect. What you print is kept as the app's log.

## Messages

| Bytes | |
|---|---|
| 4 | Length of the content, big-endian |
| 1 | `J` (0x4A) for JSON or `F` (0x46) for a picture |
| ... | The content, at most 65536 bytes |

JSON is one UTF-8 object with a text `"type"`. A picture is always 1024 bytes: 128x64 pixels, one bit each, row by row from the top, 16 bytes a row. The highest bit of a byte is its leftmost pixel, 1 is lit.

### From the app

| | |
|---|---|
| `{"type": "hello", "api": 1}` | Must come first, within 10 seconds after the start. Add `"multi": true` to get double and triple clicks; every click then arrives 0.3 seconds later |
| a picture | Shown at once |
| `{"type": "quit"}` | You are done. End within 2 seconds |

### From shuffy

| | |
|---|---|
| `{"type": "welcome", "width": 128, "height": 64, "permissions": ["wifi"]}` | The answer to hello |
| `{"type": "frame_done"}` | One picture was dealt with. Send the next one after this |
| `{"type": "input", "name": "move", "value": -2}` | An input. `move` counts steps, the others are 1: `select` (click), `back` (held for a moment), and with `multi` also `double` and `triple`. Ignore names you do not know |
| `{"type": "close"}` | Your screen is gone. Save and end within 2 seconds. It can come right after `welcome` |

Ignore message types you do not know: later versions may add some.

On `back`, go one level back; if there is none, send `quit` and end. An app that ignores it can still be left by holding the knob for 3 seconds.

## Rules

An app is stopped if it sends something that is not a message, sends a type shuffy does not know, leaves more than 256 KB unread, or does not end in time. End with exit code 0; anything else is shown as "stopped".

## Smallest example

Python, but without the library:

```python
import json, os, socket

s = socket.socket(socket.AF_UNIX)
s.connect(os.environ["SHUFFY_SOCKET"])

def send(kind, content):
    s.sendall(len(content).to_bytes(4, "big") + kind + content)

def receive(size):
    data = b""
    while len(data) < size:
        part = s.recv(size - len(data))
        if not part:
            raise SystemExit
        data += part
    return data

send(b"J", json.dumps({"type": "hello", "api": 1}).encode())
send(b"F", b"\xf0" * 1024)      # stripes
while True:
    length, kind = int.from_bytes(receive(4), "big"), receive(1)
    message = json.loads(receive(length))
    if message["type"] == "close" or message.get("name") == "back":
        break
```
