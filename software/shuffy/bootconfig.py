"""Edit /boot/firmware/config.txt between marker lines. Idempotent.

apply(text) returns the new file text: any old shuffy block is removed and a
fresh one is appended at the end (with the old line for the knob), starting with [all] so the lines are not
inside a conditional filter from earlier in the file. Running it twice gives
the same text.

Lines checked against the Raspberry Pi config.txt docs (gpio=<pins>=<attrs>,
dtparam=, dtoverlay=) and the overlays README (rotary-encoder: pin_a, pin_b,
relative_axis; hifiberry-dac: no params).
"""

import os
import sys
import tempfile

BEGIN = "# >>> shuffy begin (managed by install.sh) >>>"
END = "# <<< shuffy end <<<"

BLOCK = [
    "[all]",
    "dtparam=spi=on",                    # display
    "dtparam=audio=off",                 # no onboard audio, the I2S DAC is the only card
    "dtoverlay=hifiberry-dac",           # the kernel's driver for the PCM5102A on our DAC board; takes 32-bit samples
    "dtoverlay=rotary-encoder,pin_a=17,pin_b=27,relative_axis=1",
    "dtparam=watchdog=on",               # BCM2835 hardware watchdog
    "gpio=17,27=ip,pu",                  # encoder A/B: input with the Pi's pull-ups
    # GPIO23 (BTN_SENSE) needs no setting: R2 10k and R3 pull it firmly, see DESIGN.md
    "gpio=24=op,dh",                     # LATCH: stay on
]


KNOB = "dtoverlay=rotary-encoder,"


def block_text(knob: str = "") -> str:
    return "\n".join([BEGIN] + [knob if knob and line.startswith(KNOB) else line for line in BLOCK] + [END]) + "\n"


def apply(text: str) -> str:
    lines, knob = text.splitlines(), ""
    begins = [i for i, l in enumerate(lines) if l.strip() == BEGIN]
    ends = [i for i, l in enumerate(lines) if l.strip() == END]
    if len(begins) != len(ends) or len(begins) > 1:
        raise ValueError("config.txt has unmatched or repeated shuffy markers; fix by hand")
    if begins:
        b, e = begins[0], ends[0]
        if e < b:
            raise ValueError("shuffy end marker before begin marker")
        # the one line people change, if their knob turns the wrong way
        knob = next((line for line in lines[b:e] if line.startswith(KNOB)), "")
        lines = lines[:b] + lines[e + 1:]
    while lines and lines[-1].strip() == "":
        lines.pop()
    out = "\n".join(lines)
    if out:
        out += "\n"
    return out + block_text(knob)


def remove(text: str) -> str:
    """Takes the block out again. Lines that somebody added after it stay."""
    begin, end = text.find(BEGIN + "\n"), text.find(END + "\n")
    if begin < 0 or end < begin:
        return text
    return text[:begin] + text[end + len(END) + 1:]


MEMORY = "cgroup_enable=memory"      # the Zero 2 W starts with the opposite; apps have a limit


def apply_cmdline(text: str) -> str:
    """cmdline.txt is one line. Linux reads it at the start."""
    if MEMORY in text.split():
        return text
    line = text.removesuffix("\n")
    return f"{line} {MEMORY}{text[len(line):]}"


def remove_cmdline(text: str) -> str:
    return text.replace(f" {MEMORY}", "", 1)


# what system_setup.py may do to a file that is not ours: (put our part in, take it out)
EDITS = {"config.txt": (apply, remove), "cmdline.txt": (apply_cmdline, remove_cmdline)}


def apply_file(path: str) -> bool:
    """Rewrite the file atomically if it changes. Returns True if it changed."""
    with open(path, "r", encoding="utf-8") as f:
        old = f.read()
    new = apply(old)
    if new == old:
        return False
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".config.txt.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(new)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return True


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: python3 -m shuffy.bootconfig /boot/firmware/config.txt", file=sys.stderr)
        sys.exit(2)
    changed = apply_file(sys.argv[1])
    print("config.txt updated" if changed else "config.txt already up to date")
