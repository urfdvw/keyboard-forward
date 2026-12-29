# keyboard-forward

Forward your computer's keyboard and mouse to a Bluetooth device using a BLE microcontroller as a HID bridge.

## How It Works

1. The BLE microcontroller connects to your computer over USB and exposes a Web Serial data port.
2. `index.html` connects to that serial port and either:
  - captures your keyboard globally while capture mode is enabled,
  - captures your mouse (relative movement, clicks, wheel) using pointer lock, or
  - sends text from the textarea as a stream of HID key presses.
3. The CircuitPython firmware receives binary key and mouse commands over `usb_cdc.data`.
4. The microcontroller replays those commands as a BLE keyboard and mouse to the paired target device.

## Requirements

### Hardware

- BLE microcontroller
  - tested with Seeed Xiao nrf52840 
- USB-C cable

### Software

- CircuitPython 10
- CircuitPython libraries on the device:
  - `adafruit_ble`
  - `adafruit_hid`
- A Chromium-based browser such as Chrome, Edge, or Brave

## Setup

### 1. Flash the firmware

Copy both files from `firmware/` to the root of the `CIRCUITPY` drive:

```text
CIRCUITPY/
├── boot.py
└── code.py
```

After copying, the board reboots. Your computer should show two USB serial ports:

- the console / REPL port
- the data port used by the web app

### 2. Open the web app

Open https://urfdvw.github.io/keyboard-forward/ in Chrome or Edge.

Or open index.html as a web page file in in Chrome or Edge.

### 3. Connect serial

Click `Connect Serial` and choose the CircuitPython's data serial port. The status badge should show `Idle`.

### 4. Pair BLE

1. Optionally type a Bluetooth name in `BLE name` (up to 26 UTF-8 bytes; empty = `ForwardHID`).
2. Put the target device in Bluetooth scan / pairing mode.
3. Click `Pair BLE` (or press Enter in the name field).
4. Pair with that name on the target device.
5. Wait for the web app status to change to `Connected: <device name>`.

Names you use are remembered in the browser and shown as chips under the field: click one to reuse it, or click its `×` to forget just that name. The device itself does not store the name; it boots as `ForwardHID` and the web app sends your name each time you click `Pair BLE`.

## Usage

### Live Keyboard Capture

1. Click `Start Capture`.
2. Type normally on your computer keyboard.
3. Keystrokes are forwarded to the paired BLE target until you click `Stop Capture`.

While capture is on:

- the page installs global `keydown` and `keyup` listeners
- browser defaults are prevented for captured keys
- modifier state is tracked and sent as a full modifier bitmask
- typing inside the send-text textarea is ignored so you can still edit it locally

Stopping capture sends `KEY_RELEASE_ALL` so held keys are released on the target device.

### Mouse Capture

1. Click `Start Mouse Capture`. The browser hides and locks your pointer.
2. Move, click and scroll normally; relative movement, left / right / middle / back / forward buttons and the vertical wheel are forwarded.
3. Press `Esc` to release the pointer and stop mouse capture.

- Adjust the `Speed` slider to scale movement (0.25× – 4×).
- Keyboard capture and mouse capture can run at the same time.
- Any held mouse button is released when capture stops.

### Send Text

Paste or type ASCII text into the textarea and click `Send`.

- text is sent one character at a time using a US QWERTY ASCII map
- unsupported characters are skipped
- `\n` is sent as Enter
- live capture is automatically stopped before text send begins

## Notes

- The mouse is relative only; horizontal scrolling is not forwarded.
- `Esc` is reserved by the browser to exit pointer lock. If keyboard capture is also on, the target may receive `Esc` too.
- The key mapping assumes a US QWERTY keyboard layout on the target device.
- Some browser or OS shortcuts may still be intercepted before the page sees them.
- The firmware prints debug logs such as `KEY_DOWN`, `KEY_UP`, and `entered CONN state` to the console serial port.

## Troubleshooting

| Problem | Solution |
|---------|----------|
| Keyboard does not type on target | Confirm BLE status is `Connected`, then stop and restart capture |
| `Connect Serial` does nothing | Use Chrome or Edge and serve over `http://localhost` |
| Only one serial port appears | Make sure `boot.py` is present in the `CIRCUITPY` root |
| Pairing seems stale | Forget the device (`ForwardHID` or your custom name) on the target and pair again |
| Target still shows the old name | Some targets cache the name of a bonded device; forget it on the target and pair again |
| Typed characters are wrong | Set the target device keyboard layout to US English |
| Mouse does not move on target | Make sure the new `code.py` is on the device, re-pair if the target cached an old descriptor, then restart mouse capture |
| Mouse is too fast / slow | Change the `Speed` slider, or the pointer speed setting on the target |
| `Start Mouse Capture` does nothing right after `Esc` | Chrome blocks re-locking for about a second; wait and click again |

## Project Structure

```text
keyboard-forward/
├── README.md
├── CLAUDE.md
├── design.md
├── index.html
└── firmware/
    ├── boot.py
    └── code.py
```
