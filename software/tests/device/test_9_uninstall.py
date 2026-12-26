from pathlib import Path

from conftest import differences, picture, run


def test_uninstall_leaves_nothing(before, installed):
    Path("/srv/music/song.mp3").write_text("mine")
    run("systemctl", "stop", "shuffy", check=False)
    print(run("python3", "-m", "shuffy.system_setup", "restore", cwd="/opt/shuffy/current"))
    run("rm", "-rf", "/opt/shuffy")
    run("systemctl", "daemon-reload")
    files, units = picture()
    left = differences(before[0], files)
    left = {k: v for k, v in left.items() if not k.startswith(("/etc/group", "/etc/gshadow"))}
    print("\n".join(f"{k}: {a} -> {b}" for k, (a, b) in left.items()))
    assert left == {}      # our group stays, like the packages
    assert set(differences(before[1], units).items()) <= {
        ("mpd.service", ("enabled", "disabled")), ("mpd.socket", ("enabled", "disabled")), ("bluealsa.service", ("enabled", "disabled"))}
    assert Path("/srv/music/song.mp3").read_text() == "mine"
