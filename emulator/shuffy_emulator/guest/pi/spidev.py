"""Pretend spidev: bus 0, device 0 is the display."""

import errno

import link as _link


class SpiDev:
    def __init__(self, bus=None, device=None):
        self.max_speed_hz, self.mode, self.bits_per_word, self.no_cs = 500000, 0, 8, False
        self._open = False
        if bus is not None:
            self.open(bus, device)

    def open(self, bus, device):
        if not _link.link.spi or (bus, device) not in ((0, 0), (0, 1)):
            raise FileNotFoundError(errno.ENOENT, "No such file or directory")
        self._open, self._display = True, device == 0

    def close(self):
        self._open = False

    def writebytes(self, data):
        if len(data) > 4096:
            raise OverflowError("Argument list size exceeds 4096 bytes.")
        self.writebytes2(data)

    def writebytes2(self, data):
        if not self._open:
            raise OSError(errno.EBADF, "Bad file descriptor")
        data = bytes(data)
        if self._display and data:
            _link.link.display(data)

    def xfer(self, data, *args):
        self.writebytes(data)
        return [0] * len(data)          # the display never answers

    xfer2 = xfer3 = xfer
