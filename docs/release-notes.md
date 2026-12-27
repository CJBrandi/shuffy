## Put it on a shuffy
Install [Raspberry Pi Imager](https://www.raspberrypi.com/software/), download **shuffy-os.rpi-imager-manifest** and double-click it. Choose Shuffy OS and your card, and write.

Or, on a Pi that runs Raspberry Pi OS Lite (64-bit, Trixie) already:

```
curl -fsSL https://raw.githubusercontent.com/CJBrandi/shuffy/main/install.sh | sudo sh
```

Both ways, step by step: [docs/install.md](https://github.com/CJBrandi/shuffy/blob/main/docs/install.md)

## Try it on a computer
The emulator needs nothing else installed.

| | |
|---|---|
| Windows | shuffy-emulator-windows.zip |
| Mac with an Apple chip | shuffy-emulator-mac-apple.zip |
| Mac with an Intel chip | shuffy-emulator-mac-intel.zip |
| Linux, PC | shuffy-emulator-linux-x64.tar.gz |
| Linux, ARM | shuffy-emulator-linux-arm64.tar.gz |

The apps are not signed, so Windows and macOS ask before the first start: [how to allow them](https://github.com/CJBrandi/shuffy/blob/main/emulator/README.md#start).

It has not run on a real shuffy yet. What is left to check: [docs/hardware-test.md](https://github.com/CJBrandi/shuffy/blob/main/docs/hardware-test.md)
