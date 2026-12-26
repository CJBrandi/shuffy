"""Nearby: the Wi-Fi networks around you. It only looks; joining is done in Settings.

The knob: turn to pick a network, click to watch its signal while you walk around, hold to go back.
"""

import time

from radar import Radar

from shuffy import App

ROWS = 5            # networks on the screen at once
WORDS = {1: "weak", 2: "fair", 3: "good", 4: "very good"}

app = App()
radar = Radar()


# -- searching -----------------------------------------------------------------------------
@app.on_tick(fps=2)
def tick(dt):
    if radar.due(time.monotonic()):
        app.wifi.scan(found, failed)


def found(networks):
    radar.found(networks, time.monotonic())


def failed(error):
    radar.failed(error, time.monotonic())


# -- the knob ------------------------------------------------------------------------------
app.on_move(radar.move)
app.on_select(radar.select)
app.on_back(radar.back)     # False on the list, so the app ends there


# -- drawing -------------------------------------------------------------------------------
def name_of(network) -> str:
    return network["name"].strip() or "(no name)"


def middle(screen, y, text):
    screen.text((screen.WIDTH - screen.text_width(text)) // 2, y, text)


@app.on_draw
def draw(screen):
    if radar.error:
        lines = radar.error.split("\n")
        if radar.error == "Wi-Fi is off":
            lines += ["", "Turn it on in", "Settings"]
        for i, line in enumerate(lines):
            middle(screen, 10 + i * 11, line)
    elif radar.shown:
        draw_network(screen, radar.shown)
    elif radar.networks is None:
        middle(screen, 26, "Searching...")
    elif not radar.networks:
        middle(screen, 16, "No networks found")
        middle(screen, 38, "Looking again...")
    else:
        draw_list(screen)


def draw_list(screen):
    screen.text(0, 0, "Nearby")
    screen.line(0, 11, screen.WIDTH - 1, 11)
    first = max(0, min(radar.at - ROWS // 2, len(radar.networks) - ROWS))
    for row, network in enumerate(radar.networks[first:first + ROWS]):
        y, chosen = 13 + row * 10, first + row == radar.at
        if chosen:
            screen.rect(0, y, screen.WIDTH, 11, fill=True)
        mark = "*" if network["connected"] else " "
        screen.text(2, y, app.ui.row(mark + name_of(network), "|" * network["strength"]), invert=chosen)


def draw_network(screen, network):
    name = name_of(network)
    screen.text(0, 0, name[:21])
    screen.text(0, 11, name[21:42])
    if radar.in_range:
        screen.text(0, 24, f"Signal: {WORDS[network['strength']]}")
        if network["connected"]:
            kind = "Connected"
        elif not network["supported"]:
            kind = "shuffy cannot join it"
        else:
            kind = "Password" if network["secure"] else "Open"
        screen.text(0, 35, kind)
    else:
        screen.text(0, 24, "Out of range")
    # one column for each search, the newest at the right
    left = screen.WIDTH - 4 * len(radar.history)
    for i, strength in enumerate(radar.history):
        screen.rect(left + 4 * i, 63 - 4 * strength, 3, 4 * strength + 1, fill=True)


app.run()
