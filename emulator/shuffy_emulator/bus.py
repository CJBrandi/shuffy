"""The D-Bus system bus, as real clients speak it: login, names, match rules, objects, properties, signals.

Linux's services (radios.py) put their objects on it. Calls are checked as strictly as the
real services do it: a wrong type or a missing argument is an error here too.
"""

import asyncio
import itertools
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field

from jeepney import HeaderFields as H, Message, MessageFlag, MessageType, Parser
from jeepney.low_level import Endianness, Header

DBUS, PROPERTIES, MANAGER = "org.freedesktop.DBus", "org.freedesktop.DBus.Properties", "org.freedesktop.DBus.ObjectManager"
ERROR = "org.freedesktop.DBus.Error."


class Fault(Exception):
    """An error with its D-Bus name, sent to whoever called."""

    def __init__(self, name: str, text: str = ""):
        super().__init__(text)
        self.name = name


@dataclass
class Method:
    takes: str
    gives: str
    run: Callable           # run(sender, *args) -> tuple, None or a coroutine with one


@dataclass
class Property:
    type: str
    value: object
    write: Callable | None = None       # write(value), may raise Fault


@dataclass
class Interface:
    methods: dict[str, Method] = field(default_factory=dict)
    properties: dict[str, Property] = field(default_factory=dict)

    def all(self) -> dict[str, tuple]:
        return {name: (p.type, p.value) for name, p in self.properties.items()}


class Service:
    """One program on the bus, with its objects. It can go away and come back."""

    def __init__(self, bus: "Bus", name: str, manager: str | None = None):
        self.bus, self.name, self.manager = bus, name, manager
        self.owner = ""
        self.objects: dict[str, dict[str, Interface]] = {}
        bus.services[name] = self

    def start(self):
        if not self.owner:
            self.owner = self.bus.new_name()
            self.bus.owner_changed(self.name, "", self.owner)

    def stop(self):
        if self.owner:
            old, self.owner = self.owner, ""
            self.objects.clear()
            self.bus.owner_changed(self.name, old, "")

    def add(self, path: str, interfaces: dict[str, Interface]):
        self.objects[path] = interfaces
        if self.manager:
            self.signal(self.manager, MANAGER, "InterfacesAdded", "oa{sa{sv}}", path, {i: x.all() for i, x in interfaces.items()})

    def remove(self, path: str):
        gone = self.objects.pop(path, None)
        if gone is not None and self.manager:
            self.signal(self.manager, MANAGER, "InterfacesRemoved", "oas", path, list(gone))

    def get(self, path: str, interface: str, name: str):
        return self.objects[path][interface].properties[name].value

    def set(self, path: str, interface: str, **values):
        """Change properties. Listeners hear about those that really changed."""
        properties, changed = self.objects[path][interface].properties, {}
        for name, value in values.items():
            if properties[name].value != value:
                properties[name].value = value
                changed[name] = (properties[name].type, value)
        if changed:
            self.signal(path, PROPERTIES, "PropertiesChanged", "sa{sv}as", interface, changed, [])

    def signal(self, path: str, interface: str, member: str, types: str = "", *args):
        if self.owner:
            self.bus.signal(self.owner, path, interface, member, types, args)

    async def ask(self, client: str, path: str, interface: str, member: str, types: str, *args, timeout: float = 25.0) -> tuple:
        """Call an object of a client, such as its Bluetooth agent."""
        return await self.bus.ask(self.owner, client, path, interface, member, types, args, timeout)


class _Client:
    def __init__(self, writer):
        self.writer, self.name, self.greeted = writer, "", False
        self.rules: list[dict[str, str]] = []


class Bus:
    def __init__(self, say: Callable[[str], None] = print):
        self.say = say
        self.services: dict[str, Service] = {}
        self.clients: dict[str, _Client] = {}
        self.on_left: list[Callable[[str], None]] = []      # fn(client), when a client has gone
        self._numbers, self._serial = itertools.count(1), itertools.count(1)
        self._waiting: dict[tuple[str, int], asyncio.Future] = {}
        self._guid = secrets.token_hex(16)
        self._tasks: set[asyncio.Task] = set()

    def new_name(self) -> str:
        return f":1.{next(self._numbers)}"

    # -- sending ----------------------------------------------------------------------
    def _send(self, client: _Client, kind: MessageType, sender: str, fields: dict, types: str, body: tuple, flags=0) -> int:
        fields = {**fields, H.sender: sender}
        if types:
            fields[H.signature] = types
        serial = next(self._serial)
        message = Message(Header(Endianness.little, kind, flags, 1, -1, -1, fields), body)
        if not client.writer.is_closing():
            client.writer.write(message.serialise(serial=serial))
        return serial

    def signal(self, sender: str, path: str, interface: str, member: str, types: str, args: tuple):
        fields = {H.path: path, H.interface: interface, H.member: member}
        for client in list(self.clients.values()):
            if any(self._matches(rule, sender, path, interface, member, args) for rule in client.rules):
                self._send(client, MessageType.signal, sender, fields, types, args, MessageFlag.no_reply_expected)

    def _matches(self, rule: dict, sender: str, path: str, interface: str, member: str, args: tuple) -> bool:
        for key, wanted in rule.items():
            if key == "type":
                ok = wanted == "signal"
            elif key == "sender":
                ok = wanted == sender or (wanted in self.services and self.services[wanted].owner == sender)
            elif key == "path":
                ok = wanted == path
            elif key == "path_namespace":
                ok = wanted == "/" or path == wanted or path.startswith(wanted + "/")
            elif key == "interface":
                ok = wanted == interface
            elif key == "member":
                ok = wanted == member
            elif key.startswith("arg") and key[3:].isdigit():
                ok = int(key[3:]) < len(args) and args[int(key[3:])] == wanted
            else:
                ok = key in ("eavesdrop", "destination")
            if not ok:
                return False
        return True

    def owner_changed(self, name: str, old: str, new: str):
        self.signal(DBUS, "/org/freedesktop/DBus", DBUS, "NameOwnerChanged", "sss", (name, old, new))

    async def ask(self, sender, client_name, path, interface, member, types, args, timeout) -> tuple:
        client = self.clients.get(client_name)
        if client is None:
            raise Fault(ERROR + "ServiceUnknown", "the client has gone")
        serial = self._send(client, MessageType.method_call, sender, {
            H.path: path, H.interface: interface, H.member: member, H.destination: client_name}, types, args)
        future = self._waiting[client_name, serial] = asyncio.get_running_loop().create_future()
        try:
            return await asyncio.wait_for(future, timeout)
        except TimeoutError:
            raise Fault(ERROR + "NoReply", "no answer") from None
        finally:
            self._waiting.pop((client_name, serial), None)

    # -- one client ----------------------------------------------------------------------
    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        client = _Client(writer)
        try:
            if await reader.readexactly(1) != b"\0":
                return
            while (line := (await reader.readuntil(b"\r\n")).strip()) != b"BEGIN":
                if line.startswith(b"AUTH EXTERNAL"):
                    writer.write(f"OK {self._guid}\r\n".encode())
                elif line.startswith(b"AUTH"):
                    writer.write(b"REJECTED EXTERNAL\r\n")
                else:                   # also NEGOTIATE_UNIX_FD: none of these services passes files
                    writer.write(b"ERROR\r\n")
            parser = Parser()
            while data := await reader.read(65536):
                parser.add_data(data)
                while (message := parser.get_next_message()) is not None:
                    if not self._take(client, message):
                        return
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError) as exc:
            if isinstance(exc, ValueError):
                self.say(f"D-Bus: a client sent something wrong: {exc}")
        finally:
            writer.close()
            if client.name:
                del self.clients[client.name]
                self.owner_changed(client.name, client.name, "")
                for (name, _), future in list(self._waiting.items()):
                    if name == client.name and not future.done():
                        future.set_exception(Fault(ERROR + "NoReply", "the client has gone"))
                for left in list(self.on_left):
                    left(client.name)

    def _take(self, client: _Client, message: Message) -> bool:
        kind, fields = message.header.message_type, message.header.fields
        if kind in (MessageType.method_return, MessageType.error):
            future = self._waiting.get((client.name, fields.get(H.reply_serial)))
            if future and not future.done():
                if kind is MessageType.error:
                    future.set_exception(Fault(fields.get(H.error_name, ""), str(message.body[0]) if message.body else ""))
                else:
                    future.set_result(message.body)
            return True
        if kind is not MessageType.method_call:
            return True
        if not client.name:
            if fields.get(H.member) != "Hello":
                return False            # the real bus hangs up, too
            client.name = self.new_name()
            self.clients[client.name] = client
        task = asyncio.get_running_loop().create_task(self._answer(client, message))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return True

    async def _answer(self, client: _Client, message: Message):
        fields = message.header.fields
        serial, silent = message.header.serial, message.header.flags & MessageFlag.no_reply_expected
        sender = fields.get(H.destination, DBUS)
        back = {H.reply_serial: serial}
        try:
            if fields.get(H.destination) in (DBUS, None):
                types, out = self._bus_call(client, fields, message.body)
            else:
                service = next((s for s in self.services.values() if s.owner and fields[H.destination] in (s.name, s.owner)), None)
                if service is None:
                    raise Fault(ERROR + "ServiceUnknown", f"The name {fields[H.destination]} was not provided by any .service files")
                sender = service.owner
                types, out = await self._call(service, client.name, fields, message.body)
        except Fault as exc:
            if not silent and client.name:
                self._send(client, MessageType.error, sender, {**back, H.error_name: exc.name, H.destination: client.name}, "s", (str(exc),))
            return
        except Exception as exc:        # a mistake in the emulator, not in the firmware
            self.say(f"emulator: D-Bus {fields.get(H.member)}: {type(exc).__name__}: {exc}")
            if not silent and client.name:
                self._send(client, MessageType.error, sender, {**back, H.error_name: ERROR + "Failed", H.destination: client.name}, "s", (str(exc),))
            return
        if not silent:
            self._send(client, MessageType.method_return, sender, {**back, H.destination: client.name}, types, out)

    # -- the bus itself --------------------------------------------------------------------
    def _bus_call(self, client: _Client, fields: dict, body: tuple) -> tuple[str, tuple]:
        member = fields.get(H.member)
        names = {s.name: s.owner for s in self.services.values() if s.owner}
        if member == "Hello":
            if client.greeted:
                raise Fault(ERROR + "Failed", "Already handled an Hello message")
            client.greeted = True
            self.owner_changed(client.name, "", client.name)
            return "s", (client.name,)
        if member == "AddMatch":
            client.rules.append(self._rule(body[0]))
            return "", ()
        if member == "RemoveMatch":
            try:
                client.rules.remove(self._rule(body[0]))
            except ValueError:
                raise Fault(ERROR + "MatchRuleNotFound", "The given match rule wasn't found and can't be removed") from None
            return "", ()
        if member == "GetNameOwner":
            owner = body[0] if body[0] in self.clients or body[0] == DBUS else names.get(body[0])
            if not owner:
                raise Fault(ERROR + "NameHasNoOwner", f"Could not get owner of name '{body[0]}': no such name")
            return "s", (owner,)
        if member == "NameHasOwner":
            return "b", (body[0] in names or body[0] in self.clients or body[0] == DBUS,)
        if member == "ListNames":
            return "as", ([DBUS, *names, *self.clients],)
        if member == "GetId":
            return "s", (self._guid,)
        if member in ("GetConnectionUnixUser",):
            return "u", (0,)
        if member == "Ping":
            return "", ()
        raise Fault(ERROR + "UnknownMethod", f"{fields.get(H.interface)}.{member} is not in the emulator's bus")

    def _rule(self, text: str) -> dict[str, str]:
        rule = {}
        for part in filter(None, text.split(",")):
            key, eq, value = part.strip().partition("=")
            if not eq or len(value) < 2 or value[0] != "'" or value[-1] != "'":
                raise Fault(ERROR + "MatchRuleInvalid", f"cannot read {part!r}")
            rule[key] = value[1:-1]
        return rule

    # -- objects ------------------------------------------------------------------------------
    async def _call(self, service: Service, sender: str, fields: dict, body: tuple) -> tuple[str, tuple]:
        path, name, member = fields[H.path], fields.get(H.interface), fields[H.member]
        types = fields.get(H.signature, "")
        if name == MANAGER and member == "GetManagedObjects" and path == service.manager:
            return "a{oa{sa{sv}}}", ({p: {i: x.all() for i, x in o.items()} for p, o in service.objects.items()},)
        if name == "org.freedesktop.DBus.Peer" and member == "Ping":
            return "", ()
        interfaces = service.objects.get(path)
        if interfaces is None:
            raise Fault(ERROR + "UnknownObject", f"Object does not exist at path “{path}”")
        if name == PROPERTIES:
            return await self._property_call(interfaces, member, types, body)
        found = [i for n, i in interfaces.items() if name in (None, n) and member in i.methods]
        if not found:
            raise Fault(ERROR + "UnknownMethod", f"No such method “{name}.{member}” at {path}")
        method = found[0].methods[member]
        if types != method.takes:
            raise Fault(ERROR + "InvalidArgs", f"Type of message, “({types})”, does not match expected type “({method.takes})”")
        out = method.run(sender, *body)
        if asyncio.iscoroutine(out):
            out = await out
        return method.gives, out or ()

    async def _property_call(self, interfaces: dict[str, Interface], member: str, types: str, body: tuple) -> tuple[str, tuple]:
        wanted = {"Get": "ss", "GetAll": "s", "Set": "ssv"}.get(member)
        if types != wanted:
            raise Fault(ERROR + ("InvalidArgs" if wanted else "UnknownMethod"), f"Properties.{member}({types})")
        interface = interfaces.get(body[0])
        if interface is None:
            raise Fault(ERROR + "InvalidArgs", f"No such interface “{body[0]}”")
        if member == "GetAll":
            return "a{sv}", (interface.all(),)
        prop = interface.properties.get(body[1])
        if prop is None:
            raise Fault(ERROR + "InvalidArgs", f"No such property “{body[1]}”")
        if member == "Get":
            return "v", ((prop.type, prop.value),)
        if prop.write is None:
            raise Fault(ERROR + "PropertyReadOnly", f"Property “{body[1]}” is not writable")
        given, value = body[2]
        if given != prop.type:
            raise Fault(ERROR + "InvalidArgs", f"Property “{body[1]}” is of type “{prop.type}”, not “{given}”")
        out = prop.write(value)
        if asyncio.iscoroutine(out):
            await out
        return "", ()
