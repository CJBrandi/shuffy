"""The file list behind app.pick_file: drawn by the core, so an app needs no permission for it.

The app gets the one file the user chose, already open, and learns nothing else about the folder.
"""

from ..files import Files, FilesError
from ..sdk.screen import Screen
from ..sdk.ui import _Menu

NOTHING = "(no files)"


class Picker:
    def __init__(self, files: Files, suffix: str):
        self._files, self._suffix = files, suffix.lower()
        self._folders: list[str] = []
        self.chosen: str | None = None      # its path, once select() has said True
        self._show()

    def _show(self, at: int = 0):
        try:
            found = self._files.list("/".join(self._folders))
        except FilesError:
            found = []      # there is no folder yet, or it is gone
        self._rows = [(e.name, e.is_folder) for e in found if e.is_folder or e.name.lower().endswith(self._suffix)]
        texts = [name + "/" if folder else name for name, folder in self._rows] or [NOTHING]
        title = self._folders[-1] if self._folders else "Choose a file"
        self._menu = _Menu(title, texts, lambda row: None, at)

    def move(self, steps: int):
        self._menu.move(steps)

    def select(self) -> bool:
        """True: done, look at `chosen`."""
        if not self._rows:
            return self.back()
        name, folder = self._rows[self._menu.at]
        if folder:
            self._folders.append(name)
            self._show()
            return False
        self.chosen = "/".join([*self._folders, name])
        return True

    def back(self) -> bool:
        """One folder up. True: left the list without a file."""
        if not self._folders:
            return True
        left = self._folders.pop()
        self._show()
        if (left, True) in self._rows:
            self._menu.move(self._rows.index((left, True)))
        return False

    def draw(self) -> bytes:
        screen = Screen()
        self._menu.draw(screen)
        return screen.frame()
