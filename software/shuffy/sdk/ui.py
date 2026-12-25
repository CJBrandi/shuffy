"""Ready-made screens for apps: menu, confirm, message, ask_text.

While one is open it draws itself and takes "move", "select" and "back". The answer comes to
the function you give, after the screen has closed, so that function may open the next one.
"""

import textwrap
from collections.abc import Callable

from .keyboard import Keyboard
from .screen import LINE_H, Screen

COLUMNS = 21
ROW_H = 10      # letters are 11 high: only the tails of g, p and y touch the next row


class _Menu:
    ROWS = 5

    def __init__(self, title: str, items: list[str], chosen: Callable[[int], None]):
        if not items:
            raise ValueError("a menu needs at least one item")
        self.title, self.items, self.answer = title, list(items), chosen
        self.at = self.top = 0

    def move(self, steps: int):
        self.at = max(0, min(len(self.items) - 1, self.at + steps))
        self.top = max(self.at - self.ROWS + 1, min(self.top, self.at))

    def select(self):
        self.answer(self.at)

    def back(self):
        pass        # nothing was chosen, so nobody is told

    def draw(self, s: Screen):
        s.text(0, 0, self.title)
        s.line(0, 11, s.WIDTH - 1, 11)
        for row, item in enumerate(self.items[self.top:self.top + self.ROWS]):
            y, here = 13 + row * ROW_H, self.top + row == self.at
            if here:
                s.rect(0, y, s.WIDTH, LINE_H, fill=True)
            s.text(2, y, item, invert=here)


class _Text:
    """Some lines of text to scroll through, and a row at the bottom."""
    ROWS = 5

    def __init__(self, text: str):
        self.lines = [line for part in str(text).split("\n") for line in textwrap.wrap(part, COLUMNS) or [""]]
        self.top = 0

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


class Ui:
    def __init__(self):
        self._screens: list = []

    @property
    def open(self) -> bool:
        return bool(self._screens)

    def menu(self, title: str, items: list[str], chosen: Callable[[int], None]):
        """A list to pick from. chosen(number) gets the position, the first is 0."""
        self._screens.append(_Menu(title, items, chosen))

    def confirm(self, question: str, answered: Callable[[bool], None]):
        """A yes or no question, starting on No. answered(True) means yes."""
        self._screens.append(_Confirm(question, answered))

    def message(self, text: str, done: Callable[[], None] | None = None):
        """A text to read. Long texts scroll."""
        self._screens.append(_Message(text, done))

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
            self._screens.pop().select()
        else:
            self._screens.pop().back()
        return True

    def draw(self, screen: Screen) -> bool:
        """True if an open screen drew itself."""
        if self._screens:
            self._screens[-1].draw(screen)
        return self.open
