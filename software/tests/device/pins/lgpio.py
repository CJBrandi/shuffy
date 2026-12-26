"""Takes the place of lgpio on a computer without pins. The button is the file /run/shuffy-test/button ("1": pressed)."""

from pathlib import Path

SET_PULL_NONE = 128
BUTTON = Path("/run/shuffy-test/button")


def gpiochip_open(chip):
    return 1


def gpio_claim_input(handle, pin, flags=0):
    assert pin != 24, "the latch is not ours"


def gpio_claim_output(handle, pin, level=0):
    assert pin != 24, "the latch is not ours"


def gpio_read(handle, pin):
    try:
        return int(BUTTON.read_text() or 0)
    except (OSError, ValueError):
        return 0


def gpio_write(handle, pin, level):
    pass
