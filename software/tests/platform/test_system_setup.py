"""Files and services of the system are changed so that they can be put back. Everything happens in a folder that plays the system."""

import os
import stat
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple

import pytest

from shuffy import bootconfig, system_setup
from shuffy.system_setup import SystemSetup

CONFIG = "/boot/firmware/config.txt"


class Cut(BaseException):
    """The power is gone."""


class System:
    """A folder with some files, and services that remember their state."""

    def __init__(self, folder: Path):
        self.root, self.ours, self.said = folder / "root", folder / "ours", []
        self.units = {"mpd.service": "enabled", "mpd.socket": "enabled", "quiet.service": "disabled", "off.service": "masked", "fixed.service": "static", "bluealsa.service": "enabled"}
        self.write("/etc/mpd.conf", "the first\n")
        self.write("/etc/secret.conf", "for root only\n", 0o600)
        self.write(CONFIG, "# config\ndtparam=audio=on\n")
        (self.root / "etc/link.conf").symlink_to("mpd.conf")
        (self.root / "var/lib").mkdir(parents=True)
        self.ours.mkdir()

    def write(self, path, text, mode=0o644):
        p = self.root / path.lstrip("/")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        p.chmod(mode)

    def read(self, path):
        return (self.root / path.lstrip("/")).read_text()

    def exists(self, path):
        return os.path.lexists(self.root / path.lstrip("/"))

    def source(self, text):
        p = self.ours / "file"
        p.write_text(text)
        return p

    def run(self, command, **options):
        assert command[0] == "systemctl"
        verb, unit, out, code = command[1], command[-1], "", 0
        if verb == "daemon-reload":
            return type("Result", (), {"stdout": "", "returncode": 0})
        if unit not in self.units and self.exists(f"/etc/systemd/system/{unit}"):
            self.units[unit] = "disabled"
        state = self.units.get(unit, "not-found")
        if verb == "is-enabled":
            out, code = state + "\n", 0 if state in ("enabled", "static") else 1
        elif verb == "enable":
            assert state not in ("masked", "not-found"), f"systemctl refuses to enable {unit}"
            self.units[unit] = "enabled"
        elif verb == "disable":
            assert state != "masked", unit
            self.units[unit] = "disabled"
        elif verb == "mask":
            self.units[unit] = "masked"
        elif verb == "unmask":
            self.units[unit] = "disabled" if state == "masked" else state
        else:
            raise AssertionError(command)
        return type("Result", (), {"stdout": out, "returncode": code})

    def setup(self):
        return SystemSetup(self.root, run=self.run, say=self.said.append)

    def picture(self):
        files = {}
        for p in sorted(self.root.rglob("*")):
            mode = stat.S_IMODE(p.lstat().st_mode) if not p.is_symlink() else None
            files[str(p.relative_to(self.root))] = (mode, os.readlink(p) if p.is_symlink() else p.read_text() if p.is_file() else None)
        ours = [u for u in self.units if u.startswith("shuffy") and not self.exists(f"/etc/systemd/system/{u}")]
        return files, {u: state for u, state in self.units.items() if u not in ours}


@pytest.fixture
def system(tmp_path):
    return System(tmp_path)


def test_put_keeps_the_original_once(system):
    before = system.picture()
    assert system.setup().put(system.source("ours 1\n"), "/etc/mpd.conf") is True
    assert system.setup().put(system.source("ours 2\n"), "/etc/mpd.conf") is True
    assert system.read("/etc/mpd.conf") == "ours 2\n" and system.said == []
    assert system.setup().restore() == []
    assert system.picture() == before


def test_put_the_same_again_changes_nothing(system):
    system.setup().put(system.source("ours\n"), "/etc/mpd.conf")
    was = (system.root / "etc/mpd.conf").stat()
    assert system.setup().put(system.source("ours\n"), "/etc/mpd.conf") is False
    now = (system.root / "etc/mpd.conf").stat()
    assert (was.st_mtime_ns, was.st_ino) == (now.st_mtime_ns, now.st_ino)


def test_the_original_was_the_same_as_ours(system):
    before = system.picture()
    assert system.setup().put(system.source("the first\n"), "/etc/mpd.conf") is False
    system.setup().put(system.source("ours\n"), "/etc/mpd.conf")
    system.setup().restore()
    assert system.picture() == before


def test_new_file_and_its_folders_are_gone_after_restore(system):
    before = system.picture()
    system.setup().put(system.source("#!/bin/sh\n"), "/usr/lib/new/folder/hook", 0o755)
    assert stat.S_IMODE((system.root / "usr/lib/new/folder/hook").stat().st_mode) == 0o755
    system.setup().restore()
    assert system.picture() == before


def test_a_folder_with_something_else_in_it_stays(system):
    system.setup().put(system.source("x"), "/etc/new/ours")
    system.write("/etc/new/theirs", "y")
    system.setup().restore()
    assert system.read("/etc/new/theirs") == "y" and not system.exists("/etc/new/ours")


def test_mode_and_link_are_restored(system):
    before = system.picture()
    system.setup().put(system.source("ours\n"), "/etc/secret.conf")
    system.setup().put(system.source("ours\n"), "/etc/link.conf")
    assert system.read("/etc/mpd.conf") == "the first\n"        # not written through the link
    assert not (system.root / "etc/link.conf").is_symlink()
    system.setup().restore()
    assert system.picture() == before


def test_changed_by_the_user_before_an_update(system):
    system.setup().put(system.source("ours 1\n"), "/etc/mpd.conf")
    system.write("/etc/mpd.conf", "ours 1\nand mine\n")
    system.setup().put(system.source("ours 2\n"), "/etc/mpd.conf")
    assert system.read("/etc/mpd.conf") == "ours 2\n" and system.read("/etc/mpd.conf.before-shuffy-update") == "ours 1\nand mine\n"
    assert len(system.said) == 1 and "/etc/mpd.conf.before-shuffy-update" in system.said[0]
    system.setup().restore()
    assert system.read("/etc/mpd.conf") == "the first\n" and system.exists("/etc/mpd.conf.before-shuffy-update")


def test_changed_by_the_user_before_restore(system):
    system.setup().put(system.source("ours\n"), "/etc/mpd.conf")
    system.setup().put(system.source("new\n"), "/etc/new.conf")
    system.write("/etc/mpd.conf", "mine\n"), system.write("/etc/new.conf", "mine too\n")
    assert sorted(system.setup().restore()) == ["/etc/mpd.conf", "/etc/new.conf"]
    assert system.read("/etc/mpd.conf") == "mine\n" and system.read("/etc/mpd.conf.before-shuffy") == "the first\n"
    assert system.read("/etc/new.conf") == "mine too\n" and not system.exists("/etc/new.conf.before-shuffy")


def test_deleted_by_the_user_before_restore(system):
    before = system.picture()
    system.setup().put(system.source("ours\n"), "/etc/mpd.conf")
    (system.root / "etc/mpd.conf").unlink()
    assert system.setup().restore() == [] and system.picture() == before


def test_edit_is_taken_out_and_other_lines_stay(system):
    assert system.setup().edit(CONFIG, "config.txt") is True and system.setup().edit(CONFIG, "config.txt") is False
    assert bootconfig.BEGIN in system.read(CONFIG)
    system.write(CONFIG, system.read(CONFIG).replace("audio=on\n", "audio=on\nhdmi_group=1\n") + "arm_freq=900\n")
    system.setup().restore()
    assert system.read(CONFIG) == "# config\ndtparam=audio=on\nhdmi_group=1\narm_freq=900\n"


def test_edit_of_a_file_that_is_not_there(system):
    assert system.setup().edit("/boot/firmware/other.txt", "config.txt") is False
    assert not system.exists("/boot/firmware/other.txt")


def test_units_get_their_old_state(system):
    before = dict(system.units)
    s = system.setup()
    s.disable("mpd.service"), s.mask("mpd.socket"), s.disable("nothing.service"), s.enable("quiet.service"), s.disable("off.service"), s.mask("fixed.service")
    assert system.units["mpd.service"] == "disabled" and system.units["mpd.socket"] == "masked" and system.units["quiet.service"] == "enabled"
    assert "nothing.service" not in system.units and system.units["off.service"] == "masked"
    again = system.setup()
    again.disable("mpd.service"), again.mask("mpd.socket")      # the state before is the one of the first time
    system.setup().restore()
    assert system.units == before | {"fixed.service": "disabled"}       # our System calls an unmasked one so


def install(system, version="1"):
    s = system.setup()
    s.put(system.source(f"ours {version}\n"), "/etc/mpd.conf")
    s.put(system.source(f"hook {version}\n"), "/usr/lib/new/hook", 0o755)
    s.put(system.source("ours\n"), "/etc/link.conf")
    s.edit(CONFIG, "config.txt")
    s.disable("mpd.service"), s.mask("mpd.socket")


def cut_at(monkeypatch, n):
    """The n-th thing that changes the disk does not happen any more."""
    left = [n]

    class Os:
        def __getattr__(self, name):
            real = getattr(os, name)
            if name not in ("replace", "unlink", "mkdir", "rmdir", "symlink", "fsync", "chmod"):
                return real

            def step(*args, **options):
                left[0] -= 1
                if left[0] < 0:
                    raise Cut
                return real(*args, **options)
            return step
    monkeypatch.setattr(system_setup, "os", Os())
    return left


@pytest.mark.parametrize("what", ["install", "update", "restore"])
def test_power_cut_at_every_step(tmp_path, monkeypatch, what):
    for n in range(500):
        folder = tmp_path / str(n)
        folder.mkdir()
        system = System(folder)
        before = system.picture()
        if what != "install":
            install(system)
        left = cut_at(monkeypatch, n)
        try:
            system.setup().restore() if what == "restore" else install(system, "2")
        except Cut:
            pass
        monkeypatch.setattr(system_setup, "os", os)
        if what != "restore":
            install(system, "2")
            assert system.read("/etc/mpd.conf") == "ours 2\n" and system.read("/usr/lib/new/hook") == "hook 2\n"
        assert system.setup().restore() == [] and system.said == []
        assert system.picture() == before, f"cut at step {n}"
        if left[0] >= 0:
            assert n > 10       # it really was cut at many places
            return
    raise AssertionError("it never came to its end")


def test_original_of_the_old_player_is_used(system):
    system.write("/etc/mpd.conf.shuffy-orig", "from Debian\n"), system.write("/etc/mpd.conf", "the old player's\n")
    system.write(CONFIG + ".shuffy-orig", "old\n")
    install(system)
    assert not system.exists("/etc/mpd.conf.shuffy-orig")
    system.setup().restore()
    assert system.read("/etc/mpd.conf") == "from Debian\n" and not system.exists(CONFIG + ".shuffy-orig")


def test_restore_twice_and_without_record(system):
    before = system.picture()
    assert system.setup().restore() == []
    install(system)
    system.setup().restore()
    assert system.setup().restore() == [] and system.picture() == before


def test_damaged_record_is_not_guessed(system):
    install(system)
    (system.root / "var/lib/shuffy-setup/record.json").write_text("{")
    with pytest.raises(system_setup.SetupError, match="record.json"):
        system.setup().restore()
    assert system.read("/etc/mpd.conf") == "ours 1\n"


# -- what the installer changes ----------------------------------------------------------------------
ETC = Path(__file__).parents[2] / "etc"
CMDLINE = "/boot/firmware/cmdline.txt"


def test_everything_the_installer_changes_can_be_put_back(system):
    system.write(CMDLINE, "console=tty1 root=PARTUUID=22d631a0-02 rootwait resize\n")
    system.units |= {u: "enabled" for u in ("apt-daily.timer", "man-db.timer", "udisks2.service")}
    before = system.picture()
    s = system.setup()
    system_setup.install(s, ETC, brought=["mpd", "bluez-alsa-utils"])
    first = system.picture()
    assert system.units["shuffy.service"] == "enabled" and system.units["mpd.socket"] == "masked"
    assert {system.units[u] for u in ("mpd.service", "apt-daily.timer", "man-db.timer", "udisks2.service")} == {"disabled"}
    assert system.read("/etc/mpd.conf") == (ETC / "mpd-os.conf").read_text() and system.read("/etc/asound.conf") == (ETC / "asound-os.conf").read_text()
    assert "cgroup_enable=memory" in system.read(CMDLINE) and "gpio=24=op,dh" in system.read(CONFIG)
    assert system.exists("/etc/shuffy-device") and os.access(system.root / "usr/local/bin/shuffy", os.X_OK) and os.access(system.root / "usr/lib/systemd/system-shutdown/shuffy-latch", os.X_OK)
    system_setup.install(system.setup(), ETC, brought=[])
    assert {k: v for k, v in system.picture()[0].items() if "shuffy-setup" not in k} == {k: v for k, v in first[0].items() if "shuffy-setup" not in k}
    assert system.setup().restore() == []
    # what came with the packages stays off: MPD would open its port to the whole network
    assert system.picture() == (before[0], before[1] | {"mpd.service": "disabled", "mpd.socket": "disabled", "bluealsa.service": "disabled"})


def test_who_had_mpd_before_gets_it_back(system):
    before = dict(system.units)
    system_setup.install(system.setup(), ETC, brought=[])
    system.setup().restore()
    assert system.units["mpd.service"] == before["mpd.service"] and system.units["mpd.socket"] == before["mpd.socket"]


def test_the_word_in_cmdline_was_there_before(system):
    system.write(CMDLINE, "console=tty1 cgroup_enable=memory\n")
    assert system.setup().edit(CMDLINE, "cmdline.txt") is False
    system.setup().restore()
    assert system.read(CMDLINE) == "console=tty1 cgroup_enable=memory\n"


def test_block_of_the_old_player_is_taken_out_too(system):
    system.write(CONFIG, bootconfig.apply(system.read(CONFIG)))
    assert system.setup().edit(CONFIG, "config.txt") is False
    system.setup().restore()
    assert system.read(CONFIG) == "# config\ndtparam=audio=on\n"


def test_cloud_init_is_switched_off_and_on_again(system):
    system.write("/etc/cloud/cloud.cfg", "x")
    before = system.picture()
    system_setup.main(["first-start"], system.setup(), users=[])
    assert system.exists("/etc/cloud/cloud-init.disabled")
    system_setup.main(["restore"], system.setup())
    assert system.picture() == before


def test_restore_says_which_files_stay(system, capsys):
    system.setup().put(system.source("ours\n"), "/etc/mpd.conf")
    system.write("/etc/mpd.conf", "mine\n")
    assert system_setup.main(["restore"], system.setup()) == 0
    assert "/etc/mpd.conf was changed" in " ".join(system.said) and "/etc/mpd.conf.before-shuffy" in " ".join(system.said)


def test_nothing_was_brought(system):
    """What install.sh passes then is an empty text."""
    system.units["man-db.timer"] = "enabled"
    before = system.picture()
    assert system_setup.main(["install", "--brought", ""], system.setup()) == 0 and system.units["man-db.timer"] == "disabled"
    assert system_setup.main(["restore"], system.setup()) == 0
    assert system.picture() == before


class User(NamedTuple):
    pw_name: str
    pw_dir: str
    pw_uid: int = 501
    pw_gid: int = 20


def test_the_user_from_imager_may_use_shuffy(system, tmp_path, monkeypatch):
    """Imager's user is made at the first start of a card, long after shuffy was installed on it."""
    ann, bob = tmp_path / "ann", tmp_path / "bob"
    ann.mkdir(), (bob / "Music").mkdir(parents=True)
    ran, owners = [], []
    users = [User("ann", str(ann)), User("bob", str(bob)), User("gone", str(tmp_path / "gone"))]
    monkeypatch.setattr("os.chown", lambda path, uid, gid, **options: owners.append((Path(path), uid, options)))
    system_setup.welcome(users, run=lambda command, **options: ran.append(command))
    assert ran == [["usermod", "-aG", "shuffy,shuffy-files", name] for name in ("ann", "bob", "gone")]
    assert os.readlink(ann / "Music") == "/srv/music" and owners == [(ann / "Music", 501, {"follow_symlinks": False})]
    assert not (bob / "Music").is_symlink()


def test_who_is_a_user(monkeypatch):
    """Those who may use sudo. No system accounts."""
    monkeypatch.setattr("grp.getgrnam", lambda name: {"sudo": SimpleNamespace(gr_mem=["pi", "ann", "gone"])}[name])
    known = {"pi": User("pi", "/home/pi", 1000), "ann": User("ann", "/home/ann", 1001)}
    monkeypatch.setattr("pwd.getpwnam", lambda name: known[name])
    assert [u.pw_name for u in system_setup.sudo_users()] == ["pi", "ann"]
