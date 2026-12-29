# CLAUDE.md — keyboard-forward Technical Reference

## What This Project Does

Current repo state: BLE keyboard + relative mouse forwarder.

- The Xiao nrf52840 receives keyboard and mouse commands over USB serial.
- It replays them as a BLE keyboard and relative mouse to the paired target device.
- The host UI is a single `index.html` file using Web Serial; mouse input uses the Pointer Lock API.

## File Map

| File | Role |
|------|------|
| `firmware/boot.py` | enables `usb_cdc` console and data ports |
| `firmware/code.py` | BLE keyboard/mouse bridge and serial command loop |
| `index.html` | serial host UI for keyboard capture, mouse capture and send-text |
| `README.md` | user-facing setup and usage |
| `design.md` | full design / protocol spec |

## Serial Protocol Quick Reference

### Host → Device

```text
0x01              ADVERTISE         (1 byte total)
0x02 X Y W        MOUSE_MOVE        (4 bytes: dx, dy, wheel as signed int8)
0x03 M K          KEY_DOWN          (3 bytes: modifier, keycode)
0x04 M K          KEY_UP            (3 bytes: modifier, keycode)
0x05              KEY_RELEASE_ALL   (1 byte, keyboard only)
0x06 B            MOUSE_BUTTONS     (2 bytes: full button bitmask)
0x07 L NAME[L]    SET_NAME          (2+L bytes: UTF-8 BLE name, 1..26 bytes)
```

```python
CMD_SIZES = {0x01: 0, 0x02: 3, 0x03: 2, 0x04: 2, 0x05: 0, 0x06: 1, 0x07: -1}  # -1 = length-prefixed
```

`NAME_MAX = 26` because `BLERadio.start_advertising()` puts the complete name (2 + n bytes) and tx_power (3 bytes) in a 31-byte scan response. Keep it in sync with `NAME_MAX_BYTES` in `index.html`.

Mouse button bits: `bit0=left bit1=right bit2=middle bit3=back bit4=forward`.

### Device → Host

```text
IDLE\n
ADV\n
CONN:<name>\n
DISC\n
```

## BLE HID Notes

- `HIDService()` uses Adafruit's built-in HID descriptor.
- `Keyboard(hid.devices)` finds the keyboard device automatically.
- `Mouse(hid.devices)` finds the relative mouse device in the same descriptor.
- `_apply_mod()` keeps modifier key state synchronized from the host's modifier bitmask.

Modifier bit layout:

```text
bit0=L-Ctrl  bit1=L-Shift  bit2=L-Alt  bit3=L-GUI
bit4=R-Ctrl  bit5=R-Shift  bit6=R-Alt  bit7=R-GUI
```

Modifier bit `i` maps to HID keycode `0xE0 + i`.

## Key Pieces in `firmware/code.py`

- `poll_serial(serial, dispatch)` handles fragmented reads, fixed-length packets, and length-prefixed packets (`-1` in `CMD_SIZES`); a payload longer than the 32-byte buffer is discarded via `_skip`.
- `_apply_mod(new_mod)` diffs the previous and current modifier bitmasks and presses or releases modifier keys.
- `cmd_key_down(payload)` applies modifiers first, then presses the non-modifier key if present.
- `cmd_key_up(payload)` releases the non-modifier key first, then applies the new modifier mask.
- `cmd_release_all()` calls `keyboard.release_all()` and clears `_current_mod`.
- `cmd_mouse_move(payload)` calls `mouse.move(dx, dy, wheel)` with signed bytes.
- `cmd_mouse_buttons(payload)` diffs against `_current_buttons` and presses / releases changed buttons.
- `cmd_set_name(payload)` sets `ble.name`; if currently advertising it restarts advertising so the new name is visible. Boot default is `DEFAULT_NAME = "ForwardHID"`.
- `poll_ble()` transitions `IDLE -> ADV -> WAIT -> CONN` and resets keyboard and mouse state on disconnect.

## Host UI Notes

The current `index.html` supports two keyboard paths and one mouse path, plus a BLE name field:

1. Live capture
   - global document-level `keydown` / `keyup`
   - enabled by `Start Capture`
   - disabled by `Stop Capture`, disconnect, or before send-text begins
2. Send text
   - textarea-driven
   - ASCII-only using a US QWERTY `ASCII_MAP`
   - sends down/up pairs with small delays for reliability
3. Mouse capture
   - `Start Mouse Capture` calls `requestPointerLock()` on `#main` (tries `unadjustedMovement` first)
   - `movementX/Y` × speed slider are accumulated and flushed every 15 ms as `MOUSE_MOVE`
   - wheel `deltaY` is converted at 50 px per step, sign inverted (HID +wheel = up)
   - button changes flush pending movement first, then send the full `MOUSE_BUTTONS` mask
   - Esc (browser-reserved) exits pointer lock; unlock sends `MOUSE_BUTTONS 0`
4. BLE name
   - `Pair BLE` sends `SET_NAME` then `ADVERTISE`; empty input sends `ForwardHID`
   - typed names are saved most-recent-first in `localStorage["keyboard-forward.bleNames"]` (max 10)
   - saved names render as chips: click to use, `×` to forget that one name

## Debug Output

The firmware prints debug messages to the console serial port, including:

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

These are not sent over the data serial port used by the web app.

## Known Caveats

- Mouse is relative only (no absolute positioning); there is no horizontal scroll.
- Esc always releases pointer lock; if keyboard capture is on it may also be forwarded.
- The device does not persist the BLE name; it boots as `ForwardHID` and the UI resends the name on every `Pair BLE`. Targets that already bonded may keep showing the old cached name.
- Web Serial requires Chrome / Edge / another Chromium browser.
- The UI and ASCII map assume US QWERTY layout.
- Some browser / OS shortcuts may bypass the page.
- Remote name lookup may return `Unknown` because it uses a private BLE connection field.
