"""読み取り専用 1000Hz コントローラー入力リーダー（アケコン・レバーレス・ゲームパッド / XInput / DirectInput HID 対応）。

・仮想ドライバ（ViGEmBus / HidHide）は一切使用しない完全読み取り専用実装。
・Windows 標準 DLL（xinput1_4.dll / winmm.dll）を ctypes で直接呼び出すため追加パッケージ不要。
・timeBeginPeriod(1) + time.perf_counter() により 1ms 精度（約 1000Hz）で入力変化を計測する。
"""
import ctypes
from ctypes import wintypes
import threading
import time

from sc_i18n import get_btn_names, tr

# --- 方向ビット ---
DIR_NONE = 0
DIR_UP = 1 << 0
DIR_DOWN = 1 << 1
DIR_LEFT = 1 << 2
DIR_RIGHT = 1 << 3

# --- ボタンビット（スト6 8ボタン＋オプション） ---
BTN_NONE = 0
BTN_X = 1 << 0       # □ / 弱P
BTN_Y = 1 << 1       # △ / 中P
BTN_RB = 1 << 2      # R1 / 強P
BTN_LB = 1 << 3      # L1
BTN_A = 1 << 4       # × / 弱K
BTN_B = 1 << 5       # ○ / 中K
BTN_RT = 1 << 6      # R2 / 強K
BTN_LT = 1 << 7      # L2
BTN_START = 1 << 8   # Options / Start
BTN_BACK = 1 << 9    # Share / Back
BTN_LS = 1 << 10     # L3
BTN_RS = 1 << 11     # R3

BUTTON_META = [
    (BTN_X, "弱P", "□/X"),
    (BTN_Y, "中P", "△/Y"),
    (BTN_RB, "強P", "R1/RB"),
    (BTN_LB, "L1", "L1/LB"),
    (BTN_A, "弱K", "×/A"),
    (BTN_B, "中K", "○/B"),
    (BTN_RT, "強K", "R2/RT"),
    (BTN_LT, "L2", "L2/LT"),
    (BTN_LS, "L3", "L3/LS"),
    (BTN_RS, "R3", "R3/RS"),
    (BTN_START, "OPT", "Start"),
    (BTN_BACK, "SHR", "Back"),
]

NUMPAD_ARROWS = {
    1: "↙", 2: "↓", 3: "↘",
    4: "←", 5: "●", 6: "→",
    7: "↖", 8: "↑", 9: "↗",
}


def sanitize_dir(d):
    """左右同時・上下同時をニュートラルに正規化"""
    if (d & DIR_LEFT) and (d & DIR_RIGHT):
        d &= ~(DIR_LEFT | DIR_RIGHT)
    if (d & DIR_UP) and (d & DIR_DOWN):
        d &= ~(DIR_UP | DIR_DOWN)
    return d


def dir_to_numpad(d):
    d = sanitize_dir(d)
    x = 1 if (d & DIR_RIGHT) else (-1 if (d & DIR_LEFT) else 0)
    y = 1 if (d & DIR_UP) else (-1 if (d & DIR_DOWN) else 0)
    return (y + 1) * 3 + (x + 2)


def dir_to_arrow(d):
    return NUMPAD_ARROWS.get(dir_to_numpad(d), "●")


def is_diagonal(d):
    d = sanitize_dir(d)
    return bool(d & (DIR_LEFT | DIR_RIGHT)) and bool(d & (DIR_UP | DIR_DOWN))


def get_button_label(bit):
    names = get_btn_names()
    for idx, (b, _lbl, _hint) in enumerate(BUTTON_META):
        if b == bit:
            return names[idx] if idx < len(names) else _lbl
    return ""


def buttons_label(mask):
    if not mask:
        return ""
    names = get_btn_names()
    out = [names[idx] for idx, (bit, _lbl, _h) in enumerate(BUTTON_META[:10]) if mask & bit]
    return "+".join(out)


# --- Win32 構造体（XInput / WinMM） ---
class _XINPUT_GAMEPAD(ctypes.Structure):
    _fields_ = [
        ("wButtons", wintypes.WORD),
        ("bLeftTrigger", ctypes.c_ubyte),
        ("bRightTrigger", ctypes.c_ubyte),
        ("sThumbLX", ctypes.c_short),
        ("sThumbLY", ctypes.c_short),
        ("sThumbRX", ctypes.c_short),
        ("sThumbRY", ctypes.c_short),
    ]


class _XINPUT_STATE(ctypes.Structure):
    _fields_ = [
        ("dwPacketNumber", wintypes.DWORD),
        ("Gamepad", _XINPUT_GAMEPAD),
    ]


class _JOYINFOEX(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("dwXpos", wintypes.DWORD),
        ("dwYpos", wintypes.DWORD),
        ("dwZpos", wintypes.DWORD),
        ("dwRpos", wintypes.DWORD),
        ("dwUpos", wintypes.DWORD),
        ("dwVpos", wintypes.DWORD),
        ("dwButtons", wintypes.DWORD),
        ("dwButtonNumber", wintypes.DWORD),
        ("dwPOV", wintypes.DWORD),
        ("dwReserved1", wintypes.DWORD),
        ("dwReserved2", wintypes.DWORD),
    ]


class _JOYCAPSW(ctypes.Structure):
    _fields_ = [
        ("wMid", wintypes.WORD),
        ("wPid", wintypes.WORD),
        ("szPname", ctypes.c_wchar * 32),
        ("wXmin", wintypes.UINT),
        ("wXmax", wintypes.UINT),
        ("wYmin", wintypes.UINT),
        ("wYmax", wintypes.UINT),
        ("wZmin", wintypes.UINT),
        ("wZmax", wintypes.UINT),
        ("wNumButtons", wintypes.UINT),
        ("wPeriodMin", wintypes.UINT),
        ("wPeriodMax", wintypes.UINT),
        ("wRmin", wintypes.UINT),
        ("wRmax", wintypes.UINT),
        ("wUmin", wintypes.UINT),
        ("wUmax", wintypes.UINT),
        ("wVmin", wintypes.UINT),
        ("wVmax", wintypes.UINT),
        ("wCaps", wintypes.UINT),
        ("wMaxAxes", wintypes.UINT),
        ("wNumAxes", wintypes.UINT),
        ("wMaxButtons", wintypes.UINT),
        ("szRegKey", ctypes.c_wchar * 32),
        ("szOEMVxD", ctypes.c_wchar * 260),
    ]


def _load_xinput():
    for dll_name in ("xinput1_4.dll", "xinput1_3.dll", "xinput9_1_0.dll"):
        try:
            lib = ctypes.WinDLL(dll_name)
            fn = lib.XInputGetState
            fn.argtypes = [wintypes.DWORD, ctypes.POINTER(_XINPUT_STATE)]
            fn.restype = wintypes.DWORD
            return fn
        except OSError:
            continue
    return None


def _load_winmm():
    try:
        lib = ctypes.WinDLL("winmm.dll")
        lib.timeBeginPeriod.argtypes = [wintypes.UINT]
        lib.timeBeginPeriod.restype = wintypes.UINT
        lib.timeEndPeriod.argtypes = [wintypes.UINT]
        lib.timeEndPeriod.restype = wintypes.UINT
        lib.joyGetNumDevs.argtypes = []
        lib.joyGetNumDevs.restype = wintypes.UINT
        lib.joyGetPosEx.argtypes = [wintypes.UINT, ctypes.POINTER(_JOYINFOEX)]
        lib.joyGetPosEx.restype = wintypes.UINT
        lib.joyGetDevCapsW.argtypes = [wintypes.UINT, ctypes.POINTER(_JOYCAPSW), wintypes.UINT]
        lib.joyGetDevCapsW.restype = wintypes.UINT
        return lib
    except OSError:
        return None


_XINPUT_GET_STATE = _load_xinput()
_WINMM = _load_winmm()

_JOY_RETURNALL = 0x000000FF
_JOY_POVCENTERED = 0xFFFF


class ControllerReader:
    """Brook P5 Plus（XInput / DirectInput HID）読み取り専用リーダー。"""

    def __init__(self):
        self._xstate = _XINPUT_STATE()
        self._jinfo = _JOYINFOEX()
        self._jinfo.dwSize = ctypes.sizeof(_JOYINFOEX)
        self._jinfo.dwFlags = _JOY_RETURNALL

    def enumerate_devices(self):
        """選択可能なコントローラー一覧を [(device_id, label)] で返す"""
        devs = [("auto", tr("auto_detect"))]
        if _XINPUT_GET_STATE is not None:
            st = _XINPUT_STATE()
            for i in range(4):
                if _XINPUT_GET_STATE(i, ctypes.byref(st)) == 0:
                    devs.append((f"xinput:{i}", f"XInput コントローラー #{i + 1}（接続中）"))
        if _WINMM is not None:
            limit = min(int(_WINMM.joyGetNumDevs()), 16)
            jinfo = _JOYINFOEX()
            jinfo.dwSize = ctypes.sizeof(_JOYINFOEX)
            jinfo.dwFlags = _JOY_RETURNALL
            caps = _JOYCAPSW()
            for jid in range(limit):
                if _WINMM.joyGetPosEx(jid, ctypes.byref(jinfo)) != 0:
                    continue
                label = f"HID / DirectInput #{jid + 1}"
                if _WINMM.joyGetDevCapsW(jid, ctypes.byref(caps), ctypes.sizeof(_JOYCAPSW)) == 0:
                    pname = (caps.szPname or "").strip("\x00 ")
                    if pname:
                        label = f"HID #{jid + 1}: {pname} (VID:{caps.wMid:04X} PID:{caps.wPid:04X})"
                devs.append((f"hid:{jid}", label))
        return devs

    def read(self, device_id="auto", lever_source="auto", hid_layout="brook_ps", deadzone=0.35):
        """戻り値: (connected, device_label, direction_mask, button_mask, dpad_mask, stick_mask, raw_dir_mask)"""
        if not device_id or device_id == "auto":
            for i in range(4):
                res = self._read_xinput(i, lever_source, deadzone)
                if res is not None:
                    return (True, f"XInput #{i + 1}", *res)
            if _WINMM is not None:
                limit = min(int(_WINMM.joyGetNumDevs()), 16)
                for jid in range(limit):
                    res = self._read_winmm(jid, lever_source, hid_layout, deadzone)
                    if res is not None:
                        return (True, f"HID / DirectInput #{jid + 1}", *res)
            return (False, "未接続", DIR_NONE, BTN_NONE, DIR_NONE, DIR_NONE, DIR_NONE)

        if device_id.startswith("xinput:"):
            idx = int(device_id.split(":", 1)[1])
            res = self._read_xinput(idx, lever_source, deadzone)
            if res is not None:
                return (True, f"XInput #{idx + 1}", *res)
            return (False, f"XInput #{idx + 1}（未接続）", DIR_NONE, BTN_NONE, DIR_NONE, DIR_NONE, DIR_NONE)

        if device_id.startswith("hid:"):
            jid = int(device_id.split(":", 1)[1])
            res = self._read_winmm(jid, lever_source, hid_layout, deadzone)
            if res is not None:
                return (True, f"HID #{jid + 1}", *res)
            return (False, f"HID #{jid + 1}（未接続）", DIR_NONE, BTN_NONE, DIR_NONE, DIR_NONE, DIR_NONE)

        return (False, "未接続", DIR_NONE, BTN_NONE, DIR_NONE, DIR_NONE, DIR_NONE)

    def _read_xinput(self, slot, lever_source, deadzone):
        if _XINPUT_GET_STATE is None:
            return None
        if _XINPUT_GET_STATE(slot, ctypes.byref(self._xstate)) != 0:
            return None
        gp = self._xstate.Gamepad
        wb = gp.wButtons

        dpad = DIR_NONE
        if wb & 0x0001: dpad |= DIR_UP
        if wb & 0x0002: dpad |= DIR_DOWN
        if wb & 0x0004: dpad |= DIR_LEFT
        if wb & 0x0008: dpad |= DIR_RIGHT

        thresh = int(max(2000, min(30000, deadzone * 32767.0)))
        stick = DIR_NONE
        if gp.sThumbLY >= thresh: stick |= DIR_UP
        elif gp.sThumbLY <= -thresh: stick |= DIR_DOWN
        if gp.sThumbLX >= thresh: stick |= DIR_RIGHT
        elif gp.sThumbLX <= -thresh: stick |= DIR_LEFT

        raw_dir, direction = self._merge_lever(dpad, stick, lever_source)

        btns = BTN_NONE
        if wb & 0x4000: btns |= BTN_X
        if wb & 0x8000: btns |= BTN_Y
        if wb & 0x0200: btns |= BTN_RB
        if wb & 0x0100: btns |= BTN_LB
        if wb & 0x1000: btns |= BTN_A
        if wb & 0x2000: btns |= BTN_B
        if gp.bRightTrigger >= 64: btns |= BTN_RT
        if gp.bLeftTrigger >= 64: btns |= BTN_LT
        if wb & 0x0010: btns |= BTN_START
        if wb & 0x0020: btns |= BTN_BACK
        if wb & 0x0040: btns |= BTN_LS
        if wb & 0x0080: btns |= BTN_RS
        return (direction, btns, dpad, stick, raw_dir)

    def _read_winmm(self, joy_id, lever_source, hid_layout, deadzone):
        if _WINMM is None:
            return None
        if _WINMM.joyGetPosEx(joy_id, ctypes.byref(self._jinfo)) != 0:
            return None
        ji = self._jinfo

        dpad = DIR_NONE
        pov = ji.dwPOV
        if pov != _JOY_POVCENTERED and pov < 36000:
            if pov <= 4500 or pov >= 31500: dpad |= DIR_UP
            if 4500 <= pov <= 13500: dpad |= DIR_RIGHT
            if 13500 <= pov <= 22500: dpad |= DIR_DOWN
            if 22500 <= pov <= 31500: dpad |= DIR_LEFT

        nx = (ji.dwXpos - 32767.5) / 32767.5
        ny = -((ji.dwYpos - 32767.5) / 32767.5)
        dz = max(0.08, min(0.9, deadzone))
        stick = DIR_NONE
        if ny >= dz: stick |= DIR_UP
        elif ny <= -dz: stick |= DIR_DOWN
        if nx >= dz: stick |= DIR_RIGHT
        elif nx <= -dz: stick |= DIR_LEFT

        raw_dir, direction = self._merge_lever(dpad, stick, lever_source)

        rb = ji.dwButtons
        btns = BTN_NONE
        if hid_layout == "brook_ps":
            # PS4/PS5 DualSense / Brook HID: 0:□(X) 1:×(A) 2:○(B) 3:△(Y) 4:L1 5:R1 6:L2 7:R2 8:Share 9:Options 10:L3 11:R3
            if rb & (1 << 0): btns |= BTN_X
            if rb & (1 << 1): btns |= BTN_A
            if rb & (1 << 2): btns |= BTN_B
            if rb & (1 << 3): btns |= BTN_Y
            if rb & (1 << 4): btns |= BTN_LB
            if rb & (1 << 5): btns |= BTN_RB
            if rb & (1 << 6): btns |= BTN_LT
            if rb & (1 << 7): btns |= BTN_RT
            if rb & (1 << 8): btns |= BTN_BACK
            if rb & (1 << 9): btns |= BTN_START
            if rb & (1 << 10): btns |= BTN_LS
            if rb & (1 << 11): btns |= BTN_RS
        elif hid_layout == "switch":
            # Nintendo Switch Pro HID: 0:B(弱K) 1:A(中K) 2:Y(弱P) 3:X(中P) 4:L 5:R 6:ZL 7:ZR 8:- 9:+ 10:LS 11:RS
            if rb & (1 << 0): btns |= BTN_A
            if rb & (1 << 1): btns |= BTN_B
            if rb & (1 << 2): btns |= BTN_X
            if rb & (1 << 3): btns |= BTN_Y
            if rb & (1 << 4): btns |= BTN_LB
            if rb & (1 << 5): btns |= BTN_RB
            if rb & (1 << 6): btns |= BTN_LT
            if rb & (1 << 7): btns |= BTN_RT
            if rb & (1 << 8): btns |= BTN_BACK
            if rb & (1 << 9): btns |= BTN_START
            if rb & (1 << 10): btns |= BTN_LS
            if rb & (1 << 11): btns |= BTN_RS
        else:
            if rb & (1 << 0): btns |= BTN_A
            if rb & (1 << 1): btns |= BTN_B
            if rb & (1 << 2): btns |= BTN_X
            if rb & (1 << 3): btns |= BTN_Y
            if rb & (1 << 4): btns |= BTN_LB
            if rb & (1 << 5): btns |= BTN_RB
            if rb & (1 << 6): btns |= BTN_BACK
            if rb & (1 << 7): btns |= BTN_START
            if rb & (1 << 8): btns |= BTN_LS
            if rb & (1 << 9): btns |= BTN_RS
            if rb & (1 << 10): btns |= BTN_LT
            if rb & (1 << 11): btns |= BTN_RT
        return (direction, btns, dpad, stick, raw_dir)

    @staticmethod
    def _merge_lever(dpad, stick, lever_source):
        if lever_source == "dpad":
            raw = dpad
        elif lever_source == "stick":
            raw = stick
        else:
            raw = dpad | stick
        return (raw, sanitize_dir(raw))


class PollingEngine:
    """1000Hz（1ms 周期）読み取りスレッドと解析器の統合マネージャー。"""

    def __init__(self, analyzer):
        self.reader = ControllerReader()
        self.analyzer = analyzer
        self._lock = threading.Lock()
        self._cfg_lock = threading.Lock()
        self._device_id = "auto"
        self._lever_source = "auto"
        self._hid_layout = "brook_ps"
        self._deadzone = 0.35
        self._stop = threading.Event()
        self._thread = None
        self._timer_set = False

        self._connected = False
        self._device_label = "未接続"
        self._current_dir = DIR_NONE
        self._current_raw_dir = DIR_NONE
        self._current_dpad = DIR_NONE
        self._current_stick = DIR_NONE
        self._current_btns = BTN_NONE
        self._current_dir_start_ms = 0.0
        self._now_ms = 0.0
        self._polling_hz = 0.0

    def update_config(self, device_id=None, lever_source=None, hid_layout=None, deadzone=None):
        with self._cfg_lock:
            if device_id is not None:
                self._device_id = device_id
            if lever_source is not None:
                self._lever_source = lever_source
            if hid_layout is not None:
                self._hid_layout = hid_layout
            if deadzone is not None:
                self._deadzone = float(deadzone)

    def enumerate_devices(self):
        return self.reader.enumerate_devices()

    def reset_stats(self):
        with self._lock:
            self.analyzer.reset_stats()

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        if _WINMM is not None and _WINMM.timeBeginPeriod(1) == 0:
            self._timer_set = True
        self._thread = threading.Thread(target=self._run, name="StickChecker-1000Hz", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None
        if self._timer_set and _WINMM is not None:
            _WINMM.timeEndPeriod(1)
            self._timer_set = False

    def get_snapshot(self):
        with self._lock:
            hold_ms = max(0.0, self._now_ms - self._current_dir_start_ms) if self._connected else 0.0
            return {
                "connected": self._connected,
                "device_label": self._device_label,
                "direction": self._current_dir,
                "raw_direction": self._current_raw_dir,
                "dpad_direction": self._current_dpad,
                "stick_direction": self._current_stick,
                "buttons": self._current_btns,
                "current_hold_ms": hold_ms,
                "now_ms": self._now_ms,
                "polling_hz": self._polling_hz,
                "analysis": self.analyzer.snapshot(self._now_ms),
            }

    def _run(self):
        t0 = time.perf_counter()
        hz_count = 0
        hz_start = 0.0
        was_connected = False
        next_tick = t0

        while not self._stop.is_set():
            now_perf = time.perf_counter()
            now_ms = (now_perf - t0) * 1000.0
            with self._cfg_lock:
                dev_id = self._device_id
                lever_src = self._lever_source
                hid_lay = self._hid_layout
                dz = self._deadzone

            connected, label, direction, btns, dpad, stick, raw_dir = self.reader.read(dev_id, lever_src, hid_lay, dz)

            with self._lock:
                self._now_ms = now_ms
                self._connected = connected
                self._device_label = label
                if connected:
                    if not was_connected:
                        was_connected = True
                        self._current_dir = direction
                        self._current_dir_start_ms = now_ms
                        self.analyzer.reset_live(now_ms, direction, btns)
                        next_tick = now_perf
                    elif direction != self._current_dir:
                        self._current_dir = direction
                        self._current_dir_start_ms = now_ms
                    self._current_raw_dir = raw_dir
                    self._current_dpad = dpad
                    self._current_stick = stick
                    self._current_btns = btns
                    self.analyzer.update(direction, btns, now_ms)
                else:
                    if was_connected:
                        was_connected = False
                        self._current_dir = DIR_NONE
                        self._current_raw_dir = DIR_NONE
                        self._current_dpad = DIR_NONE
                        self._current_stick = DIR_NONE
                        self._current_btns = BTN_NONE
                        self.analyzer.reset_live(now_ms, DIR_NONE, BTN_NONE)

            hz_count += 1
            elapsed_hz = now_ms - hz_start
            if elapsed_hz >= 500.0:
                hz = hz_count * (1000.0 / elapsed_hz)
                with self._lock:
                    self._polling_hz = hz
                hz_count = 0
                hz_start = now_ms

            if connected:
                # 1000Hz（1.0ms 周期）ハイブリッド精密待機（ドリフト防止）
                next_tick += 0.001
                now2 = time.perf_counter()
                if next_tick < now2 - 0.01:
                    next_tick = now2
                while not self._stop.is_set():
                    remain = next_tick - time.perf_counter()
                    if remain <= 0.0:
                        break
                    if remain > 0.0022:
                        time.sleep(0.001)
                    else:
                        # 残り 2.2ms 未満は極短スピンで 1.0ms 境界へ正確に合わせる
                        time.sleep(0)
            else:
                self._stop.wait(0.04)
                next_tick = time.perf_counter()
