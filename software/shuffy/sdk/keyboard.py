"""Typing with one knob: turn to a group of characters, click, turn to the character, click.

Groups instead of one long row, because that takes about a third of the turning.
"""

from .screen import CHAR_W, LINE_H, Screen

LETTERS = ("abc", "def", "ghi", "jkl", "mno", "pqrs", "tuv", "wxyz", "01234", "56789", "space", "ABC", "#+=", "Done")
SYMBOLS = (".,-_@", "!?:;", "'\"`", "()[]{}", "<>/\\|", "#$%&", "*+=~^", "abc", "Done")
_CAPITALS = ("", "Abc", "ABC")          # off, the next letter only, all
_TITLE_Y, _TEXT_Y, _ROW_Y, _BOTTOM_Y = 0, 13, 30, 47
_GAP = 8                                # pixels between groups


class Keyboard:
    def __init__(self, title: str, start: str = "", limit: int = 63):
        self.title = title
        self.limit = limit
        self.text = start[:limit]
        self.symbols = False
        self.at = 0                     # place in the row of groups
        self._inside: int | None = None     # place in the group, once it has been clicked
        self._capitals = 0

    @property
    def _row(self) -> tuple[str, ...]:
        return SYMBOLS if self.symbols else LETTERS

    def input(self, name: str, value: int = 1) -> str | None:
        """Returns "done" or "cancel" when typing has ended."""
        group = self._row[self.at]
        if name == "move":
            if self._inside is None:
                self.at = (self.at + value) % len(self._row)
            else:
                self._inside = (self._inside + value) % len(group)
        elif name == "select":
            if self._inside is not None:
                self._add(group[self._inside])
                self._inside = None
            else:
                return self._click(group)
        elif name == "back":
            if self._inside is not None:
                self._inside = None
            elif self.text:
                self.text = self.text[:-1]
            else:
                return "cancel"
        return None

    def _click(self, group: str) -> str | None:
        if group == "Done":
            return "done"
        if group == "space":
            self._add(" ")
        elif group == "ABC":
            self._capitals = (self._capitals + 1) % len(_CAPITALS)
        elif group == "#+=" or (self.symbols and group == "abc"):
            self.symbols, self.at = not self.symbols, 0
        else:
            self._inside = 0
        return None

    def _add(self, char: str):
        if len(self.text) >= self.limit:
            return
        self.text += self._cased(char)
        if char.isalpha() and self._capitals == 1:
            self._capitals = 0

    def _cased(self, char: str) -> str:
        return char.upper() if self._capitals else char

    # -- drawing -------------------------------------------------------------------------
    def draw(self, screen: Screen):
        capitals = _CAPITALS[self._capitals]
        screen.text(0, _TITLE_Y, self.title[:21 - len(capitals) - 1])
        screen.text(screen.WIDTH - screen.text_width(capitals), _TITLE_Y, capitals)

        end = self.text[-20:]           # the last column is for the cursor
        screen.text(0, _TEXT_Y, end)
        screen.rect(len(end) * CHAR_W, _TEXT_Y + LINE_H - 1, CHAR_W - 1, 2, fill=True)

        self._draw_row(screen)
        if self._inside is None:
            hint = "hold: delete" if self.text else "hold: leave"
            screen.text((screen.WIDTH - screen.text_width(hint)) // 2, _BOTTOM_Y + 3, hint)
        else:
            self._draw_group(screen)

    def _draw_row(self, screen: Screen):
        """The chosen group in the middle, the others beside it as far as they fit."""
        row = self._row
        width = screen.text_width(row[self.at])
        left = (screen.WIDTH - width) // 2
        screen.rect(left - 2, _ROW_Y - 1, width + 4, LINE_H + 2, fill=True)
        screen.text(left, _ROW_Y, row[self.at], invert=True)
        right, x, i = left + width + _GAP, left - _GAP, self.at
        while right < screen.WIDTH:
            i = (i + 1) % len(row)
            screen.text(right, _ROW_Y, row[i])
            right += screen.text_width(row[i]) + _GAP
        i = self.at
        while x > 0:
            i = (i - 1) % len(row)
            x -= screen.text_width(row[i])
            screen.text(x, _ROW_Y, row[i])
            x -= _GAP

    def _draw_group(self, screen: Screen):
        group, apart = self._row[self.at], 2 * CHAR_W + 6
        x = (screen.WIDTH - len(group) * apart) // 2
        for i, char in enumerate(group):
            if i == self._inside:
                screen.rect(x + i * apart + 2, _BOTTOM_Y - 1, apart - 4, 17, fill=True)
            screen.text(x + i * apart + (apart - CHAR_W) // 2, _BOTTOM_Y + 2, self._cased(char), invert=i == self._inside)
