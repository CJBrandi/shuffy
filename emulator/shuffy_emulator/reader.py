"""The screen as text: finds the letters of shuffy's font in the pixels. Also pictures as PNG and as blocks."""

import struct
import zlib

from .font import GLYPHS

W, H, CW, CH = 128, 64, 6, 11
FULL = (1 << W) - 1


def _rows(picture: bytes) -> list[int]:
    return [int.from_bytes(picture[y * 16:y * 16 + 16], "big") for y in range(H)]


def _middles() -> dict[bytes, list[tuple[bytes, str]]]:
    found: dict[bytes, list[tuple[bytes, str]]] = {}
    for cell, letter in GLYPHS.items():
        if any(cell[1:-1]):
            found.setdefault(cell[1:-1], []).append((cell, letter))
    return found


MIDDLES = _middles()


def _letter(cell: bytes) -> tuple[str | None, bool]:
    """The letter in a cell, and whether it is there exactly. Rows of a menu overlap by one line of pixels,
    so the first and the last line of a cell may belong to the text above or below, or to the light bar."""
    if not any(cell):
        return " ", True
    if cell in GLYPHS:
        return GLYPHS[cell], True
    middle = cell[1:-1]
    if not any(middle):
        return " ", False
    fits = MIDDLES.get(middle)
    if not fits:
        return None, False
    # g and q differ only in the last line. Where that is gone, nobody can tell, and g is the likelier one
    return min(fits, key=lambda f: ((f[0][0] ^ cell[0]).bit_count() + ((f[0][-1] ^ cell[-1]).bit_count() if cell[-1] else 0), f[1] == "q"))[1], False


def _lines(rows: list[int], width: int, height: int) -> list[tuple[int, int, str]]:
    """(x, y, text) of every piece of text in a picture of this size."""
    possible = []       # (exact letters, letters, x, y, text)
    for y in range(-2, height - 8):
        strip = [rows[r] if 0 <= r < height else 0 for r in range(y, y + CH)]
        for edge in (0, -1):
            if strip[edge].bit_count() * 2 > width:         # the light bar of the row above or below, no letters
                strip[edge] = 0
        if not any(strip):
            continue
        x = 0
        while x <= width - CW:
            text, at, blanks, exact = "", x, 0, 0
            while at <= width - CW:
                shift = width - CW - at
                letter, sure = _letter(bytes(s >> shift + 1 & 31 for s in strip))     # the sixth column may belong to the next letter
                if letter is None or (letter == " " and (not text or blanks == 3)):
                    break
                blanks = blanks + 1 if letter == " " else 0
                exact += sure and letter.isalnum()
                text += letter
                at += CW
            words = text.rstrip()
            good = sum(c.isalnum() for c in words)
            alone = len(words) > 1 or _clear_around(rows, x, y, width, height)
            if (exact or good > 1) and good * 2 >= len(words.replace(" ", "")) and alone:
                possible.append((exact, good, x, y, words))
                x += len(words) * CW
            else:
                x += 1
    found = []
    taken: set[tuple[int, int]] = set()
    for _, _, x, y, words in sorted(possible, key=lambda p: (-p[0], -p[1], p[3], p[2])):       # the best reading of each place
        if not any((x + i, y + d) in taken for i in range(len(words) * CW) for d in range(-7, 8)):
            found.append((x, y, words))
            taken.update((x + i, y) for i in range(len(words) * CW))
    return found


def _clear_around(rows, x, y, width, height) -> bool:
    """A single letter only counts if nothing touches it: otherwise it is part of a drawing."""
    mask = 0
    for i in range(x - 2, x + CW + 2):
        if 0 <= i < width:
            mask |= 1 << (width - 1 - i)
    inside = sum(1 << (width - 1 - i) for i in range(x, x + CW))
    for r in range(max(0, y - 1), min(height, y + CH + 1)):
        if rows[r] & mask & ~(inside if y <= r < y + CH else 0):
            return False
    return True


def _halved(rows: list[int], dx: int, dy: int) -> list[int] | None:
    out = []
    for y in range(dy, H - 1, 2):
        value = 0
        for x in range(dx, W - 1, 2):
            shift = W - 2 - x
            value = value << 1 | ((rows[y] >> shift & 3) == 3 and (rows[y + 1] >> shift & 3) == 3)
        out.append(value << dx)     # keeps the width at 64 for both dx
    return out


def read(picture: bytes) -> list[str]:
    """The lines on the screen, from top to bottom. Light text on dark and dark on light, normal and double size.
    Dark on light is a choice, so it is put in [brackets]."""
    rows = _rows(picture)
    pieces = [(y, x, t) for x, y, t in _lines(rows, W, H)]
    # inverted: only where the light area is, so that the dark background is no text
    pieces += [(y, x, f"[{t}]") for x, y, t in _lines([r ^ FULL for r in rows], W, H)
               if t.strip() and _light_area(rows, x, y, len(t) * CW)]
    if not pieces or any(rows):
        for dx in (0, 1):
            for dy in (0, 1):
                big = _halved(rows, dx, dy)
                for x, y, t in _lines(big, 64, len(big)):
                    if len(t) > 1 and not any(abs(y * 2 + dy - p[0]) < 12 for p in pieces):
                        pieces.append((y * 2 + dy, x * 2 + dx, t))
    out: list[tuple[int, list[tuple[int, str]]]] = []
    for y, x, text in sorted(pieces):
        if out and y - out[-1][0] <= 3:
            out[-1][1].append((x, text))
        else:
            out.append((y, [(x, text)]))
    return ["  ".join(t for _, t in sorted(parts)) for _, parts in out]


def _light_area(rows, x, y, w) -> bool:
    lit = sum((rows[r] >> (W - x - w) & (1 << w) - 1).bit_count() for r in range(max(y, 0), min(y + CH, H)))
    return lit * 2 > w * CH


def blocks(picture: bytes) -> str:
    """For a person's terminal. Costs an agent far more than a PNG."""
    rows = _rows(picture)
    return "\n".join("".join(" ▀▄█"[(rows[y] >> 127 - x & 1) | (rows[y + 1] >> 127 - x & 1) << 1] for x in range(W)).rstrip()
                     for y in range(0, H, 2))


def png(picture: bytes, scale: int = 3) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    lines = []
    for row in _rows(picture):
        bits = "".join(c * scale for c in f"{row:0128b}")
        line = b"\0" + int(bits.ljust(-(-len(bits) // 8) * 8, "0"), 2).to_bytes(-(-len(bits) // 8), "big")
        lines.append(line * scale)
    head = struct.pack(">IIBBBBB", W * scale, H * scale, 1, 0, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(b"".join(lines), 9)) + chunk(b"IEND", b""))
