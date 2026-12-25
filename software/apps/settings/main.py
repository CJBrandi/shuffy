from device import DevicePages, VolumePage, value_row
from radios import BluetoothPage, WifiPage

from shuffy import App

app = App()
ROWS = ("Bluetooth", "Wi-Fi", "Volume", "Start app", "Device name", "About")
menu = None         # the main list, once everything is known
missing = {"bluetooth", "wifi", "volume", "system"}


def back_to(row):
    return lambda: main_list(ROWS.index(row))


bluetooth = BluetoothPage(app, back_to("Bluetooth"))
wifi = WifiPage(app, back_to("Wi-Fi"))
volume = VolumePage(app, back_to("Volume"))
device = DevicePages(app, back_to("Start app"), back_to("Device name"), back_to("About"), lambda: wifi.state["address"])
OPEN = (bluetooth.open, wifi.open, volume.open, device.start_app, device.name, device.about)


def rows():
    values = (bluetooth.state["name"] or "none",
              wifi.state["name"] or ("not connected" if wifi.state["on"] else "off"),
              f"{volume.state['percent']}%", device.state["start_name"], device.state["name"])
    return [value_row(app, name, value) for name, value in zip(ROWS, values)] + [ROWS[-1]]


def main_list(at=0):
    global menu
    menu = app.ui.menu("Settings", rows(), lambda n: OPEN[n](), at, app.quit)


def watch(service, keep):
    def changed(state):
        keep(state)
        if menu:
            menu.update(rows())
        elif service in missing:
            missing.remove(service)
            if not missing:
                main_list()
    app.watch(service, changed)


watch("bluetooth", bluetooth.changed)
watch("wifi", wifi.changed)
watch("volume", lambda state: setattr(volume, "state", state))
watch("system", lambda state: setattr(device, "state", state))


@app.on_move
def move(steps):
    if volume.shown:
        app.volume.change(steps)


@app.on_select
def select():
    if volume.shown:
        volume.leave()


@app.on_back
def leave():
    if volume.shown:
        volume.leave()
        return True


@app.on_draw
def draw(screen):
    if volume.shown:
        volume.draw(screen)
    else:                   # only for a moment
        screen.text(0, 0, "Settings")
        screen.line(0, 11, screen.WIDTH - 1, 11)


app.run()
