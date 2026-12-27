from shuffy.core.controls import SYSTEM, Input, KnobControls


def knob(start_pressed=False, multi=False):
    c = KnobControls(start_pressed=start_pressed, now=0.0)
    c.multi = multi
    return c


def press(c, start, seconds):
    """Press and release, polled the way the core does: at every wake-up the controls ask for."""
    c.button(True)
    out, t = c.poll(start), start
    while (t := c.next_wakeup(t)) < start + seconds:
        out += c.poll(t)
    c.button(False)
    return out + c.poll(start + seconds)


def settle(c, now):
    out = []
    while (now := c.next_wakeup(now)) is not None:
        out += c.poll(now)
    return out


def test_turns_add_up():
    c = knob()
    c.turned(2), c.turned(1), c.turned(-1)
    assert c.poll(0.0) == [Input("move", 2)]
    assert c.poll(0.1) == []


def test_turns_that_cancel_out():
    c = knob()
    c.turned(1), c.turned(-1)
    assert c.poll(0.0) == []


def names(events):
    return [e.name for e in events]


def clicks(c, n, start=1.0):
    """n quick clicks, 0.1 s down and 0.1 s up."""
    out = []
    for i in range(n):
        out += press(c, start + i * 0.2, 0.1)
    return out


def test_click_is_instant_without_multi():
    c = knob()
    assert press(c, 1.0, 0.1) == [Input("select")]
    assert names(clicks(c, 2, start=2.0)) == ["select", "select"]
    assert settle(c, 2.3) == []


def test_single_click_waits_for_a_second_one():
    c = knob(multi=True)
    assert press(c, 1.0, 0.1) == []
    assert c.poll(1.35) == []
    assert c.poll(1.41) == [Input("select")]


def test_double_and_triple_click():
    c = knob(multi=True)
    assert clicks(c, 2) == []
    assert settle(c, 1.3) == [Input("double")]
    assert clicks(c, 3, start=5.0) == [Input("triple")]     # at once: there is nothing left to wait for
    assert settle(c, 5.5) == []


def test_fourth_quick_click_starts_again():
    c = knob(multi=True)
    assert names(clicks(c, 4) + settle(c, 1.7)) == ["triple", "select"]


def test_waiting_click_is_dropped_when_its_app_goes_away():
    c = knob(multi=True)
    press(c, 1.0, 0.1)
    c.multi = False                             # what the core does when the app ends
    assert c.poll(1.15) + settle(c, 1.15) == []
    assert press(c, 2.0, 0.1) == [Input("select")]


def test_turn_does_not_overtake_a_waiting_click():
    c = knob(multi=True)
    assert press(c, 1.0, 0.1) == []
    c.turned(1), c.turned(1)
    assert c.poll(1.2) == [Input("select"), Input("move", 2)]
    assert settle(c, 1.2) == []
    assert clicks(c, 2, start=2.0) == []
    c.turned(-1)
    assert c.poll(2.35) == [Input("double"), Input("move", -1)]


def test_holds_in_order_once_each():
    c, seen = knob(), []
    c.button(True)
    for tick in range(20, 301):                 # 1.0 to 15.0 s
        seen += [(e.name, round(tick / 20 - 1.0, 2)) for e in c.poll(tick / 20)]
    c.button(False)
    assert c.poll(15.1) + settle(c, 15.1) == []
    assert [n for n, _ in seen] == ["back", "home", "power_off"]
    for (_, at), wanted in zip(seen, (0.6, 3.0, 10.0)):
        assert wanted <= at <= wanted + 0.05


def test_late_poll_gives_every_hold():
    c = knob()
    c.button(True)
    c.poll(1.0)
    assert names(c.poll(12.0)) == ["back", "home", "power_off"]


def test_click_then_hold():
    c = knob(multi=True)
    assert names(press(c, 1.0, 0.1) + press(c, 1.2, 0.8) + settle(c, 2.0)) == ["select", "back"]


def test_press_and_release_between_two_polls_still_count():
    c = knob()
    c.button(True, at=1.0), c.button(False, at=1.02)
    assert c.poll(1.05) == [Input("select")]
    c.button(True, at=2.0), c.button(False, at=2.7)
    assert c.poll(4.0) == [Input("back")]


def test_order_of_turns_and_clicks_is_kept():
    c = knob()
    c.turned(1), c.button(True), c.button(False), c.turned(2), c.turned(1)
    assert c.poll(1.0) == [Input("move", 1), Input("select"), Input("move", 3)]


def test_turning_while_pressed_is_ignored():
    c = knob()
    c.button(True)
    c.turned(3)
    out = c.poll(1.0)
    c.button(False)
    assert names(out + c.poll(1.1) + settle(c, 1.1)) == ["select"]


def test_held():
    c = knob()
    assert c.held(0.5) == 0.0
    c.button(True)
    c.poll(1.0)
    assert c.held(3.0) == 2.0
    c.button(False)
    c.poll(3.1)
    assert c.held(3.2) == 0.0


def test_start_press_is_nothing_for_any_length():
    c = knob(start_pressed=True)
    assert c.poll(5.0) + c.poll(15.0) == [] and c.held(15.0) == 0.0


def test_the_press_that_started_shuffy_is_nothing():
    c = knob(start_pressed=True)
    out = c.poll(1.0) + c.poll(5.0)
    c.button(False)
    assert out + c.poll(5.1) + settle(c, 5.1) == []
    assert press(c, 6.0, 0.1) == [Input("select")]      # and the next one counts


def test_sleeps_when_idle():
    assert knob().next_wakeup(3.0) is None


def test_wakes_while_a_press_is_open():
    c = knob()
    c.button(True)
    c.poll(1.0)
    assert c.next_wakeup(1.0) == 1.05
    c.button(False)
    c.multi = True
    c.poll(1.1)
    assert 1.1 < c.next_wakeup(1.1) <= 1.4 + 1e-9


def test_system_inputs():
    assert SYSTEM == {"home", "power_off"}


def test_turn_after_app_exit_cannot_flush_an_old_click():
    c = knob(multi=True)
    assert press(c, 1.0, 0.1) == []
    c.multi = False
    c.turned(1)
    assert c.poll(1.2) == [Input("move", 1)]
    assert c.next_wakeup(1.2) is None
