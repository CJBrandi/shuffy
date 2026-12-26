"""What Nearby remembers: the networks, the selected one, and when to search next.

Nothing here draws or talks to shuffy, so it is easy to test.
"""

# Seconds to wait after an answer. Searching uses the same radio as Bluetooth sound.
LIST_PAUSE_S = 10.0
DETAIL_PAUSE_S = 3.0
HISTORY = 32        # readings kept for the graph


class Radar:
    def __init__(self):
        self.networks = None        # None: no answer yet
        self.error = ""             # why the last search did not work
        self.at = 0                 # the selected row
        self.chosen = None          # and its network's id, which stays when rows move
        self.shown = None           # the network whose page is open
        self.history = []           # its strength after each search, 0 is out of range
        self._searching = False
        self._answered = float("-inf")

    # -- searching -------------------------------------------------------------------------
    def due(self, now: float) -> bool:
        """Time to search? After a yes it says no until the answer has come."""
        pause = DETAIL_PAUSE_S if self.shown else LIST_PAUSE_S
        if self._searching or now < self._answered + pause:
            return False
        self._searching = True
        return True

    def found(self, networks: list, now: float):
        self._searching, self._answered, self.error = False, now, ""
        self.networks = sorted(networks, key=lambda n: (-n["strength"], n["name"].lower()))
        ids = [n["id"] for n in self.networks]
        if self.chosen in ids:
            self.at = ids.index(self.chosen)
        elif not self.shown:
            self.move(0)
        if self.shown:
            here = self.networks[ids.index(self.shown["id"])] if self.shown["id"] in ids else None
            self.shown = here or self.shown
            self.history = (self.history + [here["strength"] if here else 0])[-HISTORY:]

    def failed(self, error: str, now: float):
        self._searching, self._answered, self.error = False, now, error

    @property
    def in_range(self) -> bool:
        return self.history[-1] > 0

    # -- the knob --------------------------------------------------------------------------
    def move(self, steps: int):
        if self.shown or not self.networks:
            return
        self.at = max(0, min(len(self.networks) - 1, self.at + steps))
        self.chosen = self.networks[self.at]["id"]

    def select(self):
        if self.networks and not self.error and not self.shown:
            self.shown = self.networks[self.at]
            self.history = [self.shown["strength"]]

    def back(self) -> bool:
        """False if there is nothing to go back to. An error covers the page, so then there is not."""
        if not self.shown or self.error:
            return False
        self.shown = None
        self.move(0)        # its row may be gone
        return True
