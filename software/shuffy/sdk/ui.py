"""Ready-made screens for apps: menu, confirm, message, ask_text.

While one is open it draws itself and takes "move", "select" and "back". The answer comes to
the function you give, after the screen has closed, so that function may open the next one.
"""

import textwrap
import time
from collections.abc import Callable

from .keyboard import Keyboard
from .screen import LINE_H, Screen

COLUMNS = 21
PART = 50       # rows of a long menu that are fetched at once
MOVE_S = 0.25   # how often a screen that waits moves
ROW_H = 10      # letters are 11 high: only the tails of g, p and y touch the next row


class _Menu:
    ROWS = 5

    def __init__(self, title: str, items: list[str], chosen: Callable[[int], None], at: int = 0,
                 left: Callable[[], None] | None = None):
        self.title, self.items, self.answer, self.left = title, list(items), chosen, left
        if not self.count():
            raise ValueError("a menu needs at least one item")
        self.at = self.top = 0
        self.move(at)

    def update(self, items: list[str]):
        """Show other rows, also while the menu is open. The user stays on the same text if it is still there."""
        here = self.items[self.at]
        self.items = list(items)
        if here in self.items:
            self.at = self.items.index(here)
        self.move(0)

    def count(self) -> int:
        return len(self.items)

    def text(self, row: int) -> str:
        return self.items[row]

    def ready(self) -> bool:
        return True

    def move(self, steps: int):
        self.at = max(0, min(self.count() - 1, self.at + steps))
        self.top = max(self.at - self.ROWS + 1, min(self.top, self.at))

    def select(self):
        self.answer(self.at)

    def back(self):
        if self.left:
            self.left()

    def draw(self, s: Screen):
        s.text(0, 0, self.title)
        s.line(0, 11, s.WIDTH - 1, 11)
        for at in range(self.top, min(self.top + self.ROWS, self.count())):
            y = 13 + (at - self.top) * ROW_H
            if at == self.at:
                s.rect(0, y, s.WIDTH, LINE_H, fill=True)
            s.text(2, y, self.text(at), invert=at == self.at)


class _LongMenu(_Menu):
    """The texts are fetched PART at a time, only near the row the user is on."""

    def __init__(self, title, total, fetch, chosen, at, left, first_rows):
        self.total, self.fetch = total, fetch
        self._parts: dict[int, list[str]] = {}      # number of the part -> its texts, empty until they come
        super().__init__(title, first_rows, chosen, at, left)
        self.top = max(0, min(self.at, self.count() - self.ROWS))      # what follows is what matters

    def count(self) -> int:
        return len(self.items) + self.total

    def _place(self, row: int) -> tuple[int, int]:
        return divmod(row - len(self.items), PART)

    def _known(self, row: int) -> bool:
        part, at = self._place(row)
        return row < len(self.items) or at < len(self._parts.get(part, ()))

    def text(self, row: int) -> str:
        if row < len(self.items):
            return self.items[row]
        part, at = self._place(row)
        return self._parts[part][at] if self._known(row) else "..."

    def ready(self) -> bool:
        return self._known(self.at)

    def move(self, steps: int):
        super().move(steps)
        for row in (self.at, self.at - 2 * self.ROWS, self.at + 2 * self.ROWS):
            row = max(len(self.items), min(self.count() - 1, row))
            part = self._place(row)[0]
            if self.total and part not in self._parts:
                self._parts[part] = []
                self.fetch(part * PART, lambda texts, part=part: self._came(part, list(texts)))

    def _came(self, part: int, texts: list[str]):
        if texts:
            self._parts[part] = texts
        else:
            del self._parts[part]       # it did not work: the next turn asks again


class _Busy:
    def __init__(self, text: str, left: Callable[[], None] | None):
        self.lines, self.left = [l for part in text.split("\n") for l in textwrap.wrap(part, COLUMNS)], left

    def ready(self) -> bool:
        return False

    def move(self, steps: int):
        pass

    def back(self):
        if self.left:
            self.left()

    def draw(self, s: Screen):
        for i, line in enumerate(self.lines[:3]):
            s.text((s.WIDTH - s.text_width(line)) // 2, 12 + i * LINE_H, line)
        step = int(time.monotonic() / MOVE_S) % 10      # there and back: it may take a minute, and must not look stuck
        s.rect(34 + 10 * min(step, 10 - step), 48, 10, 2, fill=True)
        hint = "hold: leave"
        s.text((s.WIDTH - s.text_width(hint)) // 2, 53, hint)


class _Text:
    """Some lines of text to scroll through, and a row at the bottom."""
    ROWS = 5

    def __init__(self, text: str):
        self.lines = [line for part in str(text).split("\n") for line in textwrap.wrap(part, COLUMNS) or [""]]
        self.top = 0

    def ready(self) -> bool:
        return True

    def scroll(self, steps: int):
        self.top = max(0, min(len(self.lines) - self.ROWS, self.top + steps))

    def draw(self, s: Screen):
        for row, line in enumerate(self.lines[self.top:self.top + self.ROWS]):
            s.text(0, row * ROW_H, line)


class _Message(_Text):
    def __init__(self, text: str, done: Callable[[], None] | None):
        super().__init__(text)
        self.done = done

    move = _Text.scroll

    def select(self):
        if self.done:
            self.done()

    back = select

    def draw(self, s: Screen):
        super().draw(s)
        more = self.top + self.ROWS < len(self.lines)
        s.text(110 if more else 114, 53, "..." if more else "OK", invert=not more)


class _Confirm(_Text):
    ROWS = 4

    def __init__(self, question: str, answered: Callable[[bool], None]):
        super().__init__(question)
        self.answered, self.yes = answered, False

    def move(self, steps: int):
        self.yes = steps > 0

    def select(self):
        self.answered(self.yes)

    def back(self):
        self.answered(False)

    def draw(self, s: Screen):
        super().draw(s)
        s.text(30, 50, "No", invert=not self.yes)
        s.text(80, 50, "Yes", invert=self.yes)


class _AskText(Keyboard):
    def __init__(self, title: str, entered: Callable[[str | None], None], start: str, limit: int):
        super().__init__(title, start, limit)
        self.entered = entered


class Busy:
    def __init__(self, screens: list, screen: _Busy):
        self._screens, self._screen = screens, screen

    def close(self) -> bool:
        """Take it away. False if it was gone already, because the user did not want to wait."""
        if self._screen not in self._screens:
            return False
        self._screens.remove(self._screen)
        return True


class Ui:
    def __init__(self):
        self._screens: list = []

    @property
    def open(self) -> bool:
        return bool(self._screens)

    def is_current(self, screen: _Menu | _Message) -> bool:
        """Whether this screen is still in front when a request finishes."""
        return bool(self._screens) and self._screens[-1] is screen

    def clear(self):
        """Take all open screens away, without calling anything. An app.ask() that still waits is given up."""
        self._screens.clear()       # the same list: Busy looks into it

    @property
    def moving(self) -> bool:
        """Does the open screen change by itself?"""
        return bool(self._screens) and isinstance(self._screens[-1], _Busy)

    @staticmethod
    def row(left: str, right: str = "") -> str:
        """One line of a menu with something at its right edge."""
        room = COLUMNS - len(right) - 1 if right else COLUMNS
        if len(left) > room:
            left = left[:room - 1] + "~"
        return left.ljust(room + 1) + right if right else left

    def menu(self, title: str, items: list[str], chosen: Callable[[int], None], at: int = 0,
             left: Callable[[], None] | None = None) -> _Menu:
        """A list to pick from. chosen(number) gets the position, the first is 0. It starts on row `at`.
        left() is called if the user goes back instead. update(items) on the result changes the rows."""
        menu = _Menu(title, items, chosen, at, left)
        self._screens.append(menu)
        return menu

    def long_menu(self, title: str, total: int, fetch: Callable[[int, Callable[[list[str]], None]], None],
                  chosen: Callable[[int], None], at: int = 0, left: Callable[[], None] | None = None, first_rows=()) -> _LongMenu:
        """A list of any length. fetch(first, done) must call done(texts), now or later, with the
        50 texts from number `first` on, or with [] if that failed. first_rows come before them and count too."""
        menu = _LongMenu(title, total, fetch, chosen, at, left, first_rows)
        self._screens.append(menu)
        return menu

    def busy(self, text: str, left: Callable[[], None] | None = None) -> "Busy":
        """Shown until close() is called on the result, or until the user goes back: then left() is called."""
        screen = _Busy(text, left)
        self._screens.append(screen)
        return Busy(self._screens, screen)

    def confirm(self, question: str, answered: Callable[[bool], None]):
        """A yes or no question, starting on No. answered(True) means yes."""
        self._screens.append(_Confirm(question, answered))

    def message(self, text: str, done: Callable[[], None] | None = None) -> _Message:
        """A text to read. Long texts scroll."""
        message = _Message(text, done)
        self._screens.append(message)
        return message

    def ask_text(self, title: str, entered: Callable[[str | None], None], start: str = "", limit: int = 63):
        """Typing. entered(text) when the user is done, entered(None) if they left."""
        self._screens.append(_AskText(title, entered, start, limit))

    def input(self, name: str, value: int) -> bool:
        """True if an open screen took it."""
        if not self._screens:
            return False
        if name in ("double", "triple"):        # quick clicks are just clicks here: "bb" is typed like that
            for _ in range(2 if name == "double" else 3):
                if self._screens:
                    self.input("select", 1)
            return True
        if name not in ("move", "select", "back"):
            return False
        top = self._screens[-1]
        if isinstance(top, _AskText):
            end = top.input(name, value)
            if end:
                self._screens.pop()
                top.entered(top.text if end == "done" else None)
        elif name == "move":
            self._screens[-1].move(value)
        elif name == "select":
            if top.ready():
                self._screens.pop().select()
        else:
            self._screens.pop().back()
        return True

    def draw(self, screen: Screen) -> bool:
        """True if an open screen drew itself."""
        if self._screens:
            self._screens[-1].draw(screen)
        return self.open
