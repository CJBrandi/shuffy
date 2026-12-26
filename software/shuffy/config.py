"""Pins and tunables for shuffy.

Pins and addresses come from docs/DESIGN.md (the source of truth).
"""

INSTALL_DIR = "/opt/shuffy"
MUSIC_DIR = "/srv/music"   # mode 0755, owned by the login user; ~/Music links here
SHARED_DIR = "/srv/shuffy"  # the shared folder of apps; its music/ is a link to MUSIC_DIR
FILES_GROUP = "shuffy-files"  # may change the shared folder. Not "shuffy", which may use the shuffy command

# BCM GPIO numbers
GPIO_ENC_A = 17        # rotary encoder, read by the kernel overlay
GPIO_ENC_B = 27        # rotary encoder, read by the kernel overlay
GPIO_BTN_SENSE = 23    # encoder push switch, high = pressed
GPIO_OLED_RES = 22     # display reset, low = reset
GPIO_OLED_DC = 25      # display: low = command, high = data
GPIO_LATCH = 24        # high = stay on; low = power cut after shutdown

# Timing
TICK_S = 0.05
LONG_PRESS_S = 2.0
DOUBLE_CLICK_GAP_S = 0.35

# Volume. The DAC has no volume of its own, so MPD does it (its scale is logarithmic).
VOLUME_LIMIT = 75           # MPD volume behind "100 %" on the screen: 9 dB below full. Raise it (at most 100) only if quiet headphones need it
VOLUME_START = 30           # percent, used at power-on
VOLUME_STEP = 2             # percent per encoder detent

# Display on SPI0 (GPIO11 clock, GPIO10 data, GPIO8 chip select)
SPI_PORT, SPI_DEVICE = 0, 0
OLED_DRIVER = "sh1106"      # or "ssd1306"
OLED_ROTATE = 2             # 2 = pins at the bottom of the picture, as on board rev 0.6; 0 = pins at the top

# MPD (local, TCP; bind_to_address is set to 127.0.0.1 in etc/mpd.conf.shuffy)
MPD_HOST = "127.0.0.1"
MPD_PORT = 6600
