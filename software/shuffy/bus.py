"""D-Bus: how programs talk to NetworkManager, BlueZ and other parts of Linux.

The only file that knows jeepney. Values come out plain, without D-Bus' variants. Values going
in are as jeepney wants them: a variant is ("s", "text"). An error has a name and never its text,
because that may hold what was sent, for example a password.
"""

import logging
import queue
import threading
from collections.abc import Callable
from concurrent.futures import Future
from concurrent.futures import TimeoutError as Late

from jeepney import DBusAddress, HeaderFields, MessageType, new_error, new_method_call, new_method_return
from jeepney.io.threading import open_dbus_connection
from jeepney.low_level import Array, DictEntry, Struct, Variant, parse_signature

log = logging.getLogger("shuffy")

BUS = "org.freedesktop.DBus"
BUS_ITSELF = DBusAddress("/org/freedesktop/DBus", BUS, BUS)
PROPERTIES = "org.freedesktop.DBus.Properties"
OBJECTS = "org.freedesktop.DBus.ObjectManager"
RESTARTED = "restarted"         # what a listener hears when it should look at everything again

Listener = Callable[[str, str, str, tuple], None]


class BusError(Exception):
    """`name` is what D-Bus calls it, or ours: "gone" (nobody there) and "timeout"."""

    def __init__(self, name: str):
        super().__init__(name)
        self.name = name


def _plain(kind, value):
    if isinstance(kind, Variant):
        signature, value = value
        return _plain(parse_signature(list(signature)), value)
    if isinstance(kind, Array):
        if isinstance(kind.elt_type, DictEntry):
            key, item = kind.elt_type.fields
            return {_plain(key, k): _plain(item, v) for k, v in value.items()}
        return bytes(value) if isinstance(value, (bytes, bytearray)) else [_plain(kind.elt_type, v) for v in value]
    if isinstance(kind, Struct):
        return tuple(_plain(k, v) for k, v in zip(kind.fields, value))
    return value


def _body(message) -> tuple:
    signature = list(message.header.fields.get(HeaderFields.signature, ""))
    kinds = []
    while signature:
        kinds.append(parse_signature(signature))
    return tuple(_plain(k, v) for k, v in zip(kinds, message.body))


class Bus:
    """One connection, made at the first use, and made again if it breaks.

    One thread reads. A second one carries out listeners and handlers in order, so they may make
    calls themselves, but should not take long."""

    def __init__(self, address: str = "SYSTEM", again_s: float = 1.0):
        self._address, self._again_s = address, again_s
        self._lock = threading.Lock()
        self._begun = False
        self._tried = threading.Event()         # it is known whether there is a bus
        self._closed = threading.Event()
        self._connection = None
        self._waiting: dict[int, Future] = {}   # number of a call -> its answer
        self._listeners: list[tuple[str, Listener]] = []
        self._owners: dict[str, str] = {}       # service -> the name its messages come from
        self._handlers: dict[tuple[str, str], Callable[[str, tuple], None]] = {}
        self._work: queue.SimpleQueue = queue.SimpleQueue()

    # -- for the services ----------------------------------------------------------------------
    def call(self, service: str, path: str, interface: str, method: str, signature: str = "", args: tuple = (),
             timeout: float = 10.0) -> tuple:
        self._begin()
        self._tried.wait(3)
        number, answer = self._send(new_method_call(DBusAddress(path, service, interface), method, signature or None, tuple(args)))
        try:
            message = answer.result(timeout)
        except Late:
            raise BusError("timeout") from None
        finally:
            with self._lock:
                self._waiting.pop(number, None)
        if message.header.message_type is MessageType.error:
            raise BusError(message.header.fields.get(HeaderFields.error_name, ""))
        return _body(message)

    def get(self, service: str, path: str, interface: str, name: str):
        return self.call(service, path, PROPERTIES, "Get", "ss", (interface, name))[0]

    def get_all(self, service: str, path: str, interface: str) -> dict[str, object]:
        return self.call(service, path, PROPERTIES, "GetAll", "s", (interface,))[0]

    def set(self, service: str, path: str, interface: str, name: str, signature: str, value, timeout: float = 10.0):
        self.call(service, path, PROPERTIES, "Set", "ssv", (interface, name, (signature, value)), timeout)

    def objects(self, service: str) -> dict[str, dict[str, dict]]:
        """Path -> interface -> properties."""
        return self.call(service, "/org/bluealsa" if service == "org.bluealsa" else "/", OBJECTS, "GetManagedObjects")[0]

    def listen(self, service: str, callback: Listener):
        """callback(path, interface, member, args) for every signal of this service. Also with the
        member "restarted": once at the beginning, and when the service or the bus went away or came back."""
        with self._lock:
            self._listeners.append((service, callback))
            connected = self._connection is not None
        self._begin()
        if connected:
            self._subscribe(service)

    def provide(self, path: str, interface: str, handler: Callable[[str, tuple], None]):
        """handler(member, args) answers calls of others, by returning or with a BusError."""
        self._handlers[path, interface] = handler

    def close(self):
        self._closed.set()
        self._work.put(None)
        with self._lock:
            connection = self._connection
        if connection is not None:
            connection.interrupt()

    # -- the connection ------------------------------------------------------------------------
    def _begin(self):
        with self._lock:
            if self._begun or self._closed.is_set():
                return
            self._begun = True
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._carry_out, daemon=True).start()

    def _send(self, message) -> tuple[int, Future]:
        answer: Future = Future()
        with self._lock:
            connection = self._connection
            if connection is None or self._closed.is_set():
                raise BusError("gone")
            number = next(connection.outgoing_serial)
            self._waiting[number] = answer
        try:
            connection.send(message, serial=number)
        except (OSError, ValueError):
            with self._lock:
                self._waiting.pop(number, None)
            raise BusError("gone") from None
        return number, answer

    def _read(self):
        delay = self._again_s
        while not self._closed.is_set():
            try:
                connection = open_dbus_connection(self._address, auth_timeout=3.0)
            except Exception:       # no socket, no answer, not allowed: for us all the same
                self._tried.set()
                self._closed.wait(delay)
                delay = min(10.0, delay * 2)
                continue
            delay = self._again_s
            with self._lock:
                self._connection = connection
                services = {service for service, _ in self._listeners}
            for service in services:
                self._subscribe(service)
            self._tried.set()
            try:
                while not self._closed.is_set():
                    self._sort(connection.receive())
            except Exception as exc:
                if not self._closed.is_set():
                    log.warning("the system bus is gone: %s", type(exc).__name__)
            with self._lock:
                self._connection = None
                waiting, self._waiting = self._waiting, {}
            self._owners.clear()
            connection.close()
            for answer in waiting.values():
                answer.set_exception(BusError("gone"))
            for service in services:
                self._tell(service, "", "", RESTARTED, ())

    def _subscribe(self, service: str):
        """Without waiting: the thread that reads the answers may be the one that is here."""
        def ask(method, signature, args):
            return self._send(new_method_call(BUS_ITSELF, method, signature, args))

        def owned(answer: Future):
            message = None if answer.exception() else answer.result()
            if message is not None and message.header.message_type is MessageType.method_return:
                self._owners[service] = message.body[0]
            if message is not None:
                self._tell(service, "", "", RESTARTED, ())
        try:
            ask("AddMatch", "s", (f"type='signal',sender='{service}'",))
            ask("AddMatch", "s", (f"type='signal',sender='{BUS}',member='NameOwnerChanged',arg0='{service}'",))
            ask("GetNameOwner", "s", (service,))[1].add_done_callback(owned)
        except BusError:
            pass        # the reading thread notices, and does this again

    def _sort(self, message):
        fields, kind = message.header.fields, message.header.message_type
        if kind in (MessageType.method_return, MessageType.error):
            with self._lock:
                answer = self._waiting.pop(fields.get(HeaderFields.reply_serial), None)
            if answer is not None:
                answer.set_result(message)
        elif kind is MessageType.method_call:
            self._work.put(lambda: self._answer(message))
        elif kind is MessageType.signal:
            sender, member = fields.get(HeaderFields.sender), fields.get(HeaderFields.member, "")
            if sender == BUS:
                if member == "NameOwnerChanged":
                    service, _, owner = message.body
                    self._owners[service] = owner
                    self._tell(service, "", "", RESTARTED, ())
                return
            for service in [s for s, owner in self._owners.items() if owner and owner == sender]:
                self._tell(service, fields.get(HeaderFields.path, ""), fields.get(HeaderFields.interface, ""), member, _body(message))

    # -- the second thread -----------------------------------------------------------------------
    def _tell(self, service: str, *event):
        with self._lock:
            callbacks = [c for s, c in self._listeners if s == service]
        for callback in callbacks:
            self._work.put(lambda callback=callback: callback(*event))

    def _carry_out(self):
        while (work := self._work.get()) is not None:
            try:
                work()
            except Exception as exc:
                log.warning("news from the system bus: %s", type(exc).__name__)

    def _answer(self, message):
        fields = message.header.fields
        handler = self._handlers.get((fields.get(HeaderFields.path), fields.get(HeaderFields.interface)))
        try:
            if handler is None:
                raise BusError(BUS + ".Error.UnknownMethod")
            handler(fields[HeaderFields.member], _body(message))
            reply = new_method_return(message)
        except BusError as exc:
            reply = new_error(message, exc.name)
        with self._lock:
            connection = self._connection
        if connection is not None:
            connection.send(reply)
