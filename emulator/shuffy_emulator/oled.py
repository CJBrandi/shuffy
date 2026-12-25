"""The display: an SH1106 chip, decoded from the raw bytes the firmware sends over SPI.

The glass is mounted upside down on board rev 0.6 (pins at the bottom), so firmware that
forgets to turn the picture shows it upside down here too.
"""

WIDTH, HEIGHT = 128, 64
RAM_WIDTH, FIRST_COLUMN = 132, 2        # the chip has 4 columns more than the glass
DARK = bytes(WIDTH * HEIGHT // 8)

# commands followed by one more byte
_TWO_BYTES = {0x81, 0x8D, 0xA8, 0xAD, 0xD3, 0xD5, 0xD9, 0xDA, 0xDB}
_REVERSED = bytes(int(f"{i:08b}"[::-1], 2) for i in range(256))


class SH1106:
    def __init__(self):
        self.reset()

    def reset(self):
        """RES pulled low, or no power. (On the real chip the memory is then random; dark is kinder.)"""
        self.ram = [bytearray(RAM_WIDTH) for _ in range(8)]
        self.on = self.inverted = self.all_on = False
        self.flip_x = self.flip_y = False
        self.page = self.column = self.start_line = 0
        self._need = None       # a two-byte command waits for its second byte

    def write(self, data_pin: int, payload: bytes):
        if data_pin:
            row = self.ram[self.page]
            fits = payload[:RAM_WIDTH - self.column]        # the column does not wrap round
            row[self.column:self.column + len(fits)] = fits
            self.column = min(self.column + len(fits), RAM_WIDTH - 1)
        else:
            for byte in payload:
                self._command(byte)

    def _command(self, c: int):
        if self._need is not None:
            self._need = None       # contrast, timing and so on: nothing to see here
        elif c in _TWO_BYTES:
            self._need = c
        elif c <= 0x0F:
            self.column = min(self.column & 0xF0 | c, RAM_WIDTH - 1)
        elif c <= 0x1F:
            self.column = min(self.column & 0x0F | (c & 0x0F) << 4, RAM_WIDTH - 1)
        elif 0x40 <= c <= 0x7F:
            self.start_line = c & 0x3F
        elif c in (0xA0, 0xA1):
            self.flip_x = c == 0xA1
        elif c in (0xA4, 0xA5):
            self.all_on = c == 0xA5
        elif c in (0xA6, 0xA7):
            self.inverted = c == 0xA7
        elif c in (0xAE, 0xAF):
            self.on = c == 0xAF
        elif 0xB0 <= c <= 0xB7:
            self.page = c & 7
        elif 0xC0 <= c <= 0xCF:
            self.flip_y = bool(c & 8)

    def picture(self) -> bytes:
        """What a person holding shuffy sees: 1024 bytes, row by row, leftmost pixel in the highest bit."""
        if not self.on:
            return DARK
        if self.all_on:
            return b"\xff" * len(DARK)
        rows = []
        for y in range(HEIGHT):
            line = (y + self.start_line) % HEIGHT
            page, bit = self.ram[line >> 3], 1 << (line & 7)
            value = 0
            for b in page[FIRST_COLUMN:FIRST_COLUMN + WIDTH]:
                value = value << 1 | (b & bit != 0)
            rows.append(value.to_bytes(16, "big"))
        # A1 and C8 give an upright picture on glass with its pins at the top. Ours is turned half round.
        if self.flip_y:
            rows.reverse()
        if self.flip_x:
            rows = [r[::-1].translate(_REVERSED) for r in rows]
        # (without A1/C8 the picture is upright on our glass, with them it is upside down)
        out = b"".join(rows)
        return bytes(b ^ 0xFF for b in out) if self.inverted else out
