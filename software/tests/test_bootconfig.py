import pytest

from shuffy import bootconfig
from shuffy.bootconfig import BEGIN, END, apply, block_text

ORIGINAL = """# Raspberry Pi config
dtparam=audio=on
enable_uart=1
[cm4]
otg_mode=1
"""


def test_adds_block_to_plain_file():
    out = apply(ORIGINAL)
    assert out.startswith(ORIGINAL.rstrip("\n"))
    assert BEGIN in out and END in out
    assert out.endswith(block_text())


def test_is_idempotent():
    once = apply(ORIGINAL)
    assert apply(once) == once


def test_block_starts_with_all_so_it_is_not_inside_a_filter():
    out = apply(ORIGINAL)
    block = out[out.index(BEGIN):]
    assert block.splitlines()[1] == "[all]"


def test_replaces_old_block_content():
    old = apply(ORIGINAL).replace("dtparam=watchdog=on", "dtparam=watchdog=off")
    new = apply(old)
    assert "dtparam=watchdog=on" in new
    assert "dtparam=watchdog=off" not in new
    assert new.count(BEGIN) == 1


def test_required_lines_present():
    lines = block_text().splitlines()
    for line in ["dtparam=spi=on", "dtparam=audio=off", "dtoverlay=hifiberry-dac",
                 "dtoverlay=rotary-encoder,pin_a=17,pin_b=27,relative_axis=1",
                 "dtparam=watchdog=on", "gpio=24=op,dh"]:
        assert line in lines, line


def test_no_gpio23_setting_and_no_gpio24_pull():
    text = block_text()
    assert "gpio=23" not in text and "gpio=25" not in text
    assert "gpio=24=op,dh" in text  # firmware owns LATCH


def test_unmatched_markers_are_refused():
    with pytest.raises(ValueError):
        apply(ORIGINAL + BEGIN + "\n")


def test_text_outside_block_is_untouched():
    out = apply(ORIGINAL)
    assert out.startswith("# Raspberry Pi config\ndtparam=audio=on\nenable_uart=1\n[cm4]\notg_mode=1\n")


def test_apply_file_writes_only_when_changed(tmp_path):
    p = tmp_path / "config.txt"
    p.write_text(ORIGINAL)
    assert bootconfig.apply_file(str(p)) is True
    assert bootconfig.apply_file(str(p)) is False
    assert p.read_text() == apply(ORIGINAL)


@pytest.mark.parametrize("text", [ORIGINAL, "", "a=1\n", "a=1\n\n\n[pi4]\nb=2\n"])
def test_remove_gives_the_original_back(text):
    assert bootconfig.remove(apply(text)) == text
    assert bootconfig.remove(text) == text


def test_remove_keeps_lines_added_later():
    assert bootconfig.remove(apply(ORIGINAL) + "arm_freq=900\n") == ORIGINAL + "arm_freq=900\n"


LINE = "console=serial0,115200 console=tty1 root=PARTUUID=22d631a0-02 rootfstype=ext4 fsck.repair=yes rootwait resize cfg80211.ieee80211_regdom=DE\n"


@pytest.mark.parametrize("text", [LINE, LINE.strip(), "root=/dev/sda1  quiet \n"])
def test_cmdline_stays_one_line_and_keeps_every_word(text):
    put, take = bootconfig.EDITS["cmdline.txt"]
    new = put(text)
    assert new.strip().count("\n") == 0 and new.split() == text.split() + ["cgroup_enable=memory"]
    assert put(new) == new and take(new) == text


def test_cmdline_keeps_words_that_came_later():
    put, take = bootconfig.EDITS["cmdline.txt"]
    assert take(put(LINE).replace("\n", " quiet\n")).split() == LINE.split() + ["quiet"]


def test_a_turned_round_knob_stays_turned_round():
    """software/README.md tells people to swap the two numbers if the knob turns the wrong way. Updates come later."""
    swapped = apply(ORIGINAL).replace("pin_a=17,pin_b=27", "pin_a=27,pin_b=17")
    assert apply(swapped) == swapped
    assert bootconfig.remove(swapped) == ORIGINAL
