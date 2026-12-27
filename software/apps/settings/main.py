from device import DevicePages, VolumePage, value_row
from radios import BluetoothPage, WifiPage

from shuffy import App

app = App()
ROWS = ("Bluetooth", "Wi-Fi", "Volume", "Start app", "Device name", "About")
menu = None         # the main list, once everything is known
page = None         # the row whose page is open
SERVICES = ("bluetooth", "wifi", "volume", "system", "system", "system")      # what each row needs
missing = set(SERVICES)     # no answer yet
broken: dict[str, str] = {}     # service -> why it does not work. The rest stays usable


def back_to(row):
    return lambda: main_list(ROWS.index(row))


bluetooth = BluetoothPage(app, back_to("Bluetooth"))
wifi = WifiPage(app, back_to("Wi-Fi"))
volume = VolumePage(app, back_to("Volume"))
device = DevicePages(app, back_to("Start app"), back_to("Device name"), back_to("About"), lambda: "unavailable" if "wifi" in broken else wifi.state["address"])
OPEN = (bluetooth.open, wifi.open, volume.open, device.start_app, device.name, device.about)


def rows():
    values = (bluetooth.state["name"] or "none",
              wifi.state["name"] or ("not connected" if wifi.state["on"] else "off"),
              f"{volume.state['percent']}%", device.state.get("start_name", ""), device.state.get("name", ""), "")
    return [value_row(app, name, "unavailable" if service in broken else value) if value or service in broken else name
            for name, service, value in zip(ROWS, SERVICES, values)]


def chosen(n):
    global page
    if SERVICES[n] in broken:
        app.ui.message(broken[SERVICES[n]], back_to(ROWS[n]))
    else:
        page = n
        OPEN[n]()


def main_list(at=0):
    global menu, page
    page = None
    menu = app.ui.menu("Settings", rows(), chosen, at, app.quit)


def watch(service, keep):
    def show():
        missing.discard(service)
        if service == "wifi":
            device.refresh_address()
        if menu:
            menu.update(rows())
        elif not missing:
            main_list()

    def changed(state):
        broken.pop(service, None)
        keep(state)
        show()

    def failed(error):
        broken[service] = error
        show()
        if page is not None and SERVICES[page] == service:      # its page is of no use now
            volume.shown = False
            app.ui.clear()
            app.ui.message(error, back_to(ROWS[page]))
    app.watch(service, changed, failed)


watch("bluetooth", bluetooth.changed)
watch("wifi", wifi.changed)
watch("volume", volume.changed)
watch("system", lambda state: setattr(device, "state", state))


@app.on_move
def move(steps):
    if volume.shown:
        app.volume.change(steps, volume.failed)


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
        screen.text(0, 24, "One moment...")


app.run()
