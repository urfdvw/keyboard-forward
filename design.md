# keyboard-forward — Design Specification

## Overview

The current implementation is a BLE keyboard bridge built around a Xiao nrf52840 running CircuitPython 10.2.

- The browser app connects to the Xiao over Web Serial.
- The browser can capture live keyboard events, capture relative mouse input via Pointer Lock, or send ASCII text from a textarea.
- The firmware converts those serial commands into BLE keyboard and relative mouse reports for a paired target device.

```text
Host computer
  ├── Browser (index.html)
  │     ├── Global keyboard capture
  │     ├── Pointer-lock mouse capture
  │     ├── ASCII text sender
  │     └── Web Serial → USB CDC data port
  └── USB cable
         ↕ binary serial protocol
Xiao nrf52840 (CircuitPython)
  ├── usb_cdc.data  ← receives commands
  ├── BLERadio + HIDService → BLE advertising / pairing
  └── BLE HID keyboard + mouse reports
         ↕ Bluetooth
Target device (Android / iPad / PC / etc.)
```

## Hardware / Runtime

- MCU: Seeed Xiao nrf52840
- Firmware runtime: CircuitPython 10.2
- Browser requirement: Chromium-based browser with Web Serial support

Libraries used on the device:

- `adafruit_ble`
- `adafruit_hid`
- `usb_cdc`

## Firmware Architecture

The firmware uses:

- `HIDService()` with Adafruit's built-in HID descriptor
- `Keyboard(hid.devices)` from `adafruit_hid.keyboard`
- `Mouse(hid.devices)` from `adafruit_hid.mouse` (relative mouse, part of the built-in descriptor)
- a compact binary serial protocol over `usb_cdc.data`
- a small BLE connection state machine with an extra `WAIT` phase before entering `CONN`

Important implementation detail:

- the firmware does not manually build an 8-byte keyboard report anymore
- instead, it drives `Keyboard.press()`, `Keyboard.release()`, and `Keyboard.release_all()`
- modifier bits are synchronized separately by `_apply_mod()`
- mouse movement uses `Mouse.move()`; button state is synchronized from a full bitmask with `Mouse.press()` / `Mouse.release()`

## Serial Protocol

### Transport

- Port: `usb_cdc.data`
- Baud rate used by host: `115200`
- Host to device: fixed-length binary packets
- Device to host: newline-delimited ASCII status messages

### Host → Device Commands

Each packet starts with a 1-byte command code.

| Code | Name | Total bytes | Payload |
|------|------|-------------|---------|
| `0x01` | `ADVERTISE` | 1 | none |
| `0x02` | `MOUSE_MOVE` | 4 | `dx(int8) dy(int8) wheel(int8)` |
| `0x03` | `KEY_DOWN` | 3 | `modifier(1) keycode(1)` |
| `0x04` | `KEY_UP` | 3 | `modifier(1) keycode(1)` |
| `0x05` | `KEY_RELEASE_ALL` | 1 | none (keyboard only) |
| `0x06` | `MOUSE_BUTTONS` | 2 | `buttons(1)` full bitmask |
| `0x07` | `SET_NAME` | 2 + L | `length(1) name(L)` UTF-8, `1 ≤ L ≤ 26` |

Current firmware command table (`-1` = length-prefixed: the byte after the command code is the payload length):

```python
CMD_SIZES = {0x01: 0, 0x02: 3, 0x03: 2, 0x04: 2, 0x05: 0, 0x06: 1, 0x07: -1}
```

### Set Name

`SET_NAME` changes `ble.name`, which is used for the complete-name field of the scan response and the GAP Device Name.

- Limit: 26 UTF-8 bytes. `BLERadio.start_advertising()` builds a default scan response with the complete name (2 + n bytes) and tx_power (3 bytes), and a legacy scan response is 31 bytes.
- Empty, over-long or invalid UTF-8 names are ignored (logged as `NAME ERR`).
- If the device is in `ADV`, advertising is restarted so scanners see the new name immediately. Otherwise the name takes effect on the next `ADVERTISE`.
- The name is not stored on the device. After a reset it is `ForwardHID` again.
- If the length byte is larger than the 32-byte receive buffer, the parser discards that many bytes instead of stalling.

### Mouse Payloads

`MOUSE_MOVE` values are two's-complement signed bytes in `-127..127`. Positive `dx` is right, positive `dy` is down, positive `wheel` scrolls up. Larger host movements are split into several packets.

`MOUSE_BUTTONS` carries the complete current button state; the firmware diffs it against the previous state:

```text
bit0 = Left
bit1 = Right
bit2 = Middle
bit3 = Back
bit4 = Forward
```

### Modifier Byte Layout

The browser sends the full current modifier bitmask.

```text
bit0 = Left Ctrl
bit1 = Left Shift
bit2 = Left Alt
bit3 = Left GUI
bit4 = Right Ctrl
bit5 = Right Shift
bit6 = Right Alt
bit7 = Right GUI
```

The firmware maps bit `i` to HID keycode `0xE0 + i`.

### Device → Host Status Lines

| Line | Meaning |
|------|---------|
| `IDLE\n` | initial state after boot |
| `ADV\n` | BLE advertising has started |
| `CONN:<name>\n` | BLE connected; remote name if available |
| `DISC\n` | BLE disconnected |

### Debug Logging

The firmware also prints debug output to the console / REPL serial port, including:

- `KEY_DOWN state=... mod=.. kc=..`
- `KEY_UP state=... mod=.. kc=..`
- `press ok`
- `entered CONN state`
- `KBD ERR ...`
- `MOD ERR ...`
- `MOUSE_BUTTONS state=... btn=..`
- `MOUSE ERR ...`
- `SET_NAME <name>` / `NAME ERR ...`
- `PAYLOAD TOO LONG cmd=.. len=..`

Mouse moves are not logged, to keep the console quiet.

## BLE State Machine

```text
IDLE ──[ADVERTISE]──► ADV ──[ble.connected]──► WAIT ──[2s delay]──► CONN
   ▲                                                           │
   └──────────────────────────────[disconnect]─────────────────┘
```

Behavior by state:

- `IDLE`: not advertising, not forwarding input
- `ADV`: advertising and waiting for pairing / connection
- `WAIT`: BLE connected, but firmware delays 2 seconds before sending HID input
- `CONN`: keyboard and mouse commands are forwarded

On disconnect:

- the state returns to `IDLE`
- `_current_mod` and `_current_buttons` are reset to `0`
- `keyboard.release_all()` and `mouse.release_all()` are called
- `DISC` is sent to the host

## Host Application (`index.html`)

### UI

The current UI has four functional areas:

1. Connection
   - `Connect Serial`
   - `BLE name` text field with a byte counter (`n/26 bytes`) and saved-name chips
   - `Pair BLE`
   - connection status badge
2. Keyboard
   - `Start Capture` / `Stop Capture`
3. Mouse
   - `Start Mouse Capture` (Esc to stop)
   - speed slider (0.25× – 4×)
4. Send Text
   - textarea for ASCII text
   - `Send` button

The main panel shows animated indicators for:

- live keyboard capture
- mouse capture
- text send in progress

### Keyboard Capture Flow

The browser listens at `document` level, not inside a mirror div.

Capture rules:

- capture only runs when `capturing === true`
- `keydown` / `keyup` call `preventDefault()`
- events originating from `TEXTAREA` or `INPUT` elements are ignored
- modifier state is tracked in `currentMod`

Key handling order:

1. If `e.code` is in `MOD_MAP`, update `currentMod` and send modifier-only packet.
2. Otherwise, if `e.code` is in `KEY_MAP`, send the HID keycode with the current modifier byte.

Stopping capture calls:

```javascript
sendReleaseAll();
```

### BLE Name Flow

1. The `BLE name` field is prefilled with the most recently used saved name (empty → placeholder `ForwardHID`).
2. The counter shows the UTF-8 byte length; over 26 bytes the field turns red and `Pair BLE` is disabled.
3. `Pair BLE` (or Enter in the field) sends `SET_NAME` with the trimmed name (or `ForwardHID` if empty), then `ADVERTISE`.
4. A non-empty name is moved to the front of the saved list in `localStorage["keyboard-forward.bleNames"]`, capped at 10 names.
5. Saved names are shown as chips. Clicking a chip fills the field; its `×` button removes only that name from storage.

### Mouse Capture Flow

Mouse capture uses the Pointer Lock API on the `#main` panel.

1. `Start Mouse Capture` calls `requestPointerLock({ unadjustedMovement: true })`, falling back to plain `requestPointerLock()` if raw input is unsupported.
2. While locked, `mousemove` adds `movementX/Y × speed` to fractional accumulators.
3. A 15 ms timer flushes the whole-unit part of the accumulators as one or more `MOUSE_MOVE` packets (about 66 Hz, to avoid flooding the BLE link).
4. `wheel` events add `deltaY` (lines / pages converted to pixels) to a wheel accumulator; every 50 px becomes one HID wheel step, sign inverted.
5. `mousedown` / `mouseup` map `MouseEvent.button` to HID bits, flush pending movement first, then send the new `MOUSE_BUTTONS` mask. Unchanged masks are not resent, so the mouseup of the click that started capture is ignored.
6. `contextmenu` and `auxclick` are suppressed while locked.

Leaving pointer lock (Esc, BLE disconnect or serial disconnect) flushes remaining movement and sends `MOUSE_BUTTONS 0` if any button was held.

### Send Text Flow

The browser supports a US QWERTY ASCII map:

- lowercase and uppercase letters
- digits
- whitespace
- common punctuation
- shifted punctuation

Send behavior:

1. Stop live capture if it is active.
2. Iterate through each character in the textarea.
3. Skip bare `\r`.
4. Skip unsupported characters.
5. Send key down.
6. Wait 30 ms.
7. Send key up with `modifier = 0x00`.
8. Wait 20 ms.

This path is intentionally simple and favors reliability over throughput.

### Key Maps

The browser contains:

- `MOD_MAP`: `event.code` → modifier bitmask
- `KEY_MAP`: `event.code` → USB HID keycode
- `ASCII_MAP`: printable ASCII character → `[keycode, modifier]`

These mappings assume a US QWERTY layout on the target device.

## Known Limitations

- Mouse is relative only; there is no absolute positioning and no horizontal scroll.
- Esc is reserved by the browser to exit pointer lock; with keyboard capture on it may also reach the target.
- The BLE name is not persisted on the device, and targets that already bonded may display a cached old name.
- Some browser or OS shortcuts may never reach the page.
- `ASCII_MAP` is ASCII-only and skips unsupported characters.
- Remote device name lookup uses a private `adafruit_ble` connection field and may return `Unknown`.

## File Structure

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
