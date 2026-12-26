# How an app talks to shuffy

For apps written without the Python library. Version 1.

## Connecting

shuffy starts your program in its own folder and sets two environment variables:

| | |
|---|---|
| `SHUFFY_SOCKET` | Path of a Unix stream socket. Connect to it once; there is no second connection |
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
| `{"type": "clicks", "multi": false}` | Changes `multi` later, for example off while a list is open, where clicks should act at once |
| a picture | Shown at once |
| `{"type": "request", "id": 7, "do": "wifi.scan", "args": {}}` | Ask shuffy for something, see [Requests](#requests) |
| `{"type": "quit"}` | You are done. End within 2 seconds |

### From shuffy

| | |
|---|---|
| `{"type": "welcome", "width": 128, "height": 64, "permissions": ["wifi"]}` | The answer to hello |
| `{"type": "frame_done"}` | One picture was dealt with. Send the next one after this |
| `{"type": "input", "name": "move", "value": -2}` | An input. `move` counts steps, the others are 1: `select` (click), `back` (held for a moment), and with `multi` also `double` and `triple`. Ignore names you do not know |
| `{"type": "reply", "id": 7, "ok": true, "result": ...}` | The answer to your request. If it did not work: `"ok": false` and `"error"` with a text for the user |
| `{"type": "event", "name": "music", "value": {...}}` | Something you watch has changed |
| `{"type": "event", "name": "music", "error": "Music is not available"}` | Something you watch does not work any more, with a text for the user. Comes once, and again if the text changes. When it works again, there is an ordinary `event` |
| `{"type": "close"}` | Your screen is gone. Save and end within 2 seconds. It can come right after `welcome` |

Ignore message types you do not know: later versions may add some.

On `back`, go one level back; if there is none, send `quit` and end. An app that ignores it can still be left by holding the knob for 3 seconds.

## Requests

`id` is a whole number of your choice, `do` says what, `args` may be left out. Answers can come in any order, so go by the `id`. At most 8 requests may be open; the next one gets an error. When your app ends, no answers come any more, and what has not been started yet is dropped.

| `do` | `args` | Permission |
|---|---|---|
| `music.toggle`, `music.next`, `music.previous` | | `music` |
| `music.list` | `what`: `playlists`, `artists`, `songs`, `playlist` or `artist`; `id`, for the last two; `first`. The result is `{"total", "items": [{"id", "text"}]}`, at most 50 items from `first` on | `music` |
| `music.letters` | `what`: `artists` or `songs`. The result is a list of `{"letter", "count", "first"}` | `music` |
| `music.play` | `what`: `songs`, `playlist` or `artist`; `id`; `at`, the position to start from; `song`, the `id` of the song there, in case the list has changed meanwhile; `shuffle` | `music` |
| `volume.change` | `steps` | `music` |
| `wifi.scan` | The result is a list of `{"id", "name", "strength", "secure", "known", "connected", "supported"}` | `wifi` |
| `wifi.join` | `id`, from the scan; `password`, or null; `hidden`: true if the user typed the name of a network that does not show itself, `id` is that name then. A wrong password gives the error `Wrong password`, word for word | `wifi` |
| `sound.open` | `rate`, 8000 to 48000; `channels`, 1 or 2. See [Sounds and files](#sounds-and-files) | `sound` |
| `sound.stop` | | `sound` |
| `files.pick` | `suffix`, like `.txt`. The result is `{"name"}`, see [Sounds and files](#sounds-and-files) | |

`music.watch`, `volume.watch` and `wifi.watch` answer with the state now. After that, every change comes as an `event` with the new state, or with an `error` if there is none, for example because the music program stopped.

| State of | |
|---|---|
| `music` | `loaded`: is there a song? `playing`; `ended`: the list is over; `title`, `artist`: may be empty; `elapsed`, `duration`: seconds, `duration` is null if unknown |
| `volume` | `percent`; `output`: `wired` or `bluetooth` |
| `wifi` | `on`; `name` of the network and `address`, null if not connected; `country`, null if nobody has set it yet: Wi-Fi is off until then |

shuffy knows a few more requests, for its own Settings app only.

## Sounds and files

Two replies carry an open file. Such a reply has `"file": true`, and the file comes beside its first byte as ancillary data of the socket (`SCM_RIGHTS`, read it with `recvmsg`). Close it when you are done.

- `sound.open`: the file is the end of a pipe. Write raw sound into it, signed 16-bit, low byte first, and close it at the end. Without `"file"` in the reply there is no sound, because music has the Bluetooth headphones.
- `files.pick`: shuffy shows its own file list. The reply comes when the user has chosen, with the file open for reading and `{"name": "a.txt"}`, or with `{"name": null}` and no file if they went back.

The shared folder itself needs no requests: with the permission `files` or `files-write`, its path is in `SHUFFY_FILES`, and its music may be elsewhere, in `SHUFFY_MUSIC`. Do not follow links in it.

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
