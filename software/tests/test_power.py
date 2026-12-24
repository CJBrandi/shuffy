from shuffy.power import Mode, PowerController


def test_always_starts_the_player():
    for held in (True, False):
        pc = PowerController(start_pressed=held)
        assert pc.mode is Mode.PLAYER and pc.start_actions() == [("start_audio",)]


def test_boot_hold_does_not_power_off_until_released_once():
    pc = PowerController(start_pressed=True)
    assert pc.step(True, "long") == []
    assert pc.mode is Mode.PLAYER
    assert pc.step(False, None) == []
    assert pc.step(True, "long") == [("power_off", "button")]
    assert pc.mode is Mode.OFF


def test_click_toggles_and_double_click_skips():
    pc = PowerController(start_pressed=False)
    assert pc.step(False, "click") == [("toggle_play",)]
    assert pc.step(False, "double") == [("next",)]
    assert pc.step(False, None) == []


def test_off_mode_does_nothing_more():
    pc = PowerController(start_pressed=False)
    pc.step(True, "long")
    for gesture in ("click", "double", "long", None):
        assert pc.step(False, gesture) == []
