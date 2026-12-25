"""Pretend lgpio: the calls a program for shuffy needs, on the emulated board's pins."""

import threading
import time

import link as _link

SET_ACTIVE_LOW, SET_OPEN_DRAIN, SET_OPEN_SOURCE = 4, 8, 16
SET_PULL_UP, SET_PULL_DOWN, SET_PULL_NONE = 32, 64, 128
RISING_EDGE, FALLING_EDGE, BOTH_EDGES = 1, 2, 3
LOW, HIGH, TIMEOUT = 0, 1, 2


class error(Exception):
    pass


def _fail(text):
    raise error(text)


_open: set[int] = set()
_claimed: dict[int, str] = {}
_alerts: dict[int, int] = {}
_debounce: dict[int, float] = {}         # seconds a level must last before it is reported


def _check(handle, gpio, mode=None):
    if handle not in _open:
        _fail("'unknown handle'")
    if not 0 <= gpio <= 53:
        _fail("'bad GPIO number'")
    if mode and gpio in (17, 27) and _link.link.encoder:
        _fail("'GPIO busy'")            # the kernel's rotary-encoder driver has them
    if mode and gpio in (8, 9, 10, 11) and _link.link.spi:
        _fail("'GPIO busy'")            # the kernel's SPI driver has them


def gpiochip_open(chip):
    if chip != 0:
        _fail("'can not open gpiochip'")
    _open.add(chip)
    return chip


def gpiochip_close(handle):
    _open.discard(handle)               # the pins keep their levels (persist_gpio_outputs)
    return 0


def gpio_claim_input(handle, gpio, lFlags=0):
    _check(handle, gpio, "in")
    _claimed[gpio] = "in"
    _link.link.json(pin=[gpio, "in", 0])
    return 0


def gpio_claim_output(handle, gpio, level=0, lFlags=0):
    _check(handle, gpio, "out")
    _claimed[gpio] = "out"
    _link.link.levels[gpio] = int(bool(level))
    _link.link.json(pin=[gpio, "out", int(bool(level))])
    return 0


def gpio_claim_alert(handle, gpio, eFlags, lFlags=0, notify_handle=None):
    gpio_claim_input(handle, gpio, lFlags)
    _alerts[gpio] = eFlags
    return 0


def gpio_free(handle, gpio):
    _check(handle, gpio)
    _claimed.pop(gpio, None)
    _alerts.pop(gpio, None)
    return 0


def gpio_read(handle, gpio):
    _check(handle, gpio)
    if gpio not in _claimed:
        gpio_claim_input(handle, gpio)  # lgpio does this too
    return _link.link.levels.get(gpio, 0)


def gpio_write(handle, gpio, level):
    _check(handle, gpio)
    level = int(bool(level))
    if _claimed.get(gpio) != "out":
        return gpio_claim_output(handle, gpio, level)
    if _link.link.levels.get(gpio) != level:
        _link.link.levels[gpio] = level
        if gpio != 25:                  # that one changes with every display command, and travels with the bytes
            _link.link.json(pin=[gpio, "out", level])
    return 0


def gpio_set_debounce_micros(handle, gpio, debounce_micros):
    _check(handle, gpio)
    _debounce[gpio] = debounce_micros / 1e6
    return 0


class callback:
    def __init__(self, handle, gpio, edge=RISING_EDGE, func=None):
        self._gpio, self._edge, self._func, self._count = gpio, edge, func, 0
        self._level, self._timer = _link.link.levels.get(gpio, 0), None
        _link.link.on_level.append(self._changed)

    def _changed(self, gpio, level):
        if gpio != self._gpio:
            return
        if self._timer:
            self._timer.cancel()
        if _debounce.get(gpio):
            self._timer = threading.Timer(_debounce[gpio], self._report, (gpio, level))
            self._timer.daemon = True
            self._timer.start()
        else:
            self._report(gpio, level)

    def _report(self, gpio, level):
        if level == self._level:
            return
        self._level = level
        if gpio in _alerts and self._edge & _alerts[gpio] & (RISING_EDGE if level else FALLING_EDGE):
            self._count += 1
            if self._func:
                self._func(0, gpio, level, time.monotonic_ns())

    def tally(self):
        return self._count

    def reset_tally(self):
        self._count = 0

    def cancel(self):
        if self._changed in _link.link.on_level:
            _link.link.on_level.remove(self._changed)
