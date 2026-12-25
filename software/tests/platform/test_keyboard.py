import pytest
from test_screen import lit

from shuffy.sdk.keyboard import LETTERS, SYMBOLS, Keyboard
from shuffy.sdk.screen import Screen


def kb(start="", **options):
    return Keyboard("Name", start, **options)


def tile(k, name):
    """Turn to a tile of the row that is showing, and click."""
    row = SYMBOLS if k.symbols else LETTERS
    k.input("move", row.index(name) - k.at)
    return k.input("select")


def put(k, char):
    """Type one character the way a person does. Assumes capitals are off."""
    if k.symbols and (char == " " or char.isalnum()):
        tile(k, "abc")
    if char == " ":
        return tile(k, "space")
    if char.isalpha() and char.isupper():
        tile(k, "ABC")
        return put(k, char.lower())
    wanted = LETTERS if char.isalnum() else SYMBOLS
    if wanted is SYMBOLS and not k.symbols:
        tile(k, "#+=")
    group = next(g for g in wanted if g not in ("space", "ABC", "#+=", "Done") and char in g
                 and not (wanted is SYMBOLS and g == "abc"))
    tile(k, group)
    k.input("move", group.index(char))
    return k.input("select")


def shown(k):
    s = Screen()
    k.draw(s)
    return s.frame()


def test_type_hello():
    k = kb()
    for turn in (2, 1, -1, 1, 2, 2, 0, 2, 1, 2):     # group, letter, group, letter ...
        k.input("move", turn), k.input("select")
    assert k.text == "hello"


def test_every_ascii_character():
    for code in range(32, 127):
        k = kb()
        put(k, chr(code))
        assert k.text == chr(code)


def test_a_real_password():
    k = kb()
    for c in "Tr0ub4dor & 3_X!":
        put(k, c)
    assert k.text == "Tr0ub4dor & 3_X!" and tile(k, "Done") == "done"


def test_row_stays_on_the_group():
    k = kb()
    put(k, "h")
    k.input("select"), k.input("select")
    assert k.text == "hg"


def test_done_is_one_step_left():
    k = kb("abc")
    k.input("move", -1)
    assert k.input("select") == "done" and k.text == "abc"


def test_goes_round_with_big_steps():
    a, b = kb(), kb()
    a.input("move", len(LETTERS) * 50 + 1), b.input("move", 1)
    assert a.at == b.at == 1
    a.input("select"), b.input("select")
    a.input("move", -3 * 50 - 1), b.input("move", -1)
    a.input("select"), b.input("select")
    assert a.text == b.text == "f"


@pytest.mark.parametrize("times, text", [(0, "ab"), (1, "Ab"), (2, "AB"), (3, "ab")])
def test_capitals(times, text):
    k = kb()
    for _ in range(times):
        tile(k, "ABC")
    for letter in (0, 1):
        tile(k, "abc"), k.input("move", letter), k.input("select")
    assert k.text == text


def test_a_digit_does_not_use_up_the_capital():
    k = kb()
    tile(k, "ABC")
    put(k, "7"), put(k, "a")
    assert k.text == "7A"


def test_back_steps():
    k = kb("hi")
    k.input("select")
    assert k.input("back") is None and k.text == "hi"       # out of the group
    assert k.input("back") is None and k.text == "h"
    assert k.input("back") is None and k.text == ""
    assert k.input("back") == "cancel"


def test_back_on_symbols_deletes():
    k = kb("a")
    tile(k, "#+=")
    k.input("back")
    assert k.text == "" and k.symbols


def test_limit():
    k = kb("x" * 63)
    put(k, "a"), put(k, " ")
    assert k.text == "x" * 63
    k.input("back"), put(k, "a")
    assert k.text == "x" * 62 + "a"
    assert kb("12345", limit=3).text == "123"


def test_other_inputs_are_ignored():
    k = kb("a")
    before = shown(k)
    assert k.input("double") is None and k.input("triple") is None
    assert k.text == "a" and shown(k) == before


def test_long_text_shows_its_end():
    assert shown(kb("a" * 59 + "b")) != shown(kb("a" * 59 + "c"))


def test_spaces_at_the_end_can_be_seen():
    assert shown(kb("a")) != shown(kb("a "))


def test_every_state_draws_something_different():
    seen = set()
    for symbols, row in ((False, LETTERS), (True, SYMBOLS)):
        for name in row:
            k = kb()
            if symbols:
                tile(k, "#+=")
            k.input("move", row.index(name) - k.at)
            seen.add(shown(k))
            if len(name) > 1 and name not in ("space", "ABC", "#+=", "Done") and not (symbols and name == "abc"):
                k.input("select")
                for _ in name:
                    k.input("move", 1)
                    seen.add(shown(k))
    symbol_characters = 32
    assert len(seen) == len(LETTERS) + len(SYMBOLS) + 36 + symbol_characters


def test_capitals_are_shown():
    states = set()
    for times in range(3):
        k = kb()
        for _ in range(times):
            tile(k, "ABC")
        states.add(shown(k))
    assert len(states) == 3
