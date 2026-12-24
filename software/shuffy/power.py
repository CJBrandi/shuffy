"""Power state machine. Pure logic: button events in, actions out. No I/O.

Only the knob can start the Pi, on battery and on the charger alike, and the
charger board charges the battery by itself. So there are just two modes:
  PLAYER    from the start. Long press powers off, with or without a charger.
  OFF       power-off requested. Nothing else happens.

Actions (tuples) the app carries out:
  ("start_audio",)           bring up the DAC and MPD
  ("toggle_play",)           click
  ("next",)                  double click
  ("power_off", reason)      show the message, shut Linux down
"""

import enum


class Mode(enum.Enum):
    PLAYER = "player"
    OFF = "off"


class PowerController:
    def __init__(self, start_pressed: bool):
        self.mode = Mode.PLAYER
        # Gestures are ignored until the button has been released once, so the
        # hold that started us cannot power us off.
        self.armed = not start_pressed

    def start_actions(self) -> list:
        return [("start_audio",)]

    def step(self, pressed: bool, gesture: str | None) -> list:
        """gesture: "click", "double", "long" or None"""
        if self.mode is Mode.OFF:
            return []
        if not self.armed:
            self.armed = not pressed
            if pressed:
                return []
        if gesture == "long":
            self.mode = Mode.OFF
            return [("power_off", "button")]
        if gesture == "click":
            return [("toggle_play",)]
        if gesture == "double":
            return [("next",)]
        return []
