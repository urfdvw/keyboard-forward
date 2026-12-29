import time
import usb_cdc
from adafruit_ble import BLERadio
from adafruit_ble.advertising.standard import ProvideServicesAdvertisement
from adafruit_ble.services.standard.hid import HIDService
from adafruit_hid.keyboard import Keyboard
from adafruit_hid.mouse import Mouse

# Payload size per command; -1 = length-prefixed (next byte is the payload length)
CMD_SIZES = {0x01: 0, 0x02: 3, 0x03: 2, 0x04: 2, 0x05: 0, 0x06: 1, 0x07: -1}
DEFAULT_NAME = "ForwardHID"
NAME_MAX = 26  # default scan response = name (2 + n) + tx_power (3) <= 31 bytes

ble = BLERadio()
ble.name = DEFAULT_NAME
hid = HIDService()
advertisement = ProvideServicesAdvertisement(hid)
keyboard = Keyboard(hid.devices)  # finds the correct HID device automatically
mouse = Mouse(hid.devices)  # relative mouse from the same built-in descriptor

serial = usb_cdc.data
state = "IDLE"
_conn_time = 0
_current_mod = 0  # tracks modifier byte in sync with keyboard.report[0]
_current_buttons = 0  # tracks mouse button bitmask

_buf = bytearray(32)
_buf_len = 0
_pending_cmd = None
_pending_need = 0  # -1 while waiting for the length byte of a length-prefixed command
_skip = 0  # bytes still to discard from an oversized length-prefixed payload


def _consume(n):
    global _buf_len
    _buf[0 : _buf_len - n] = _buf[n:_buf_len]
    _buf_len -= n


def poll_serial(serial, dispatch):
    global _buf_len, _pending_cmd, _pending_need, _skip

    available = serial.in_waiting
    if available:
        chunk = serial.read(min(available, len(_buf) - _buf_len))
        n = len(chunk)
        _buf[_buf_len : _buf_len + n] = chunk
        _buf_len += n

    while True:
        if _skip:
            n = min(_skip, _buf_len)
            _consume(n)
            _skip -= n
            if _skip:
                break
            continue

        if _pending_cmd is None:
            if _buf_len < 1:
                break
            cmd = _buf[0]
            _consume(1)
            if cmd not in CMD_SIZES:
                continue
            _pending_cmd = cmd
            _pending_need = CMD_SIZES[cmd]

        if _pending_need < 0:
            if _buf_len < 1:
                break
            n = _buf[0]
            _consume(1)
            if n > len(_buf):  # can never fit: drop it instead of stalling
                print("PAYLOAD TOO LONG cmd=%02x len=%d" % (_pending_cmd, n))
                _skip = n
                _pending_cmd = None
                _pending_need = 0
                continue
            _pending_need = n

        if _buf_len < _pending_need:
            break

        payload = bytes(_buf[:_pending_need])
        _consume(_pending_need)
        cmd = _pending_cmd
        _pending_cmd = None
        _pending_need = 0
        dispatch[cmd](payload)


def send_status(msg):
    try:
        serial.write((msg + "\n").encode())
    except Exception:
        pass


def _apply_mod(new_mod):
    # Sync modifier keys: host sends full current modifier bitmask.
    # Bit i maps to keycode 0xE0+i (L-Ctrl, L-Shift, L-Alt, L-GUI, R-Ctrl, R-Shift, R-Alt, R-GUI).
    global _current_mod
    diff = _current_mod ^ new_mod
    for i in range(8):
        bit = 1 << i
        if diff & bit:
            try:
                if new_mod & bit:
                    keyboard.press(0xE0 + i)
                else:
                    keyboard.release(0xE0 + i)
            except Exception as e:
                print("MOD ERR", e)
    _current_mod = new_mod


def cmd_advertise():
    global state
    if state not in ("CONN", "WAIT", "ADV"):
        ble.start_advertising(advertisement)
        state = "ADV"
        send_status("ADV")


def cmd_key_down(payload):
    print("KEY_DOWN state=%s mod=%02x kc=%02x" % (state, payload[0], payload[1]))
    if state == "CONN":
        _apply_mod(payload[0])
        if payload[1]:
            try:
                keyboard.press(payload[1])
                print("press ok")
            except Exception as e:
                print("KBD ERR", e)


def cmd_key_up(payload):
    print("KEY_UP state=%s mod=%02x kc=%02x" % (state, payload[0], payload[1]))
    if state == "CONN":
        if payload[1]:
            try:
                keyboard.release(payload[1])
            except Exception as e:
                print("KBD ERR", e)
        _apply_mod(payload[0])


def cmd_release_all(_payload):
    global _current_mod
    if state == "CONN":
        keyboard.release_all()
        _current_mod = 0


def _s8(b):
    return b - 256 if b > 127 else b


def cmd_mouse_move(payload):
    # payload: dx, dy, wheel as signed int8
    if state == "CONN":
        try:
            mouse.move(_s8(payload[0]), _s8(payload[1]), _s8(payload[2]))
        except Exception as e:
            print("MOUSE ERR", e)


def cmd_mouse_buttons(payload):
    # payload: full button bitmask (bit0=left, bit1=right, bit2=middle, bit3=back, bit4=forward)
    global _current_buttons
    new = payload[0] & 0x1F
    print("MOUSE_BUTTONS state=%s btn=%02x" % (state, new))
    if state != "CONN":
        return
    try:
        released = _current_buttons & ~new
        pressed = new & ~_current_buttons
        if released:
            mouse.release(released)
        if pressed:
            mouse.press(pressed)
    except Exception as e:
        print("MOUSE ERR", e)
    _current_buttons = new


def cmd_set_name(payload):
    # payload: UTF-8 name, 1..NAME_MAX bytes. Applies to the next advertisement;
    # if already advertising, restart so scanners see the new name.
    try:
        name = payload.decode("utf-8")
    except Exception:
        print("NAME ERR bad utf-8")
        return
    if not name or len(payload) > NAME_MAX:
        print("NAME ERR length", len(payload))
        return
    print("SET_NAME", name)
    try:
        ble.name = name
        if state == "ADV":
            ble.stop_advertising()
            ble.start_advertising(advertisement)
    except Exception as e:
        print("NAME ERR", e)


DISPATCH = {
    0x01: lambda p: cmd_advertise(),
    0x02: cmd_mouse_move,
    0x03: cmd_key_down,
    0x04: cmd_key_up,
    0x05: cmd_release_all,
    0x06: cmd_mouse_buttons,
    0x07: cmd_set_name,
}


def poll_ble():
    global state, _conn_time, _current_mod, _current_buttons
    if state == "ADV" and ble.connected:
        _conn_time = time.monotonic()
        state = "WAIT"
        try:
            name = ble._connections[0]._connection._remote_name or "Unknown"
        except Exception:
            name = "Unknown"
        send_status("CONN:" + name)
    elif state == "WAIT" and time.monotonic() - _conn_time >= 2.0:
        state = "CONN"
        print("entered CONN state")
    elif state in ("CONN", "WAIT") and not ble.connected:
        state = "IDLE"
        _current_mod = 0
        _current_buttons = 0
        try:
            keyboard.release_all()
            mouse.release_all()
        except Exception:
            pass
        send_status("DISC")


send_status("IDLE")

while True:
    poll_serial(serial, DISPATCH)
    poll_ble()
