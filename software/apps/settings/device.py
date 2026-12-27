"""Volume, start app, device name and about."""

from shuffy.core.settings import NAME_LENGTH, host_name

WAIT = "One moment..."
OUTPUTS = {"wired": "Wired headphones", "bluetooth": "Bluetooth"}


class VolumePage:
    """Not a list, so it draws itself and gets the inputs from main.py while `shown`."""

    def __init__(self, app, left):
        self.app, self.left = app, left
        self.state = {"percent": 0, "output": "wired"}
        self.shown = False
        self.stuck = False      # turning did not change it

    def changed(self, state: dict):
        self.state, self.stuck = state, False

    def failed(self, error: str):
        self.stuck = True

    def open(self):
        self.shown, self.stuck = True, False

    def leave(self):
        self.shown = False
        self.left()

    def draw(self, screen):
        percent = f"{self.state['percent']}%"
        screen.text(0, 0, "Volume")
        screen.line(0, 11, screen.WIDTH - 1, 11)
        screen.text((screen.WIDTH - screen.text_width(percent, 2)) // 2, 14, percent, 2)
        screen.rect(4, 40, 120, 7)
        screen.rect(4, 40, 120 * self.state["percent"] / 100, 7, fill=True)
        output = "can't change" if self.stuck else OUTPUTS.get(self.state["output"], "")
        screen.text((screen.WIDTH - screen.text_width(output)) // 2, 52, output)


class DevicePages:
    def __init__(self, app, left_start, left_name, left_about, address):
        """The left_ functions lead back to the main list. address() is the address on the Wi-Fi, or None."""
        self.app, self.address = app, address
        self.left_start, self.left_name, self.left_about = left_start, left_name, left_about
        self.state: dict = {}
        self.refresh_address = lambda: None

    # -- start app -----------------------------------------------------------------------------
    def start_app(self):
        def here(apps):
            ids = [None] + [a["id"] for a in apps]
            now = self.state["start_app"]

            def chosen(n):
                self.app.ask(WAIT, "system.start_app", {"id": ids[n]}, lambda _: self.left_start(), self.left_start)
            self.app.ui.menu("Start app", ["Menu"] + [self.app.ui.row(a["name"]) for a in apps], chosen,
                             ids.index(now) if now in ids else 0, self.left_start)
        self.app.ask(WAIT, "system.apps", {}, here, self.left_start)

    # -- name ----------------------------------------------------------------------------------
    def name(self, start: str | None = None):
        def entered(text):
            if text is None:
                self.left_name()
            elif not text.strip():
                self.app.ui.message("A name needs at least one letter.", lambda: self.name(""))
            else:
                self.app.ui.confirm(f"New address:\n{host_name(text)}.local\nSave?", lambda sure: save(text) if sure else self.name(text))

        def save(text):
            self.app.ask(WAIT, "system.rename", {"name": text}, lambda _: self.left_name(), self.left_name)
        self.app.ui.ask_text("Device name", entered, self.state["name"] if start is None else start, NAME_LENGTH)

    # -- about ---------------------------------------------------------------------------------
    def about(self):
        self.app.ask(WAIT, "system.about", {}, self._about, self.left_about)

    def _about(self, known: dict, at: int = 0):
        facts = [("Name", self.state["name"]), ("Address", self.state["host"] + ".local"), ("IP", self.address() or "none"),
                 ("Version", known["version"]), ("System", known["system"]), ("Storage", known["storage"])]

        def chosen(n):
            nonlocal detail
            back = lambda: self._about(known, n)
            if n < len(facts):
                message = self.app.ui.message("{}:\n{}".format(*facts[n]), back)
                if facts[n][0] == "IP":
                    detail = message
            else:
                self.app.ask("Asking...", "system.check_update", {}, lambda text: self.app.ui.message(text, back), back)

        def rows():
            return [value_row(self.app, *f) for f in facts] + ["Check for updates"]

        def refresh():
            facts[2] = ("IP", self.address() or "none")
            if self.app.ui.is_current(menu):
                menu.update(rows())
            elif detail and self.app.ui.is_current(detail):
                self.app.ui.clear()
                chosen(2)

        detail = None
        menu = self.app.ui.menu("About", rows(), chosen, at, self.left_about)
        self.refresh_address = refresh


def value_row(app, name: str, value: str) -> str:
    """A row whose value is cut, not its name."""
    room = 20 - len(name)
    return app.ui.row(name, value if len(value) <= room else value[:room - 1] + "~")
