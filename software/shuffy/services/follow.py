"""What the services on the system bus have in common: they keep in mind how things are."""

import logging
import threading

from ..bus import RESTARTED, Bus, BusError
from ..core.services import Service, ServiceError

log = logging.getLogger("shuffy")

FIRST_LOOK_S = 10.0
AGAIN_S = 10.0          # after a look that failed: the program may be fine again without telling


class Follower(Service):
    """A thread looks at everything once, and again when the programs in `follows` tell anything.
    So state() answers from memory. It begins with begin(), or at the first use."""
    follows: tuple[str, ...] = ()
    not_there = ""              # said while a program is missing

    def __init__(self, bus: Bus):
        super().__init__()
        self._bus = bus
        self._starting = threading.Lock()
        self._begun = False
        self._news, self._looked, self._closed = threading.Event(), threading.Event(), threading.Event()
        self._looking = threading.RLock()
        self._seen: dict | None = None

    def look(self) -> dict:
        """The state now. BusError or ServiceError if there is none."""
        raise NotImplementedError

    def heard(self, path: str, interface: str, member: str, args: tuple):
        """A signal has come. Must be quick."""

    def begin(self):
        with self._starting:
            if self._begun or self._closed.is_set():
                return
            self._begun = True
        for service in self.follows:
            self._bus.listen(service, self._listener())
        self._news.set()
        threading.Thread(target=self._follow, daemon=True).start()

    def _listener(self):
        begun = False

        def hear(path: str, interface: str, member: str, args: tuple):
            nonlocal begun
            if begun or member != RESTARTED:        # the bus sends one at the beginning, which says nothing new
                self.heard(path, interface, member, args)
            begun = True
            self._news.set()
        return hear

    def _follow(self):
        while True:
            self._news.wait(None if self._seen is not None or not self._looked.is_set() else AGAIN_S)
            if self._closed.is_set():
                return
            self._news.clear()
            self.look_again()

    def look_again(self):
        """Look now, and tell if something is different."""
        with self._looking:
            try:
                seen = self.look()
            except (BusError, ServiceError):
                seen = None
            except Exception as exc:        # an answer of a kind nobody expected
                log.warning("%s: %s", self.name, type(exc).__name__)
                seen = None
            new = seen != self._seen or not self._looked.is_set()
            self._seen = seen
            self._looked.set()
        if new:
            self.changed()

    def ready(self) -> dict:
        self.begin()
        if not self._looked.wait(FIRST_LOOK_S) or self._seen is None:
            self._news.set()        # look again, for the next time
            raise ServiceError(self.not_there)
        return self._seen

    def state(self) -> dict:
        return dict(self.ready())

    def close(self):
        self._closed.set()
        self._news.set()
