"""What shuffy can do for apps besides the screen: music, volume, radios, the device itself.

A service may be slow or hang, the core may not. So every service works in a thread of its
own, and the core only passes requests on and picks up the answers.
"""

import logging
import queue
import threading
import time
from collections.abc import Callable, Iterable
from typing import NamedTuple

log = logging.getLogger("shuffy")

WRONG = "Something went wrong"


class ServiceError(Exception):
    """It did not work. The text is for the person holding shuffy."""


class Call(NamedTuple):
    run: Callable[[dict], object]       # gets the arguments; the result must fit into JSON
    own: bool = False                   # only for shuffy's own apps
    quick: bool = False                 # answers from memory, so it need not wait behind a long search


class Handle(NamedTuple):
    """A result with an open file for the app: value goes into the reply, fd goes beside it and is then closed."""
    value: dict
    fd: int


class Service:
    name = ""
    permission: str | None = None       # what an app must have been given to use it

    def __init__(self):
        self.calls: dict[str, Call] = {}
        self.changed: Callable[[], None] = lambda: None     # call it, from any thread, when state() has changed

    def state(self) -> dict:
        """What is known now. Must not wait, except at the very first time, for something to start.
        ServiceError if there is nothing to know, because a part of Linux is missing. Call changed()
        when it dies and when it works again: apps that watch are told both."""
        return {}

    def app_gone(self):
        """The app has ended or was left. Called on the core's thread: must not wait."""

    def close(self):
        """shuffy goes off. There are 2 seconds."""


class Answer(NamedTuple):
    """`asked` is what was given to request(), or None for news nobody asked about: a new state, or that there is none."""
    asked: object
    service: str
    ok: bool
    value: object


class Services:
    def __init__(self, services: Iterable[Service], wake: Callable[[], None],
                 wanted: Callable[[object], bool] = lambda asked: True):
        """`wanted`: is anybody still waiting for this? Otherwise it is not even started."""
        self._services = {s.name: s for s in services}
        self._wake, self._wanted = wake, wanted
        self._answers: queue.SimpleQueue[Answer] = queue.SimpleQueue()
        self._work: dict[str, queue.SimpleQueue] = {}
        self._closed = False
        for name, service in self._services.items():
            self._work[name] = self._worker(name)
            self._work[f"{name}.state"] = self._worker(name)    # so that a long search does not hold up the news
            service.changed = lambda name=name: self._look(name, None)

    def _worker(self, name: str) -> queue.SimpleQueue:
        work: queue.SimpleQueue = queue.SimpleQueue()

        def run():
            while (job := work.get()) is not None:
                asked, do, call = job
                if asked is not None and not self._wanted(asked):
                    continue
                try:
                    ok, value = True, call()
                except ServiceError as exc:
                    ok, value = False, str(exc)
                except Exception as exc:        # its text may hold a password: only the kind is logged
                    log.warning("%s failed: %s", do, type(exc).__name__)
                    ok, value = False, WRONG
                self._answers.put(Answer(asked, name, ok, value))
                self._wake()

        threading.Thread(target=run, daemon=True).start()
        return work

    def _look(self, name: str, asked: object):
        if not self._closed:
            self._work[f"{name}.state"].put((asked, f"{name}.watch", self._services[name].state))

    def request(self, asked: object, do: str, args: dict, permissions: Iterable[str], own: bool):
        """Start it; the answer comes from answers(). Raises ServiceError if it is not allowed."""
        name, _, what = do.partition(".")
        service = self._services.get(name)
        if service is None or (what != "watch" and what not in service.calls):
            raise ServiceError("shuffy cannot do that")
        if service.permission is not None and service.permission not in permissions and not own:
            raise ServiceError(f"This app needs the permission {service.permission}")
        if what == "watch":
            if not own and service.calls and all(c.own for c in service.calls.values()):
                raise ServiceError("Only shuffy's own apps can do that")
            self._look(name, asked)
            return
        call = service.calls[what]
        if call.own and not own:
            raise ServiceError("Only shuffy's own apps can do that")
        if not self._closed:
            self._work[f"{name}.state" if call.quick else name].put((asked, do, lambda: call.run(args)))

    def answers(self) -> list[Answer]:
        out = []
        while True:
            try:
                out.append(self._answers.get_nowait())
            except queue.Empty:
                return out

    def app_gone(self):
        for service in self._services.values():
            try:
                service.app_gone()
            except Exception as exc:
                log.warning("%s: %s", service.name, type(exc).__name__)

    def close(self, seconds: float):
        """Tell every service, and wait at most this long. A service that hangs is left behind."""
        if self._closed:
            return
        self._closed = True
        for work in self._work.values():
            work.put(None)

        def end(service: Service):
            try:
                service.close()
            except Exception as exc:
                log.warning("%s did not close: %s", service.name, type(exc).__name__)

        threads = [threading.Thread(target=end, args=(s,), daemon=True) for s in self._services.values()]
        for t in threads:
            t.start()
        until = time.monotonic() + seconds
        for t in threads:
            t.join(max(0.0, until - time.monotonic()))


def arg(args: dict, name: str, kind: type, default=...):
    """One argument of a request, checked: an app may send anything."""
    value = args.get(name, default)
    if value is default and default is not ...:
        return value
    if type(value) is not kind:
        raise ServiceError("shuffy cannot do that")
    return value
