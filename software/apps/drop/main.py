"""Drop: shows an address and a code, and a phone on the same Wi-Fi sends files to shuffy.

The server is in receive.py. It runs only while this app is open.
"""

import textwrap

import receive

from shuffy import App

app = App()
server = receive.Receiver(app.files)
server.start()
address = receive.local_address()
server.set_address(address)


@app.on_tick(fps=4)
def tick(dt):
    global address
    address = receive.local_address()       # Wi-Fi may come and go while this is open
    server.set_address(address)


@app.on_select
def select():
    status = server.status()
    if status.locked:
        server.new_code()
    elif status.active:
        return
    server.clear()


@app.on_close
def close():
    server.stop()


def files(number: int) -> str:
    return f"{number} file" + ("s" if number != 1 else "")


def clip(text: str) -> str:
    return text if len(text) <= 21 else text[:20] + "~"


def middle(screen, y, text, size=1):
    screen.text((screen.WIDTH - screen.text_width(text, size)) // 2, y, text, size=size)


def heading(screen, text):
    screen.text(0, 0, text)
    screen.line(0, 11, screen.WIDTH - 1, 11)


@app.on_draw
def draw(screen):
    status = server.status()
    if status.active:
        heading(screen, f"Receiving {files(status.active)}")
        screen.text(0, 16, clip(status.name))
        part = status.received / status.total if status.total else 0
        screen.rect(0, 31, screen.WIDTH, 7)
        screen.rect(0, 31, screen.WIDTH * part, 7, fill=True)
        screen.text(0, 41, f"{int(part * 100)}%")
        if status.done:
            done = f"{status.done} done"
            screen.text(screen.WIDTH - screen.text_width(done), 41, done)
        middle(screen, 53, "hold: stop")
    elif status.locked:
        heading(screen, "Drop")
        screen.text(0, 17, "Wrong code too often")
        middle(screen, 53, "Click: new code")
    elif status.done or status.failed:
        heading(screen, f"Received {files(status.done)}")
        screen.text(0, 13, clip(status.last))
        if status.failed:
            screen.text(0, 24, f"{status.failed} failed")
            for i, line in enumerate(textwrap.wrap(status.problem, 21)[:2]):
                screen.text(0, 33 + i * 10, line)
        middle(screen, 53, "Click: address")
    elif not address:
        heading(screen, "Drop")
        middle(screen, 17, "No Wi-Fi")
        middle(screen, 33, "Join one in Settings")
        middle(screen, 53, "hold: back")
    else:
        screen.text(0, 0, "Open in a browser:")
        screen.text(0, 11, f"{address}:{server.port}")
        screen.line(0, 23, screen.WIDTH - 1, 23)
        middle(screen, 27, server.code, size=2)
        middle(screen, 53, "same Wi-Fi as shuffy")


app.run()
