"""Get, update and remove apps. The core does the work: see core/app_service.py."""

from shuffy import App

app = App()
ui = app.ui
WAIT = "One moment..."
ROWS = ("Get apps", "Updates", "Installed apps")
SOURCES = {"catalog": "from the app list", "file": "from a file"}
state = None        # what the core is doing, also for an earlier visit of this screen
busy = None         # the screen that shows it
mine = False        # it was started from here, so its answer will come


# -- the first page ------------------------------------------------------------------------
def home(at=0):
    ui.menu("Apps", list(ROWS), lambda n: (get_apps, updates, installed)[n](), at, app.quit)


def back_to(row):
    return lambda: home(ROWS.index(row))


def list_page(do, title, empty, row, chosen, at=0):
    """A list of any length. The core loads it again when its first part is asked for."""
    left = back_to(title)
    items = {}

    def came(first, part):
        items.update(enumerate(part["items"], first))
        return [row(item) for item in part["items"]]

    def fetch(first, done):
        if first in items:          # the first part is here already
            done([row(items[n]) for n in range(first, min(first + 50, len(items)))])
        else:
            app.request(do, {"first": first}, lambda part: done(came(first, part)), lambda error: done([]))

    def here(part):
        came(0, part)
        if part["total"]:
            total = part["total"]
            ui.long_menu(title, total, fetch, lambda n: chosen(items[n], n), min(at, total - 1), left)
        else:
            ui.message(empty, left)
    app.ask(WAIT, do, {"first": 0}, here, left)


# -- while something is installed ----------------------------------------------------------------
def show_busy(text):
    global busy
    if busy:
        busy.close()
    busy = ui.busy(text, app.quit)      # leaving does not stop it


def hide_busy():
    global busy
    busy.close()
    busy = None


def changed(new):
    """The core has something new to tell."""
    global state
    first, state = state is None, new
    if new["busy"]:
        if first or busy:
            show_busy(f"{new['busy']}\n{new['step']}")
    elif first:
        home()
    elif busy and not mine:         # it began before this screen was opened
        hide_busy()
        ui.message(new["result"], home)


def work(name, do, args, left, failed):
    """Install or update. Then the core's words about how it ended, and left() or failed()."""
    global mine
    mine = True

    def ended(text, then):
        global mine
        mine = False
        hide_busy()
        ui.message(text, then)
    show_busy(f"{name}\n{WAIT}")
    app.request(do, args, lambda text: ended(text, left), lambda error: ended(error, failed))


def wants(name, words, now_also=""):
    return f"{name[:14]}{now_also} wants to:\n" + "\n".join(f"- {w}" for w in words)


# -- get apps --------------------------------------------------------------------------------------
def get_apps(at=0):
    def row(item):
        return ("*" if item["installed"] else " ") + item["name"]
    list_page("apps.catalog", ROWS[0], "No apps yet.", row, app_page, at)


def app_page(item, at, row=0):
    def left():
        get_apps(at)

    def again(row=0):
        return lambda: app_page(item, at, row)

    def here(info):
        name, version, old = info["name"], info["version"], info["installed"]
        if not item["usable"]:
            action = "Needs a newer shuffy"
        elif not old:
            action = f"Install {version}"
        elif info["newer"]:
            action = f"Update to {version}"
        else:
            action = f"Go back to {version}" if info["older"] else f"Install {version} again"

        def chosen(n):
            if n:
                about()
            elif not item["usable"]:
                again()()
            elif info["takes"] == "installed":
                ui.message(f"{name} is installed from somewhere else. Remove it first.", again())
            elif info["takes"] == "saved":
                ui.confirm("Data saved by another app with this id is still here. Delete it?",
                           lambda yes: read() if yes else again()())
            else:
                read()

        def about():
            size = f"{max(0.1, info['size'] / 1e6):.1f} MB"
            text = [f"{name} {version}", f"by {info['author']}" * bool(info["author"]), info["summary"], size,
                    wants("It", info["words"]) if info["words"] else "It wants nothing special."]
            ui.message("\n".join(t for t in text if t), again(1))

        def read():
            replaces = f"{version} replaces {old}.\n" if old and old != version else ""
            question = lambda: ui.confirm(f"{replaces}Install {name}?", sure)
            if info["words"]:
                ui.message(wants("It", info["words"]), question)
            else:
                question()

        def sure(yes):
            if yes:
                work(name, "apps.install", {"id": item["id"], "version": version, "delete_saved": info["takes"] == "saved"},
                     left, again())
            else:
                again()()
        ui.menu(name, [action, "About"], chosen, row, left)
    app.ask(WAIT, "apps.look", {"id": item["id"]}, here, left)


# -- updates ------------------------------------------------------------------------------------------
def updates():
    left = back_to(ROWS[1])

    def here(found):
        if found["failed"]:
            ui.message("\n".join(found["failed"]), lambda: show(found["items"], None))
        else:
            show(found["items"], "Everything is up to date.")

    def show(items, nothing):
        if not items:
            ui.message(nothing, left) if nothing else left()
            return
        ui.menu(ROWS[1], ["Update all"] + [ui.row(i["name"], i["version"]) for i in items],
                lambda n: update(items if n == 0 else [items[n - 1]], left), 0, left)
    app.ask("Looking for updates...", "apps.updates", {}, here, left)


def update(items, left):
    """Those that want to do more than before ask first. Then all in one go."""
    waiting, agreed = list(items), []

    def next_one():
        while waiting:
            item = waiting.pop(0)
            if item["new_words"]:
                def answered(yes, item=item):
                    if yes:
                        agreed.append(item)
                    next_one()
                ui.message(wants(item["name"], item["new_words"], " now also"),
                           lambda: ui.confirm(f"Update {item['name']}?", answered))
                return
            agreed.append(item)
        if agreed:
            work(agreed[0]["name"], "apps.update", {"ids": [i["id"] for i in agreed]}, left, left)
        else:
            ui.message("Nothing was updated.", left)
    next_one()


# -- installed apps --------------------------------------------------------------------------------------
def installed(at=0):
    list_page("apps.installed", ROWS[2], "No apps installed yet.", lambda item: item["name"], installed_page, at)


def installed_page(item, at, row=0):
    def left():
        installed(at)

    def again(row):
        return lambda: installed_page(item, at, row)

    def look():
        def here(found):
            if found["items"]:
                update(found["items"], left)
            else:
                ui.message("\n".join(found["failed"]) or "Everything is up to date.", again(0))
        if item["source"] == "file":
            ui.message("It was installed from a file, so there is no place to look.", again(0))
        else:
            app.ask("Looking for updates...", "apps.updates", {"id": item["id"]}, here, again(0))

    def about():
        ui.message(f"{item['name']} {item['version']}\n{SOURCES.get(item['source'], item['source'])}\n{item['id']}", again(1))

    def remove():
        def sure(yes):
            if not yes:
                again(2)()
            elif item["saved"]:
                ui.menu("Its saved data:", ["Keep", "Delete"], lambda n: gone(n == 1), 0, again(2))
            else:
                gone(False)

        def gone(data):
            app.ask(WAIT, "apps.remove", {"id": item["id"], "data": data},
                    lambda _: ui.message(f"{item['name']} is removed.", back_to(ROWS[2])), left)
        ui.confirm(f"Remove {item['name']}?", sure)
    ui.menu(item["name"], ["Look for an update", "About", "Remove"], lambda n: (look, about, remove)[n](), row, left)


def failed(error):
    ui.clear()
    ui.message(error, app.quit)


app.watch("apps", changed, failed)


@app.on_draw
def draw(screen):           # only for a moment
    screen.text(0, 0, "Apps")
    screen.line(0, 11, screen.WIDTH - 1, 11)
    screen.text(0, 24, WAIT)


app.run()
