"""The lists: what to play."""

MANY = 50       # more than this, and the first letter is asked for first
WAIT = "One moment..."
NO_MUSIC = "No music yet\nCopy songs to the music folder."


class Library:
    def __init__(self, app, loaded, show_player):
        """loaded() tells if there is a song to go back to. show_player(back) opens the playing
        screen; back() is what leads out of it again."""
        self.app, self.loaded, self.show_player = app, loaded, show_player

    # -- the first list ----------------------------------------------------------------------
    def home(self, start: str = ""):
        rows = {"Shuffle all": self._shuffle_all, "Playlists": self.playlists, "Artists": self.artists, "All songs": self.all_songs}
        if self.loaded():
            rows = {"Now playing": self._now_playing, **rows}
        names = list(rows)
        self.app.ui.menu("Music", names, lambda n: rows[names[n]](), names.index(start) if start in names else 0, self.app.quit)

    def _to(self, row: str):
        return lambda *_: self.home(row)

    def _now_playing(self):
        if self.loaded():
            self.show_player(self._to("Now playing"))
        else:               # it was lost while this list was open
            self.home()

    def _shuffle_all(self):
        self._play({"what": "songs", "shuffle": True}, self._to("Shuffle all"))

    # -- lists of names ------------------------------------------------------------------------
    def playlists(self, at: int = 0):
        self._names("playlists", "Playlists", at, self._to("Playlists"), "No playlists yet\nMake them on a computer.")

    def artists(self):
        self._by_letter("artists", "Artists", self._to("Artists"),
                        lambda at, left: self._names("artists", "Artists", at, left, NO_MUSIC))

    def _names(self, what: str, title: str, at: int, left, empty: str):
        """All playlists or artists. Choosing one shows its songs."""
        def show(total, fetch, ids, selected):
            def chosen(n):
                one = "artist" if what == "artists" else "playlist"
                name, text = ids[n]
                self._songs(one, name, text, 0, lambda: self._names(what, title, n, left, empty))
            return self.app.ui.long_menu(title, total, fetch, chosen, selected, left)
        self._open({"what": what}, at, left, empty, show)

    # -- lists of songs --------------------------------------------------------------------------
    def all_songs(self):
        self._by_letter("songs", "All songs", self._to("All songs"),
                        lambda at, left: self._songs("songs", None, "All songs", at, left))

    def _songs(self, what: str, id: str | None, title: str, at: int, left):
        """`at` counts the row "Shuffle" too."""
        def show(total, fetch, ids, selected):
            def chosen(n):
                back = lambda: self._songs(what, id, title, n, left)
                which = {"shuffle": True} if n == 0 else {"at": n - 1, "song": ids[n - 1][0]}
                self._play({"what": what, "id": id, **which}, back)
            return self.app.ui.long_menu(title, total, fetch, chosen, selected, left, ["Shuffle"])
        self._open({"what": what, "id": id}, at, left,
                   "This playlist is empty" if what == "playlist" else NO_MUSIC, show, head=1)

    def _play(self, args: dict, back):
        self.app.ask(WAIT, "music.play", args, lambda _: self.show_player(back), back)

    # -- how a list is fetched -------------------------------------------------------------------
    def _open(self, args: dict, at: int, left, empty: str, show, head=0):
        """Fetch the part around `at`, then show(total, fetch, ids, selected). ids: position -> (id, text)."""
        def here(page, begin, selected):
            if not page["total"]:
                self.app.ui.message(empty, left)
                return
            ids = {}

            def keep(first, part):
                ids.update({first + i: (item["id"], item["text"]) for i, item in enumerate(part["items"])})
                return [item["text"] for item in part["items"]]

            texts = keep(begin, page)

            def fetch(first, done):
                if first == begin:
                    done(texts)
                    return

                def failed(error):
                    done([])
                    if self.app.ui.is_current(menu):
                        self.app.ui.message(error)

                def received(more):
                    if more["total"] == page["total"]:
                        done(keep(first, more))
                    elif self.app.ui.is_current(menu):
                        # Rebuild with the new bounds and discard old row-to-file mappings.
                        self.app.ui.clear()
                        here(more, first, menu.at)
                    else:
                        done([])

                self.app.request("music.list", {**args, "first": first}, received, failed)
            menu = show(page["total"], fetch, ids, selected)

        first = max(0, at - head) // 50 * 50
        self.app.ask(WAIT, "music.list", {**args, "first": first}, lambda page: here(page, first, at), left)

    def _by_letter(self, what: str, title: str, left, show):
        """show(at, left) opens the list. A long one starts at the letter that was picked."""
        head = 1 if what == "songs" else 0      # the row "Shuffle"

        def letters(found, at=0):
            if sum(x["count"] for x in found) <= MANY:
                show(0, left)
                return
            rows = [self.app.ui.row(x["letter"], str(x["count"])) for x in found]
            self.app.ui.menu(title, rows, lambda n: show(found[n]["first"] + head, lambda: letters(found, n)), at, left)
        self.app.ask(WAIT, "music.letters", {"what": what}, letters, left)
