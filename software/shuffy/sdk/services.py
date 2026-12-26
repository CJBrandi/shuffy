"""app.music, app.volume and app.wifi: the core does the work, the answers come later.

done(result) gets the answer. failed(text) is called if it did not work; without it the
text is shown on the screen.
"""


class Music:
    def __init__(self, request):
        self._request = request

    def toggle(self):
        self._request("music.toggle")

    def next(self):
        self._request("music.next")

    def previous(self):
        self._request("music.previous")

    def list(self, what: str, id: str | None, first: int, done, failed=None):
        self._request("music.list", {"what": what, "id": id, "first": first}, done, failed)

    def letters(self, what: str, done, failed=None):
        self._request("music.letters", {"what": what}, done, failed)

    def play(self, what: str, id: str | None = None, at: int = 0, shuffle: bool = False, done=None, failed=None):
        self._request("music.play", {"what": what, "id": id, "at": at, "shuffle": shuffle}, done, failed)


class Volume:
    def __init__(self, request):
        self._request = request
        self._steps = 0         # not sent yet
        self._busy = False
        self._tell = None       # the last `failed`

    def change(self, steps: int, failed=None):
        """Louder or quieter. Quick turns are added up while the last one is on its way. If it does not
        work, failed(text) is called; without it nothing shows: a message at every turn would be too much."""
        self._steps, self._tell = self._steps + steps, failed
        self._send()

    def _send(self):
        if self._steps and not self._busy:
            steps, self._steps, self._busy = self._steps, 0, True
            self._request("volume.change", {"steps": steps}, self._done, self._failed)

    def _done(self, result):
        self._busy = False
        self._send()

    def _failed(self, error: str):
        self._busy, self._steps = False, 0
        print("volume:", error)
        if self._tell:
            self._tell(error)


class Wifi:
    def __init__(self, request):
        self._request = request

    def scan(self, done, failed=None):
        self._request("wifi.scan", {}, done, failed)

    def join(self, id: str, password: str | None = None, done=None, failed=None):
        self._request("wifi.join", {"id": id, "password": password}, done, failed)
