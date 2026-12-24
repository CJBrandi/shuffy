from shuffy import config
from shuffy.buttons import GestureDecoder


def run(dec, events):
    out = []
    for t, pressed in events:
        g = dec.update(pressed, t)
        if g:
            out.append((round(t, 3), g))
    return out


def series(start, stop, step, pressed):
    out, t = [], start
    while t <= stop + 1e-9:
        out.append((round(t, 3), pressed))
        t += step
    return out


def test_single_click_reported_after_gap():
    dec = GestureDecoder()
    out = run(dec, series(0.0, 0.1, 0.05, True) + series(0.15, 0.6, 0.05, False))
    assert [g for _, g in out] == ["click"]
    assert out[0][0] >= 0.1 + config.DOUBLE_CLICK_GAP_S - 1e-9


def test_double_click_has_no_single_click():
    dec = GestureDecoder()
    ev = (series(0.0, 0.1, 0.05, True) + series(0.15, 0.2, 0.05, False)
          + series(0.25, 0.35, 0.05, True) + series(0.4, 1.0, 0.05, False))
    assert [g for _, g in run(dec, ev)] == ["double"]


def test_two_clicks_further_apart_than_gap_are_two_clicks():
    dec = GestureDecoder()
    ev = (series(0.0, 0.1, 0.05, True) + series(0.15, 0.5, 0.05, False)
          + series(0.55, 0.65, 0.05, True) + series(0.7, 1.5, 0.05, False))
    assert [g for _, g in run(dec, ev)] == ["click", "click"]


def test_long_press_fires_once_at_two_seconds_and_no_click_after():
    dec = GestureDecoder()
    out = run(dec, series(0.0, 3.0, 0.05, True) + series(3.05, 4.0, 0.05, False))
    assert [g for _, g in out] == ["long"]
    assert abs(out[0][0] - config.LONG_PRESS_S) < 0.06


def test_long_press_released_just_before_threshold_is_a_click():
    dec = GestureDecoder()
    out = run(dec, series(0.0, 1.5, 0.05, True) + series(1.55, 2.0, 0.05, False))
    assert [g for _, g in out] == ["click"]


def test_no_events_while_idle():
    assert run(GestureDecoder(), series(0.0, 5.0, 0.05, False)) == []
