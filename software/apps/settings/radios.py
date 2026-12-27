"""Wi-Fi and Bluetooth. Each page keeps its open list up to date when the radio changes."""

import unicodedata

WAIT = "One moment..."
PASSWORD_MIN, PASSWORD_MAX, NAME_MAX = 8, 63, 32
ENDS = "Connections to shuffy end, SSH too."


class WifiPage:
    def __init__(self, app, left):
        """left() leads back to the main list."""
        self.app, self.left = app, left
        self.state: dict = {"on": True, "name": None, "address": None, "country": ""}
        self.networks: list[dict] = []
        self._hidden: dict = {}
        self._menu = None

    def changed(self, state: dict):
        self.state = state
        for n in self.networks:         # also one the user did not wait for
            n["known"] = n["known"] or self._connected(n)
        if self._hidden and self._connected(self._hidden) and not any(self._connected(n) for n in self.networks):
            self._hidden["known"] = True
            self.networks.append(self._hidden)
        if self._menu:
            self._menu.update(self._rows())

    def _connected(self, network: dict) -> bool:
        return network["name"] == self.state["name"]

    def _rows(self) -> list[str]:
        rows = []
        for n in self.networks:
            name = ("*" if self._connected(n) else " ") + n["name"]
            rows.append(self.app.ui.row(name + ("" if n["secure"] else " (open)"), "|" * n["strength"]))
        return rows + ["Other network", "Search again", "Turn Wi-Fi off"]

    # -- the list ----------------------------------------------------------------------------
    def open(self):
        if self.state["country"] is None:
            self.app.ask(WAIT, "wifi.countries", {}, self._letters, self.left)
        elif self.state["on"]:
            self._search()
        else:
            self._off()

    # -- the country, once: Wi-Fi stays off without it ---------------------------------------------
    def _letters(self, countries: list[dict], at: int = 0):
        by_letter: dict[str, list[dict]] = {}
        for c in countries:
            by_letter.setdefault(unicodedata.normalize("NFD", c["name"])[0].upper(), []).append(c)
        letters = sorted(by_letter)

        def chosen(n):
            some = by_letter[letters[n]]
            self.app.ui.menu("Your country", [self.app.ui.row(c["name"]) for c in some],
                             lambda k: self.app.ask(WAIT, "wifi.set_country", {"id": some[k]["id"]}, lambda _: self._search(), self.left),
                             left=lambda: self._letters(countries, n))
        self.app.ui.menu("Your country", letters, chosen, at, self.left)

    def _off(self):
        on = lambda _: self.app.ask(WAIT, "wifi.power", {"on": True}, lambda _: self._search(), self.left)
        self.app.ui.menu("Wi-Fi", ["Turn Wi-Fi on"], on, left=self.left)

    def _search(self):
        def found(networks):
            self.networks = networks
            if networks:
                self._list()
            else:
                self.app.ui.message("No networks found.", lambda: self._list(1))      # on Search again
        self.app.ask("Searching...", "wifi.scan", {}, found, self.left)

    def _list(self, at: int = 0):
        self._menu = self.app.ui.menu("Wi-Fi", self._rows(), self._chosen, at, self.left)

    def _chosen(self, n: int):
        if n == len(self.networks):
            self._other()
        elif n == len(self.networks) + 1:
            self._search()
        elif n > len(self.networks):
            off = lambda: self.app.ask(WAIT, "wifi.power", {"on": False}, lambda _: self._off(), self.left)
            self._sure(f"Turn Wi-Fi off?\n{ENDS}", off, n)
        else:
            self._network(n)

    def _sure(self, question: str, yes, n: int):
        self.app.ui.confirm(question, lambda sure: yes() if sure else self._list(n))

    def _other(self, start: str = "", password: str = ""):
        """A hidden network: it is in no list, so its name is typed. Spaces in it count."""
        def entered(name):
            names = [n["name"] for n in self.networks]
            if not name:
                self._list(len(names))
            elif name in names:
                self._network(names.index(name))
            else:
                self._hidden = {"id": name, "name": name, "strength": 0, "secure": True, "known": False, "supported": True, "hidden": True, "typed": password}
                self._connect(len(names))
        self.app.ui.ask_text("Network name", entered, start, NAME_MAX)

    def _at(self, n: int) -> dict:
        """The network of this row. The one after the last is the hidden one that was typed."""
        return self.networks[n] if n < len(self.networks) else self._hidden

    # -- one network ---------------------------------------------------------------------------
    def _network(self, n: int):
        network = self.networks[n]
        back = lambda: self._list(n)
        if not network["supported"]:
            self.app.ui.message("shuffy cannot join this kind of network.", back)
        elif self._connected(network):
            self.app.ui.menu(network["name"], ["Forget"], lambda _: self._forget(n), left=back)
        elif network["known"]:
            self.app.ui.menu(network["name"], ["Connect", "Forget"], lambda k: (self._connect, self._forget)[k](n), left=back)
        else:
            self._connect(n)

    def _connect(self, n: int):
        network = self._at(n)
        needs_password = network["secure"] and not network["known"]
        go = (lambda: self._password(n, network.pop("typed", ""))) if needs_password else (lambda: self._join(n, None))
        if self.state["name"]:
            self._sure(f"Leave {self.state['name']}?\n{ENDS}", go, n)
        else:
            go()

    def _password(self, n: int, start: str = ""):
        def entered(text):
            if text is None:
                self._list(n)
            elif not text and self._at(n).get("hidden"):
                self._join(n, None)         # an open one
            elif len(text) < PASSWORD_MIN:
                self.app.ui.message(f"A Wi-Fi password has {PASSWORD_MIN} to {PASSWORD_MAX} characters.",
                                    lambda: self._password(n, text))
            else:
                self._join(n, text)
        self.app.ui.ask_text(f"Password for {self._at(n)['name']}", entered, start, PASSWORD_MAX)

    def _join(self, n: int, password: str | None):
        network = self._at(n)
        back = lambda: self._list(n)

        def joined(_):
            network["known"] = True
            if network not in self.networks:
                self.networks.append(network)       # as the last row, so it is still row n
            self.app.ui.message(f"Connected to {network['name']}.", back)

        def failed(error):
            if network is self._hidden and not network["known"] and error == "No answer":
                self.app.ui.message(f"{error}.\nCheck the name.", lambda: self._other(network["name"], password or ""))
                return
            again = error == "Wrong password"       # also of a known network: it was changed at the router
            self.app.ui.message(error, (lambda: self._password(n, password or "")) if again else back)
        self.app.ask(f"Connecting to {network['name']}...", "wifi.join", {"id": network["id"], "password": password, "hidden": network.get("hidden", False)},
                     joined, back, failed)

    def _forget(self, n: int):
        network = self.networks[n]

        def forgotten(*_):      # also if the user does not wait for it
            network["known"] = False
            self._list(n)
        ends = f"\n{ENDS}" if self._connected(network) else ""
        self._sure(f"Forget {network['name']}?{ends}",
                   lambda: self.app.ask(WAIT, "wifi.forget", {"id": network["id"]}, forgotten, forgotten), n)


class BluetoothPage:
    def __init__(self, app, left):
        self.app, self.left = app, left
        self.state: dict = {"name": None}
        self.known: list[dict] = []
        self._details = None
        self._menu = None

    def changed(self, state: dict):
        self.state = state
        if self._menu:
            self.app.request("bluetooth.known", done=self._update)      # there may be a new one

    def _update(self, known):
        self.known = known
        self._menu.update(self._rows())
        if self._details and self.app.ui.is_current(self._details):
            device = next((d for d in known if d["id"] == self._device["id"]), None)
            if device is None:
                self.app.ui.clear()
                self._list()
            else:
                self._device = device
                self._details.update(self._actions(device))

    def _rows(self) -> list[str]:
        return [self.app.ui.row(("*" if d["connected"] else " ") + d["name"]) for d in self.known] + ["Find headphones"]

    def open(self, name: str = ""):
        """`name`: the headphones to start on."""
        def here(known):
            self.known = known
            self._list(name)
        self.app.ask(WAIT, "bluetooth.known", {}, here, self.left)

    def _list(self, name: str = ""):
        names = [d["name"] for d in self.known]
        at = names.index(name) if name in names else len(names) if name else 0
        self._menu = self.app.ui.menu("Bluetooth", self._rows(), self._chosen, at, self.left)

    @staticmethod
    def _actions(device):
        return ["Disconnect" if device["connected"] else "Connect", "Forget"]

    def _chosen(self, n: int):
        if n >= len(self.known):
            self._search()
            return
        self._device = self.known[n]
        back = lambda: self._list(self._device["name"])

        def do(k):
            device = self._device
            if k == 1:
                self.app.ui.confirm(f"Forget {device['name']}?", lambda sure: change("bluetooth.forget") if sure else back())
            elif device["connected"]:
                change("bluetooth.disconnect")
            else:
                self._connect(device, back)

        def change(what):
            device = self._device
            self.app.ask(WAIT, what, {"id": device["id"]}, lambda _: self.open(device["name"]), back)
        self._details = self.app.ui.menu(self._device["name"], self._actions(self._device), do, left=back)

    def _search(self):
        def back():
            self._list("Find headphones")

        def found(devices):
            if not devices:
                self.app.ui.message("Nothing found.\nPut the headphones in pairing mode.", back)
                return

            def show(at=0):
                names = [self.app.ui.row(d["name"]) for d in devices]
                self.app.ui.menu("Found", names, lambda n: self._connect(devices[n], back, lambda: show(n)), at, back)
            show()
        self.app.ask("Searching...", "bluetooth.search", {}, found, back)

    def _connect(self, device: dict, left, after_error=None):
        """after_error() follows the message that it did not work."""
        def failed(error):
            hint = "Are they switched on?" if device["known"] else "Put the headphones in pairing mode."
            self.app.ui.message(f"{error}\n{hint}" if error == "No answer" else error, after_error or left)
        self.app.ask(f"Connecting to {device['name']}...", "bluetooth.connect", {"id": device["id"]},
                     lambda _: self.app.ui.message(f"Sound now comes from {device['name']}.", lambda: self.open(device["name"])),
                     left, failed)
