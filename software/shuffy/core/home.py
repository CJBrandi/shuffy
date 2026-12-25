"""The home list: pick an app."""

from ..sdk.screen import Screen
from .controls import Input

ROWS = 5
ROW_H = 10
NOTICE_Y = 53


class Home:
    def __init__(self, names: list[str]):
        self.names = names
        self.chosen = 0
        self.notice = ""        # one line at the bottom, gone with the next input
        self._top = 0

    def input(self, event: Input) -> int | None:
        """Returns the number of the app to start, if one was chosen."""
        self.notice = ""
        if not self.names:
            return None
        if event.name == "move":
            self.chosen = max(0, min(len(self.names) - 1, self.chosen + event.value))
            self._top = max(self.chosen - ROWS + 1, min(self._top, self.chosen))
        return self.chosen if event.name == "select" else None

    def draw(self) -> bytes:
        s = Screen()
        if not self.names:
            s.text(0, 0, "No apps yet")
        for row, name in enumerate(self.names[self._top:self._top + ROWS]):
            chosen, y = self._top + row == self.chosen, row * ROW_H
            if chosen:
                s.rect(0, y, s.WIDTH, ROW_H, fill=True)
            s.text(2, y, name, invert=chosen)
        if self.notice:
            s.text(0, NOTICE_Y, self.notice)
        return s.frame()


def message(text: str) -> bytes:
    s = Screen()
    s.text(max(0, (s.WIDTH - s.text_width(text)) // 2), 26, text)
    return s.frame()
