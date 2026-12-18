"""アケコン入力チェッカーのカスタム表示部品（レバー可視化・8方向ヒートマップ・ボタンランプ）。"""
import math

from PySide6.QtCore import Qt, QRectF, QPointF, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QFont, QPolygonF
from PySide6.QtWidgets import (
    QWidget, QGridLayout, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QSizePolicy,
    QSlider, QComboBox, QPushButton, QCheckBox, QDoubleSpinBox, QScrollBar,
    QStackedWidget,
)

from sc_input import (
    DIR_NONE, DIR_UP, DIR_DOWN, DIR_LEFT, DIR_RIGHT,
    BTN_X, BTN_Y, BTN_RB, BTN_LB, BTN_A, BTN_B, BTN_RT, BTN_LT,
    BTN_LS, BTN_RS, BTN_START, BTN_BACK,
    BUTTON_META, NUMPAD_ARROWS, dir_to_numpad, dir_to_arrow, sanitize_dir, is_diagonal,
    buttons_label, get_button_label,
)
from sc_analyzer import (
    ONE_FRAME_MS, DEFAULT_AC_THRESHOLD_MS, count_sampled_frames, simulate_ac_segments,
)
from sc_i18n import tr, get_btn_names

# カラーパレット（GitHub Dark ベース）
BG_MAIN = "#0d1117"
BG_CARD = "#161b22"
BG_INPUT = "#21262d"
BORDER = "#30363d"
TEXT_MAIN = "#e6edf3"
TEXT_MUTED = "#8b949e"
ACCENT_BLUE = "#2f81f7"
ACCENT_CYAN = "#38bdf8"
ACCENT_GREEN = "#2ea043"
ACCENT_AMBER = "#f59e0b"
ACCENT_RED = "#f85149"
ACCENT_PURPLE = "#bc8cff"


class StickVisualizer(QWidget):
    """アケコン／レバレス／4ボタンパッド／6ボタンパッドのイラスト＋方向＆全ボタンリアルタイム点灯表示。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(320, 218)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._mode = "stick"         # "stick" / "leverless" / "pad4" / "pad6"
        self._direction = DIR_NONE
        self._raw_direction = DIR_NONE
        self._dpad_dir = DIR_NONE
        self._stick_dir = DIR_NONE
        self._buttons = 0
        self._connected = False
        self._hold_ms = 0.0
        self._alert_strength = 0.0
        self._alert_dropped = False

    def set_mode(self, mode):
        if mode == "pad":
            mode = "pad4"
        mode = mode if mode in ("stick", "leverless", "pad4", "pad6") else "stick"
        if mode != self._mode:
            self._mode = mode
            self.update()

    def retranslate(self):
        self.update()

    def set_state(self, direction, connected, hold_ms, alert_strength=0.0, alert_dropped=False,
                  raw_direction=None, dpad_direction=None, stick_direction=None, buttons=0):
        raw_dir = direction if raw_direction is None else raw_direction
        direction = sanitize_dir(direction)
        dpad_dir = direction if dpad_direction is None else dpad_direction
        stick_dir = DIR_NONE if stick_direction is None else stick_direction
        buttons = int(buttons)
        alert_strength = max(0.0, min(1.0, float(alert_strength)))
        alert_dropped = bool(alert_dropped)
        if (direction == self._direction and raw_dir == self._raw_direction
                and dpad_dir == self._dpad_dir and stick_dir == self._stick_dir
                and buttons == self._buttons and connected == self._connected
                and abs(hold_ms - self._hold_ms) < 0.2
                and abs(alert_strength - self._alert_strength) < 0.02
                and alert_dropped == self._alert_dropped):
            return
        self._direction = direction
        self._raw_direction = raw_dir
        self._dpad_dir = dpad_dir
        self._stick_dir = stick_dir
        self._buttons = buttons
        self._connected = connected
        self._hold_ms = hold_ms
        self._alert_strength = alert_strength
        self._alert_dropped = alert_dropped
        self.update()

    @staticmethod
    def _dir_point(d, cx, cy, r):
        dx = 1.0 if (d & DIR_RIGHT) else (-1.0 if (d & DIR_LEFT) else 0.0)
        dy = 1.0 if (d & DIR_DOWN) else (-1.0 if (d & DIR_UP) else 0.0)
        if dx != 0.0 and dy != 0.0:
            s = 0.7071067811865476
            dx *= s
            dy *= s
        return QPointF(cx + dx * r, cy + dy * r)

    def _active_color(self):
        if self._direction == DIR_NONE:
            return QColor("#484f58")
        if self._hold_ms < ONE_FRAME_MS:
            return QColor(ACCENT_AMBER)
        return QColor(ACCENT_GREEN)

    def _draw_round_btn(self, p, pt, rad, pressed, label, on_color=ACCENT_CYAN, idle_edge="#484f58", font_pt=7):
        if pressed:
            glow = QColor(on_color)
            glow.setAlpha(80)
            p.setPen(Qt.NoPen)
            p.setBrush(glow)
            p.drawEllipse(pt, rad + 4.5, rad + 4.5)
            p.setBrush(QColor(on_color))
            p.setPen(QPen(QColor("white"), 1.6))
        else:
            p.setBrush(QColor("#1e252e"))
            p.setPen(QPen(QColor(idle_edge), 1.3))
        p.drawEllipse(pt, rad, rad)
        f = QFont(self.font())
        f.setBold(True)
        f.setPointSize(font_pt)
        p.setFont(f)
        p.setPen(QColor(BG_MAIN if pressed else "#c9d1d9"))
        p.drawText(QRectF(pt.x() - rad - 1, pt.y() - rad, (rad + 1) * 2, rad * 2), Qt.AlignCenter, label)

    def _draw_pill_btn(self, p, rect, pressed, label, on_color=ACCENT_BLUE, font_pt=7):
        p.setBrush(QColor(on_color) if pressed else QColor("#1c222b"))
        p.setPen(QPen(QColor("white" if pressed else "#484f58"), 1.2))
        p.drawRoundedRect(rect, 4, 4)
        f = QFont(self.font())
        f.setBold(True)
        f.setPointSize(font_pt)
        p.setFont(f)
        p.setPen(QColor("white" if pressed else TEXT_MUTED))
        p.drawText(rect, Qt.AlignCenter, label)

    def _body_border_pen(self):
        if self._alert_strength > 0.02:
            c = QColor(ACCENT_RED)
            c.setAlphaF(0.4 + 0.6 * self._alert_strength)
            return QPen(c, 2.4)
        return QPen(QColor("#3b4450"), 1.6)

    def _paint_stick(self, p, w, h):
        """アケコン本体イラスト（左: 八角レバー / 右: 8ボタン / 上: L3・SHR・OPT・R3）。"""
        bx, by, bw, bh = 8.0, 8.0, w - 16.0, h - 52.0
        body = QRectF(bx, by, bw, bh)
        p.setBrush(QColor("#12171e"))
        p.setPen(self._body_border_pen())
        p.drawRoundedRect(body, 14, 14)

        # 内側天板パネル
        p.setBrush(QColor("#0d1117"))
        p.setPen(QPen(QColor("#242b35"), 1.0))
        p.drawRoundedRect(body.adjusted(7, 20, -7, -7), 8, 8)

        # 上部ユーティリティボタン (L3 / SHR / OPT / R3) を左寄せ配置（右上はアラートバッジ用に空ける）
        btns = self._buttons if self._connected else 0
        for i, (bit, lbl) in enumerate([(BTN_LS, "L3"), (BTN_BACK, "SHR"), (BTN_START, "OPT"), (BTN_RS, "R3")]):
            rx = bx + 10.0 + i * 35.0
            self._draw_pill_btn(p, QRectF(rx, by + 4.0, 31.0, 13.0), bool(btns & bit), lbl, ACCENT_PURPLE, 6)

        # 左側: レバー＋八角ガイド
        cx = bx + bw * 0.27
        cy = by + 20.0 + (bh - 27.0) * 0.50
        gate_r = min(bw * 0.16, (bh - 38.0) * 0.42)
        travel_r = gate_r * 0.74

        p.setBrush(QColor("#161b22"))
        p.setPen(QPen(QColor("#30363d"), 1.4))
        p.drawEllipse(QPointF(cx, cy), gate_r + 6, gate_r + 6)

        poly = QPolygonF()
        for i in range(8):
            ang = math.radians(i * 45.0)
            poly.append(QPointF(cx + math.cos(ang) * gate_r, cy + math.sin(ang) * gate_r))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(139, 148, 158, 90), 1.0))
        p.drawPolygon(poly)
        p.drawLine(QPointF(cx - gate_r, cy), QPointF(cx + gate_r, cy))
        p.drawLine(QPointF(cx, cy - gate_r), QPointF(cx, cy + gate_r))

        if self._connected:
            pt = self._dir_point(self._direction, cx, cy, travel_r)
            p.setPen(QPen(QColor(201, 209, 217, 180), 4.0, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(cx, cy), pt)
            ball_col = self._active_color()
            glow = QColor(ball_col)
            glow.setAlpha(75)
            p.setPen(Qt.NoPen)
            p.setBrush(glow)
            p.drawEllipse(pt, 16.0, 16.0)
            p.setBrush(ball_col)
            p.drawEllipse(pt, 11.0, 11.0)
            p.setBrush(QColor(255, 255, 255, 110))
            p.drawEllipse(QPointF(pt.x() - 3.5, pt.y() - 3.5), 3.0, 3.0)
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(BORDER))
            p.drawEllipse(QPointF(cx, cy), 9.0, 9.0)

        # 右側: ビューリックス/ノワール風 8ボタン配置
        names = get_btn_names()
        ox = bx + bw * 0.52
        oy = by + 20.0 + (bh - 27.0) * 0.34
        dx = min(36.0, (bw * 0.42) / 3.4)
        dy = min(38.0, (bh - 52.0) * 0.48)
        rad = min(14.5, dx * 0.42)
        curve = (6.0, -3.0, -3.0, 2.0)
        top_row = [(BTN_X, names[0]), (BTN_Y, names[1]), (BTN_RB, names[2]), (BTN_LB, names[3])]
        bot_row = [(BTN_A, names[4]), (BTN_B, names[5]), (BTN_RT, names[6]), (BTN_LT, names[7])]
        for i, (bit, lbl) in enumerate(top_row):
            self._draw_round_btn(p, QPointF(ox + i * dx, oy + curve[i]), rad, bool(btns & bit), lbl, ACCENT_CYAN)
        for i, (bit, lbl) in enumerate(bot_row):
            self._draw_round_btn(p, QPointF(ox + i * dx, oy + dy + curve[i]), rad, bool(btns & bit), lbl, ACCENT_BLUE)

    def _paint_leverless(self, p, w, h):
        """レバレス（Hit Box系）本体イラスト（左: ←↓→＋親指↑ / 右: 8アクションボタン）。"""
        bx, by, bw, bh = 8.0, 8.0, w - 16.0, h - 52.0
        body = QRectF(bx, by, bw, bh)
        p.setBrush(QColor("#12171e"))
        p.setPen(self._body_border_pen())
        p.drawRoundedRect(body, 12, 12)
        p.setBrush(QColor("#0d1117"))
        p.setPen(QPen(QColor("#242b35"), 1.0))
        p.drawRoundedRect(body.adjusted(6, 19, -6, -6), 7, 7)

        btns = self._buttons if self._connected else 0
        for i, (bit, lbl) in enumerate([(BTN_LS, "L3"), (BTN_BACK, "SHR"), (BTN_START, "OPT"), (BTN_RS, "R3")]):
            rx = bx + 10.0 + i * 35.0
            self._draw_pill_btn(p, QRectF(rx, by + 3.5, 31.0, 13.0), bool(btns & bit), lbl, ACCENT_PURPLE, 6)

        raw = self._raw_direction if self._connected else DIR_NONE
        socd = bool(((raw & DIR_LEFT) and (raw & DIR_RIGHT)) or ((raw & DIR_UP) and (raw & DIR_DOWN)))
        dir_col = ACCENT_PURPLE if socd else self._active_color().name()

        # 左側: ← ↓ → ＋ 下部親指 ↑
        rad = min(13.5, bw * 0.043)
        lx = bx + bw * 0.14
        ly = by + 20.0 + (bh - 26.0) * 0.36
        step = rad * 2.35
        dir_pts = [
            (DIR_LEFT,  "←", QPointF(lx,            ly + 4.0),  rad),
            (DIR_DOWN,  "↓", QPointF(lx + step,     ly - 3.0),  rad),
            (DIR_RIGHT, "→", QPointF(lx + step * 2, ly + 4.0),  rad),
            (DIR_UP,    "↑", QPointF(lx + step * 2.45, ly + rad * 3.15), rad * 1.18),
        ]
        for bit, sym, pt, r in dir_pts:
            self._draw_round_btn(p, pt, r, bool(raw & bit), sym, dir_col, "#586069", 9)

        if self._connected and socd:
            self._draw_pill_btn(p, QRectF(bx + 12, by + bh - 23, 54, 15), True, "SOCD:N", ACCENT_PURPLE, 6)

        # 右側: 8アクションボタン
        names = get_btn_names()
        ox = bx + bw * 0.53
        oy = by + 20.0 + (bh - 26.0) * 0.33
        dx = min(33.5, (bw * 0.42) / 3.4)
        dy = min(34.0, (bh - 48.0) * 0.44)
        curve = (4.0, -3.0, -2.0, 3.0)
        top_row = [(BTN_X, names[0]), (BTN_Y, names[1]), (BTN_RB, names[2]), (BTN_LB, names[3])]
        bot_row = [(BTN_A, names[4]), (BTN_B, names[5]), (BTN_RT, names[6]), (BTN_LT, names[7])]
        for i, (bit, lbl) in enumerate(top_row):
            self._draw_round_btn(p, QPointF(ox + i * dx, oy + curve[i]), rad, bool(btns & bit), lbl, ACCENT_CYAN)
        for i, (bit, lbl) in enumerate(bot_row):
            self._draw_round_btn(p, QPointF(ox + i * dx, oy + dy + curve[i]), rad, bool(btns & bit), lbl, ACCENT_BLUE)

    def _draw_pad_shell(self, p, w, h, wide_right=False):
        """モダンゲームパッドのシルエット本体＋肩ボタン (L2/L1/R1/R2) を描画し基準座標を返す。"""
        cx = w / 2.0
        top = 24.0
        bot = h - 48.0
        ph = bot - top
        pw = min(w - 28.0, 290.0 if not wide_right else 306.0)
        left = cx - pw / 2.0
        right = cx + pw / 2.0

        btns = self._buttons if self._connected else 0
        # 肩・トリガー (本体上部に突き出す形)
        self._draw_pill_btn(p, QRectF(left + 20, 6.0, 42, 13), bool(btns & BTN_LT), "L2", ACCENT_BLUE, 6)
        self._draw_pill_btn(p, QRectF(left + 66, 10.0, 38, 13), bool(btns & BTN_LB), "L1", ACCENT_CYAN, 6)
        if not wide_right:
            self._draw_pill_btn(p, QRectF(right - 104, 10.0, 38, 13), bool(btns & BTN_RB), "R1", ACCENT_CYAN, 6)
            self._draw_pill_btn(p, QRectF(right - 62, 6.0, 42, 13), bool(btns & BTN_RT), "R2", ACCENT_BLUE, 6)
        else:
            # 6ボタンパッドは R1/R2 が天面にあるので右肩は L3/R3 を配置
            self._draw_pill_btn(p, QRectF(right - 104, 10.0, 38, 13), bool(btns & BTN_LS), "L3", ACCENT_PURPLE, 6)
            self._draw_pill_btn(p, QRectF(right - 62, 6.0, 42, 13), bool(btns & BTN_RS), "R3", ACCENT_PURPLE, 6)

        # パッド本体の滑らかな輪郭（左右グリップ付き）
        path = QPainterPath()
        r_top = 34.0
        path.moveTo(left + r_top, top)
        path.lineTo(right - r_top, top)
        path.quadTo(right + 6, top, right + 2, top + ph * 0.42)
        path.quadTo(right - 2, bot + 4, right - 34, bot)
        path.quadTo(right - 62, bot - 4, cx + 38, top + ph * 0.72)
        path.lineTo(cx - 38, top + ph * 0.72)
        path.quadTo(left + 62, bot - 4, left + 34, bot)
        path.quadTo(left + 2, bot + 4, left - 2, top + ph * 0.42)
        path.quadTo(left - 6, top, left + r_top, top)
        path.closeSubpath()

        p.setBrush(QColor("#141a22"))
        p.setPen(self._body_border_pen())
        p.drawPath(path)

        # 中央 SHR / OPT
        self._draw_pill_btn(p, QRectF(cx - 32, top + 12, 26, 12), bool(btns & BTN_BACK), "SH", ACCENT_PURPLE, 6)
        self._draw_pill_btn(p, QRectF(cx + 6,  top + 12, 26, 12), bool(btns & BTN_START), "OP", ACCENT_PURPLE, 6)
        return left, top, pw, ph, btns

    def _draw_dpad_and_ls(self, p, dcx, dcy, scx, scy, btns, round_disc=False):
        dp = self._dpad_dir if self._connected else DIR_NONE
        st = self._stick_dir if self._connected else DIR_NONE
        col = self._active_color()

        if round_disc:
            p.setBrush(QColor("#1c232c"))
            p.setPen(QPen(QColor("#3b4450"), 1.3))
            p.drawEllipse(QPointF(dcx, dcy), 28.0, 28.0)

        aw, al = 15.0, 17.0
        p.setBrush(QColor("#1c2128"))
        p.setPen(Qt.NoPen)
        p.drawRect(QRectF(dcx - aw / 2, dcy - aw / 2, aw, aw))
        for bit, rect in [
            (DIR_UP,    QRectF(dcx - aw / 2, dcy - aw / 2 - al, aw, al)),
            (DIR_DOWN,  QRectF(dcx - aw / 2, dcy + aw / 2,      aw, al)),
            (DIR_LEFT,  QRectF(dcx - aw / 2 - al, dcy - aw / 2, al, aw)),
            (DIR_RIGHT, QRectF(dcx + aw / 2,      dcy - aw / 2, al, aw)),
        ]:
            on = bool(dp & bit)
            p.setBrush(col if on else QColor("#262e38"))
            p.setPen(QPen(QColor("white" if on else "#484f58"), 1.0))
            p.drawRoundedRect(rect, 3, 3)

        # 左スティック (LS + L3 クリック点灯)
        l3_on = bool(btns & BTN_LS)
        p.setBrush(QColor("#0d1117"))
        p.setPen(QPen(QColor(ACCENT_PURPLE if l3_on else "#3b4450"), 2.0 if l3_on else 1.2))
        p.drawEllipse(QPointF(scx, scy), 17.0, 17.0)
        ls_pt = self._dir_point(st, scx, scy, 9.0)
        ls_on = self._connected and (st != DIR_NONE)
        p.setBrush(QColor(ACCENT_PURPLE if l3_on else (ACCENT_CYAN if ls_on else "#2d3540")))
        p.setPen(QPen(QColor("white" if (ls_on or l3_on) else "#586069"), 1.2))
        p.drawEllipse(ls_pt, 9.5, 9.5)

    def _paint_pad4(self, p, w, h):
        """天面4ボタン ゲームパッド（DualSense / Xbox 風）イラスト＋全ボタン点灯。"""
        left, top, pw, ph, btns = self._draw_pad_shell(p, w, h, wide_right=False)
        self._draw_dpad_and_ls(
            p,
            dcx=left + pw * 0.21, dcy=top + ph * 0.35,
            scx=left + pw * 0.36, scy=top + ph * 0.59,
            btns=btns, round_disc=False,
        )

        # 右スティック (R3 クリック点灯)
        rcx, rcy = left + pw * 0.64, top + ph * 0.59
        r3_on = bool(btns & BTN_RS)
        p.setBrush(QColor("#0d1117"))
        p.setPen(QPen(QColor(ACCENT_PURPLE if r3_on else "#3b4450"), 2.0 if r3_on else 1.2))
        p.drawEllipse(QPointF(rcx, rcy), 17.0, 17.0)
        p.setBrush(QColor(ACCENT_PURPLE if r3_on else "#2d3540"))
        p.setPen(QPen(QColor("white" if r3_on else "#586069"), 1.2))
        p.drawEllipse(QPointF(rcx, rcy), 9.5, 9.5)

        # 右側: 天面4ボタン（ひし形配置 △/□/○/×）
        fcx = left + pw * 0.79
        fcy = top + ph * 0.36
        off = 20.5
        rad = 11.5
        names = get_btn_names()
        face = [
            (BTN_Y, QPointF(fcx,       fcy - off), names[1], "#2ea043"),  # 上: △/Y 中P
            (BTN_X, QPointF(fcx - off, fcy),       names[0], "#bc8cff"),  # 左: □/X 弱P
            (BTN_B, QPointF(fcx + off, fcy),       names[5], "#f85149"),  # 右: ○/B 中K
            (BTN_A, QPointF(fcx,       fcy + off), names[4], "#2f81f7"),  # 下: ×/A 弱K
        ]
        for bit, pt, lbl, edge in face:
            self._draw_round_btn(p, pt, rad, bool(btns & bit), lbl, ACCENT_CYAN, edge, 6)

    def _paint_pad6(self, p, w, h):
        """天面6ボタン ファイティングパッド（Fighting Commander OCTA 等）イラスト＋全ボタン点灯。"""
        left, top, pw, ph, btns = self._draw_pad_shell(p, w, h, wide_right=True)
        self._draw_dpad_and_ls(
            p,
            dcx=left + pw * 0.21, dcy=top + ph * 0.36,
            scx=left + pw * 0.36, scy=top + ph * 0.61,
            btns=btns, round_disc=True,
        )

        # 右側: 天面6ボタン（2×3 格ゲーパッド配置：上段 弱P/中P/強P、下段 弱K/中K/強K）
        names = get_btn_names()
        ox = left + pw * 0.59
        oy = top + ph * 0.30
        dx = 27.5
        dy = 28.0
        rad = 11.8
        curve = (3.0, -2.5, -1.0)
        top6 = [(BTN_X, names[0]), (BTN_Y, names[1]), (BTN_RB, names[2])]
        bot6 = [(BTN_A, names[4]), (BTN_B, names[5]), (BTN_RT, names[6])]
        for i, (bit, lbl) in enumerate(top6):
            self._draw_round_btn(p, QPointF(ox + i * dx, oy + curve[i]), rad, bool(btns & bit), lbl, ACCENT_CYAN, "#586069", 6)
        for i, (bit, lbl) in enumerate(bot6):
            self._draw_round_btn(p, QPointF(ox + i * dx, oy + dy + curve[i]), rad, bool(btns & bit), lbl, ACCENT_BLUE, "#586069", 6)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()

        if self._mode == "leverless":
            self._paint_leverless(p, w, h)
        elif self._mode == "pad4":
            self._paint_pad4(p, w, h)
        elif self._mode == "pad6":
            self._paint_pad6(p, w, h)
        else:
            self._paint_stick(p, w, h)

        # アラートバッジ（パッド時は下部中央の空きスペース、アケコン/レバレス時は右上空きスペース）
        if self._alert_strength > 0.05 and self._connected:
            badge_w = 104 if self._alert_dropped else 84
            if self._mode in ("pad4", "pad6"):
                r_badge = QRectF((w - badge_w) / 2.0, h - 67.0, badge_w, 19.0)
            else:
                r_badge = QRectF(w - badge_w - 10.0, 9.0, badge_w, 17.0)
            c = QColor(ACCENT_RED if self._alert_dropped else ACCENT_AMBER)
            c.setAlphaF(min(1.0, self._alert_strength * 1.4))
            p.setBrush(c)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(r_badge, 9, 9)
            f = QFont(self.font())
            f.setBold(True)
            f.setPointSize(8)
            p.setFont(f)
            p.setPen(QColor("white" if self._alert_dropped else BG_MAIN))
            p.drawText(r_badge, Qt.AlignCenter, tr("badge_dropped") if self._alert_dropped else tr("badge_subframe"))

        # 下部 1行目: 現在方向＋継続時間
        f_sub = QFont(self.font())
        f_sub.setBold(True)
        f_sub.setPointSize(10)
        p.setFont(f_sub)
        if self._connected:
            num = dir_to_numpad(self._direction)
            arr = dir_to_arrow(self._direction)
            if num == 5:
                txt = f"5 ({arr}) {tr('neutral')}"
                p.setPen(QColor(TEXT_MUTED))
            else:
                txt = f"{num} ({arr})   {self._hold_ms:5.1f} ms  ({self._hold_ms / ONE_FRAME_MS:.2f} F)"
                p.setPen(QColor(ACCENT_CYAN))
        else:
            txt = tr("connect_hint")
            p.setPen(QColor(TEXT_MUTED))
        p.drawText(QRectF(0, h - 41, w, 20), Qt.AlignCenter, txt)

        # 下部 2行目: 現在押しているボタン名一覧
        f_btn = QFont(self.font())
        f_btn.setPointSize(9)
        f_btn.setBold(bool(self._connected and self._buttons))
        p.setFont(f_btn)
        if self._connected and self._buttons:
            bl = buttons_label(self._buttons)
            if not bl:
                # OPT / SHR のみ押下中
                extra = []
                if self._buttons & BTN_START:
                    extra.append("OPT")
                if self._buttons & BTN_BACK:
                    extra.append("SHR")
                bl = "+".join(extra)
            p.setPen(QColor(ACCENT_PURPLE))
            p.drawText(QRectF(0, h - 21, w, 19), Qt.AlignCenter, tr("pressed_now", btns=bl))
        else:
            p.setPen(QColor(TEXT_MUTED))
            p.drawText(QRectF(0, h - 21, w, 19), Qt.AlignCenter, tr("pressed_none"))


class ButtonPanel(QFrame):
    """4機種（アケコン／レバレス／4ボタンパッド／6ボタンパッド）対応のボタンランプ＆同時押しズレパネル。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self._mode = "stick"
        self._lamps = {}          # bit -> list of (QLabel, style_kind)
        self._label_updaters = [] # list of (QLabel, callable()->str)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(5)

        self.lbl_title = QLabel()
        self.lbl_title.setObjectName("secTitle")
        lay.addWidget(self.lbl_title)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_arcade_page())  # 0: アケコン / レバレス
        self.stack.addWidget(self._build_pad4_page())    # 1: 天面4ボタンパッド
        self.stack.addWidget(self._build_pad6_page())    # 2: 天面6ボタンファイティングパッド
        lay.addWidget(self.stack)

        self.lbl_sync = QLabel()
        self.lbl_sync.setObjectName("mutedText")
        self.lbl_sync.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.lbl_sync)
        self._last_mask = -1
        self._last_sync = None
        self.retranslate()
        self.update_state(0, False, None)

    def _register_lamp(self, bit, lbl, kind="pill", text_fn=None):
        self._lamps.setdefault(bit, []).append((lbl, kind))
        if text_fn is not None:
            self._label_updaters.append((lbl, text_fn))

    def _build_arcade_page(self):
        w = QWidget()
        grid = QGridLayout(w)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(4)
        order = [
            (0, 0, 0), (0, 1, 1), (0, 2, 2), (0, 3, 3), (0, 4, 8), (0, 5, 10),
            (1, 0, 4), (1, 1, 5), (1, 2, 6), (1, 3, 7), (1, 4, 9), (1, 5, 11),
        ]
        for r, c, idx in order:
            bit, _lbl, hint = BUTTON_META[idx]
            lbl = QLabel()
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setFixedHeight(26)
            lbl.setToolTip(hint)
            grid.addWidget(lbl, r, c)
            self._register_lamp(bit, lbl, "pill", lambda i=idx: get_btn_names()[i])
        return w

    def _build_pad4_page(self):
        """天面4ボタン（ひし形）＋肩LR＋L3/R3。"""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)

        sh = QHBoxLayout()
        sh.setSpacing(4)
        for bit, fn in [
            (BTN_LT, lambda: "L2/LT"),
            (BTN_LB, lambda: "L1/LB"),
        ]:
            lbl = QLabel()
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setFixedHeight(21)
            sh.addWidget(lbl)
            self._register_lamp(bit, lbl, "shoulder", fn)
        sh.addSpacing(8)
        for bit, fn in [
            (BTN_RB, lambda: f"R1 {get_btn_names()[2]}"),
            (BTN_RT, lambda: f"R2 {get_btn_names()[6]}"),
        ]:
            lbl = QLabel()
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setFixedHeight(21)
            sh.addWidget(lbl)
            self._register_lamp(bit, lbl, "shoulder", fn)
        v.addLayout(sh)

        dg = QGridLayout()
        dg.setContentsMargins(20, 0, 20, 0)
        dg.setHorizontalSpacing(8)
        dg.setVerticalSpacing(3)
        face = [
            (0, 1, BTN_Y, lambda: f"△/Y {get_btn_names()[1]}"),
            (1, 0, BTN_X, lambda: f"□/X {get_btn_names()[0]}"),
            (1, 2, BTN_B, lambda: f"○/B {get_btn_names()[5]}"),
            (2, 1, BTN_A, lambda: f"×/A {get_btn_names()[4]}"),
        ]
        for r, c, bit, fn in face:
            lbl = QLabel()
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setFixedHeight(24)
            dg.addWidget(lbl, r, c)
            self._register_lamp(bit, lbl, "face", fn)
        mid = QLabel("◇")
        mid.setAlignment(Qt.AlignCenter)
        mid.setStyleSheet(f"color:{BORDER}; font-size:12px;")
        dg.addWidget(mid, 1, 1)
        v.addLayout(dg)

        aux = QHBoxLayout()
        aux.setSpacing(4)
        for bit, text in [(BTN_LS, "L3"), (BTN_BACK, "SHR"), (BTN_START, "OPT"), (BTN_RS, "R3")]:
            lbl = QLabel(text)
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setFixedHeight(19)
            aux.addWidget(lbl)
            self._register_lamp(bit, lbl, "aux")
        v.addLayout(aux)
        return w

    def _build_pad6_page(self):
        """天面6ボタン（2×3 ファイティングコマンダー系）＋肩L1/L2＋L3/R3。"""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)

        sh = QHBoxLayout()
        sh.setSpacing(4)
        for bit, text in [(BTN_LT, "L2/LT"), (BTN_LB, "L1/LB"), (BTN_LS, "L3"), (BTN_RS, "R3")]:
            lbl = QLabel(text)
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setFixedHeight(21)
            sh.addWidget(lbl)
            self._register_lamp(bit, lbl, "shoulder")
        v.addLayout(sh)

        fg = QGridLayout()
        fg.setContentsMargins(6, 0, 6, 0)
        fg.setSpacing(4)
        face6 = [
            (0, 0, BTN_X,  lambda: f"□ {get_btn_names()[0]}"),
            (0, 1, BTN_Y,  lambda: f"△ {get_btn_names()[1]}"),
            (0, 2, BTN_RB, lambda: f"R1 {get_btn_names()[2]}"),
            (1, 0, BTN_A,  lambda: f"× {get_btn_names()[4]}"),
            (1, 1, BTN_B,  lambda: f"○ {get_btn_names()[5]}"),
            (1, 2, BTN_RT, lambda: f"R2 {get_btn_names()[6]}"),
        ]
        for r, c, bit, fn in face6:
            lbl = QLabel()
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setFixedHeight(26)
            fg.addWidget(lbl, r, c)
            self._register_lamp(bit, lbl, "face", fn)
        v.addLayout(fg)

        aux = QHBoxLayout()
        aux.setSpacing(4)
        for bit, text in [(BTN_BACK, "SHR"), (BTN_START, "OPT")]:
            lbl = QLabel(text)
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setFixedHeight(19)
            aux.addWidget(lbl)
            self._register_lamp(bit, lbl, "aux")
        v.addLayout(aux)
        return w

    def set_mode(self, mode):
        if mode == "pad":
            mode = "pad4"
        mode = mode if mode in ("stick", "leverless", "pad4", "pad6") else "stick"
        self._mode = mode
        if mode == "pad4":
            self.stack.setCurrentIndex(1)
        elif mode == "pad6":
            self.stack.setCurrentIndex(2)
        else:
            self.stack.setCurrentIndex(0)
        self.retranslate()

    def retranslate(self):
        for lbl, fn in self._label_updaters:
            lbl.setText(fn())
        if self._mode == "pad4":
            self.lbl_title.setText(tr("mode_pad4"))
        elif self._mode == "pad6":
            self.lbl_title.setText(tr("mode_pad6"))
        elif self._mode == "leverless":
            self.lbl_title.setText(tr("mode_leverless"))
        else:
            self.lbl_title.setText(tr("mode_stick"))
        self._render_sync(self._last_sync)

    def _render_sync(self, combo_sync):
        if combo_sync is None:
            self.lbl_sync.setText(tr("sync_hint"))
            self.lbl_sync.setStyleSheet(f"color:{TEXT_MUTED}; font-size:11px;")
            return
        key, b1, b2, diff, ok = combo_sync
        name = f"{tr(key)} ({get_button_label(b1)}+{get_button_label(b2)})"
        mark = tr("sync_ok") if ok else tr("sync_over")
        col = ACCENT_GREEN if ok else ACCENT_RED
        self.lbl_sync.setText(tr("sync_result", name=name, diff=diff, mark=mark))
        self.lbl_sync.setStyleSheet(f"color:{col}; font-weight:bold; font-size:11px;")

    def update_state(self, btn_mask, connected, combo_sync):
        eff = btn_mask if connected else 0
        if eff != self._last_mask:
            self._last_mask = eff
            for bit, items in self._lamps.items():
                on = bool(eff & bit)
                for lbl, kind in items:
                    if kind == "face":
                        rad, fs = 11, 10
                        on_bg, on_fg = ACCENT_CYAN, BG_MAIN
                    elif kind == "shoulder":
                        rad, fs = 6, 10
                        on_bg, on_fg = ACCENT_BLUE, "white"
                    elif kind == "aux":
                        rad, fs = 6, 9
                        on_bg, on_fg = ACCENT_PURPLE, "white"
                    else:
                        rad, fs = 10, 10
                        on_bg, on_fg = ACCENT_BLUE, "white"

                    if on:
                        lbl.setStyleSheet(
                            f"background:{on_bg}; color:{on_fg}; border:1px solid {on_bg};"
                            f"border-radius:{rad}px; font-weight:bold; font-size:{fs}px;")
                    else:
                        lbl.setStyleSheet(
                            f"background:{BG_INPUT}; color:{TEXT_MUTED}; border:1px solid {BORDER};"
                            f"border-radius:{rad}px; font-weight:bold; font-size:{fs}px;")
        if combo_sync != self._last_sync:
            self._last_sync = combo_sync
            self._render_sync(combo_sync)


class DirectionHeatmap(QFrame):
    """3×3 テンキー配列の8方向別 抜け診断ヒートマップ。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)

        self.lbl_hdr = QLabel(tr("heatmap_title"))
        self.lbl_hdr.setObjectName("secTitle")
        lay.addWidget(self.lbl_hdr)
        self._last_args = ({}, 0, 0, 0)

        grid = QGridLayout()
        grid.setSpacing(6)
        self._cells = {}
        layout_map = [
            (0, 0, 7), (0, 1, 8), (0, 2, 9),
            (1, 0, 4), (1, 1, 5), (1, 2, 6),
            (2, 0, 1), (2, 1, 2), (2, 2, 3),
        ]
        for r, c, num in layout_map:
            box = QFrame()
            box.setMinimumHeight(68)
            bl = QVBoxLayout(box)
            bl.setContentsMargins(6, 4, 6, 4)
            bl.setSpacing(1)
            l_top = QLabel(f"{NUMPAD_ARROWS[num]} ({num})" if num != 5 else tr("diag_all"))
            l_top.setAlignment(Qt.AlignCenter)
            l_mid = QLabel("-")
            l_mid.setAlignment(Qt.AlignCenter)
            l_bot = QLabel("")
            l_bot.setAlignment(Qt.AlignCenter)
            bl.addWidget(l_top)
            bl.addWidget(l_mid)
            bl.addWidget(l_bot)
            grid.addWidget(box, r, c)
            self._cells[num] = (box, l_top, l_mid, l_bot)
        lay.addLayout(grid)
        self.update_stats({}, 0, 0)

    def retranslate(self):
        self.lbl_hdr.setText(tr("heatmap_title"))
        self._cells[5][1].setText(tr("diag_all"))
        self.update_stats(*self._last_args)

    def update_stats(self, dir_stats, diag_total, diag_sub, diag_dropped=0):
        self._last_args = (dir_stats, diag_total, diag_sub, diag_dropped)
        for num in (1, 2, 3, 4, 6, 7, 8, 9):
            box, l_top, l_mid, l_bot = self._cells[num]
            st = dir_stats.get(num) or {}
            cnt = st.get("count", 0)
            drp = st.get("dropped_count", 0)
            sub = st.get("subframe_count", 0)
            min_ms = st.get("min_ms", 0.0)
            rate = st.get("drop_rate", 0.0)

            if cnt == 0:
                bg, bd, fg_mid = BG_INPUT, BORDER, TEXT_MUTED
                l_mid.setText(tr("count_zero"))
                l_bot.setText(tr("min_none"))
            else:
                if drp > 0:
                    bg, bd, fg_mid = "#3b1418", ACCENT_RED, ACCENT_RED
                elif sub > 0:
                    bg, bd, fg_mid = "#2d2310", ACCENT_AMBER, ACCENT_AMBER
                else:
                    bg, bd, fg_mid = "#13291d", ACCENT_GREEN, ACCENT_GREEN
                if drp > 0:
                    l_mid.setText(tr("hm_dropped", drp=drp, sub=sub, rate=rate))
                else:
                    l_mid.setText(tr("hm_sub", sub=sub, cnt=cnt, rate=rate))
                l_bot.setText(tr("hm_min_avg", min=min_ms, avg=st.get("avg_ms", 0.0)))

            box.setStyleSheet(f"QFrame {{ background:{bg}; border:1px solid {bd}; border-radius:7px; }}")
            l_top.setStyleSheet(f"color:{TEXT_MAIN}; font-weight:bold; font-size:12px; border:none; background:transparent;")
            l_mid.setStyleSheet(f"color:{fg_mid}; font-weight:bold; font-size:10px; border:none; background:transparent;")
            l_bot.setStyleSheet(f"color:{TEXT_MUTED}; font-size:10px; border:none; background:transparent;")

        # 中央セル（斜め 1/3/7/9 の総合）
        box, l_top, l_mid, l_bot = self._cells[5]
        if diag_total == 0:
            bg, bd, fg = BG_MAIN, BORDER, TEXT_MUTED
            l_mid.setText(tr("wait_data"))
            l_bot.setText(tr("diag_sub_hint"))
        else:
            dr = diag_sub / diag_total * 100.0
            if diag_dropped > 0:
                bg, bd, fg = "#3b1418", ACCENT_RED, ACCENT_RED
                l_mid.setText(tr("hm_diag_drop", drp=diag_dropped, sub=diag_sub))
            elif diag_sub > 0:
                bg, bd, fg = "#2d2310", ACCENT_AMBER, ACCENT_AMBER
                l_mid.setText(tr("hm_sub", sub=diag_sub, cnt=diag_total, rate=dr))
            else:
                bg, bd, fg = "#13291d", ACCENT_GREEN, ACCENT_GREEN
                l_mid.setText(f"0/{diag_total} (0%) ✔")
            l_bot.setText(tr("hm_diag_total", cnt=diag_total))
        box.setStyleSheet(f"QFrame {{ background:{bg}; border:1px solid {bd}; border-radius:7px; }}")
        l_top.setStyleSheet(f"color:{ACCENT_CYAN}; font-weight:bold; font-size:11px; border:none; background:transparent;")
        l_mid.setStyleSheet(f"color:{fg}; font-weight:bold; font-size:11px; border:none; background:transparent;")
        l_bot.setStyleSheet(f"color:{TEXT_MUTED}; font-size:10px; border:none; background:transparent;")


class _TimelineCanvas(QWidget):
    """Mountain-H 風の 60fps 読取点＋方向/ボタン入力帯（AC OFF 生入力 ＆ AC ON 仮想保持比較）を描画するキャンバス。"""

    pan_requested = Signal(float)   # delta_ms（負=過去へ、正=現在へ）
    zoom_requested = Signal(int)    # -1=拡大、+1=縮小

    def __init__(self, parent=None):
        super().__init__(parent)
        self._dirs = []
        self._btns = []
        self._ac_dirs = []
        self._ac_btns = []
        self._win_start = 0.0
        self._win_end = 166.67
        self._frame_ms = ONE_FRAME_MS
        self._phase_ms = 0.0
        self._show_ac = True
        self._ac_threshold_ms = DEFAULT_AC_THRESHOLD_MS
        self._is_stick_mode = True
        self._highlight_range = None   # (start_ms, end_ms) or None
        self._dragging = False
        self._drag_last_x = 0.0
        self.setFixedHeight(218)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.OpenHandCursor)
        self.setToolTip("左右ドラッグまたはマウスホイールで過去の波形へスクロールできます（Ctrl+ホイールで表示幅変更）")

    def set_data(self, dirs, btns, ac_dirs, ac_btns, win_start, win_end,
                 frame_ms, phase_ms, show_ac=True, ac_threshold_ms=DEFAULT_AC_THRESHOLD_MS,
                 highlight_range=None):
        self._dirs = dirs
        self._btns = btns
        self._ac_dirs = ac_dirs
        self._ac_btns = ac_btns
        self._win_start = win_start
        self._win_end = win_end
        self._frame_ms = max(1.0, frame_ms)
        self._phase_ms = phase_ms
        self._show_ac = bool(show_ac)
        self._ac_threshold_ms = float(ac_threshold_ms)
        self._highlight_range = highlight_range
        target_h = 218 if self._show_ac else 136
        if self.height() != target_h:
            self.setFixedHeight(target_h)
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._dragging = True
            self._drag_last_x = float(event.position().x())
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._dragging:
            x = float(event.position().x())
            dx = x - self._drag_last_x
            self._drag_last_x = x
            plot_w = max(20.0, self.width() - 90.0)
            span = max(1.0, self._win_end - self._win_start)
            delta_ms = -dx / plot_w * span
            if abs(delta_ms) > 0.01:
                self.pan_requested.emit(delta_ms)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._dragging:
            self._dragging = False
            self.setCursor(Qt.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        ang = event.angleDelta()
        if event.modifiers() & Qt.ControlModifier:
            if ang.y() != 0:
                self.zoom_requested.emit(-1 if ang.y() > 0 else 1)
                event.accept()
                return
        delta_px = ang.x() if ang.x() != 0 else ang.y()
        if delta_px != 0:
            steps = delta_px / 120.0
            span = max(1.0, self._win_end - self._win_start)
            # 上回転(正)=過去(左)へ、下回転(負)=最新(右)へ
            self.pan_requested.emit(-steps * span * 0.25)
            event.accept()
            return
        super().wheelEvent(event)

    @staticmethod
    def _dir_colors(direction, numpad, dur, frame_ms, dropped):
        if dropped:
            return QColor(248, 81, 73, 72), QColor(ACCENT_RED), QColor("#ff7b72")
        if is_diagonal(direction):
            if dur < frame_ms:
                return QColor(245, 158, 11, 68), QColor(ACCENT_AMBER), QColor("#fde68a")
            return QColor(56, 189, 248, 68), QColor(ACCENT_CYAN), QColor("#7dd3fc")
        if numpad in (2, 8):
            return QColor(46, 160, 67, 72), QColor(ACCENT_GREEN), QColor("#56d364")
        return QColor(47, 129, 247, 75), QColor(ACCENT_BLUE), QColor("#79c0ff")

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        if w < 40 or h < 40:
            return

        # キャンバス背景
        p.setBrush(QColor("#0b0f14"))
        p.setPen(QPen(QColor(BORDER), 1.0))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 6, 6)

        pad_l, pad_r = 72.0, 18.0
        plot_w = max(20.0, w - pad_l - pad_r)
        span = max(1.0, self._win_end - self._win_start)

        def x_of(t_ms):
            return pad_l + (t_ms - self._win_start) / span * plot_w

        y_top = 20.0
        # 上段: AC OFF（生入力）
        y_off_dir_top, y_off_dir_h = 26.0, 38.0
        y_off_dir_mid = y_off_dir_top + y_off_dir_h / 2.0
        y_off_btn_top, y_off_btn_h = 70.0, 24.0
        y_off_btn_mid = y_off_btn_top + y_off_btn_h / 2.0

        # 下段: AC ON（仮想保持シミュレーション）
        y_sep = 102.0
        y_ac_dir_top, y_ac_dir_h = 112.0, 38.0
        y_ac_dir_mid = y_ac_dir_top + y_ac_dir_h / 2.0
        y_ac_btn_top, y_ac_btn_h = 156.0, 24.0
        y_ac_btn_mid = y_ac_btn_top + y_ac_btn_h / 2.0
        y_axis = h - 18.0

        # AC ON エリア背景（Mountain-H 公式の赤枠 AC ON パネル風）
        if self._show_ac:
            ac_box = QRectF(4.0, y_sep + 2.0, w - 8.0, (y_axis - 4.0) - (y_sep + 2.0))
            p.setBrush(QColor(248, 81, 73, 18))
            p.setPen(QPen(QColor(248, 81, 73, 120), 1.2))
            p.drawRoundedRect(ac_box, 5, 5)

        # 履歴クリック・消失ジャンプ時の選択ハイライト帯
        if self._highlight_range is not None:
            hs, he = self._highlight_range
            if he > self._win_start and hs < self._win_end:
                hx0 = max(pad_l, x_of(hs))
                hx1 = min(w - pad_r, x_of(he))
                hw = max(6.0, hx1 - hx0)
                p.setBrush(QColor(56, 189, 248, 34))
                p.setPen(QPen(QColor(56, 189, 248, 170), 1.2))
                p.drawRect(QRectF(hx0, y_top, hw, y_axis - y_top - 2.0))

        f_small = QFont(self.font())
        f_small.setPointSize(8)
        f_badge = QFont(self.font())
        f_badge.setPointSize(7)
        f_badge.setBold(True)
        f_arrow = QFont(self.font())
        f_arrow.setBold(True)
        f_arrow.setPointSize(11)
        f_dur = QFont(self.font())
        f_dur.setPointSize(8)

        # 左側セクションバッジ＆トラック名
        p.setFont(f_badge)
        p.setBrush(QColor(BG_INPUT))
        p.setPen(QPen(QColor(BORDER), 1.0))
        p.drawRoundedRect(QRectF(7, y_off_dir_top + 2, 58, 16), 3, 3)
        p.setPen(QColor(TEXT_MUTED))
        p.drawText(QRectF(7, y_off_dir_top + 2, 58, 16), Qt.AlignCenter, "AC OFF")

        p.setFont(f_small)
        p.setPen(QColor(TEXT_MUTED))
        dir_lbl = tr("tl_track_lever") if self._is_stick_mode else tr("tl_track_dir")
        vdir_lbl = tr("tl_v_lever") if self._is_stick_mode else tr("tl_v_dir")
        p.drawText(QRectF(4, y_off_dir_top + 20, pad_l - 8, 18), Qt.AlignVCenter | Qt.AlignRight, dir_lbl)
        p.drawText(QRectF(4, y_off_btn_top, pad_l - 8, y_off_btn_h), Qt.AlignVCenter | Qt.AlignRight, tr("tl_track_btn"))

        if self._show_ac:
            p.setFont(f_badge)
            p.setBrush(QColor(248, 81, 73, 195))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(7, y_ac_dir_top + 2, 58, 16), 3, 3)
            p.setPen(QColor("white"))
            p.drawText(QRectF(7, y_ac_dir_top + 2, 58, 16), Qt.AlignCenter, "AC ON")

            p.setFont(f_small)
            p.setPen(QColor("#ff9b95"))
            p.drawText(QRectF(4, y_ac_dir_top + 20, pad_l - 8, 18), Qt.AlignVCenter | Qt.AlignRight, vdir_lbl)
            p.drawText(QRectF(4, y_ac_btn_top, pad_l - 8, y_ac_btn_h), Qt.AlignVCenter | Qt.AlignRight, tr("tl_v_btn"))

        # 中央ベースライン
        p.setPen(QPen(QColor(139, 148, 158, 70), 1.0))
        p.drawLine(QPointF(pad_l, y_off_dir_mid), QPointF(w - pad_r, y_off_dir_mid))
        p.drawLine(QPointF(pad_l, y_off_btn_mid), QPointF(w - pad_r, y_off_btn_mid))
        if self._show_ac:
            p.setPen(QPen(QColor(248, 81, 73, 70), 1.0))
            p.drawLine(QPointF(pad_l, y_ac_dir_mid), QPointF(w - pad_r, y_ac_dir_mid))
            p.drawLine(QPointF(pad_l, y_ac_btn_mid), QPointF(w - pad_r, y_ac_btn_mid))

        # 16.67ms 間隔の縦破線（ゲーム読取点）
        f_ms = self._frame_ms
        k0 = math.floor((self._win_start - self._phase_ms) / f_ms)
        k1 = math.ceil((self._win_end - self._phase_ms) / f_ms)
        tick_xs = []
        dash_pen = QPen(QColor(139, 148, 158, 95), 1.0, Qt.DashLine)
        for k in range(k0, k1 + 1):
            t = k * f_ms + self._phase_ms
            if t < self._win_start - 0.1 or t > self._win_end + 0.1:
                continue
            x = x_of(t)
            tick_xs.append((x, t - self._win_start))
            p.setPen(dash_pen)
            p.drawLine(QPointF(x, y_top), QPointF(x, y_axis - 2))

        # 読取ラベル & 時間目盛り
        p.setFont(f_small)
        min_gap_px = 46.0
        last_lbl_x = -999.0
        for x, rel_t in tick_xs:
            if x - last_lbl_x >= min_gap_px:
                last_lbl_x = x
                p.setPen(QColor(139, 148, 158, 165))
                p.drawText(QRectF(x - 20, 2, 40, 15), Qt.AlignCenter, tr("tl_read"))
                p.drawText(QRectF(x - 24, y_axis, 48, 16), Qt.AlignCenter, f"{rel_t:.1f}")

        # --- 上段: AC OFF レバー入力ブロック ---
        for seg in self._dirs:
            if seg.end_ms <= self._win_start or seg.start_ms >= self._win_end:
                continue
            x0 = max(pad_l, x_of(seg.start_ms))
            x1 = min(w - pad_r, x_of(seg.end_ms))
            bw = max(3.0, x1 - x0)
            dur = seg.end_ms - seg.start_ms
            hits = count_sampled_frames(seg.start_ms, seg.end_ms, f_ms, self._phase_ms)
            dropped = (hits == 0)
            fill, edge, txt_col = self._dir_colors(seg.direction, seg.numpad, dur, f_ms, dropped)

            rect = QRectF(x0, y_off_dir_top, bw, y_off_dir_h)
            p.setBrush(fill)
            p.setPen(QPen(edge, 1.8 if dropped else 1.2))
            p.drawRoundedRect(rect, 4, 4)

            if bw >= 18:
                p.setPen(txt_col)
                p.setFont(f_arrow)
                top_txt = f"✕{seg.label}" if (dropped and bw >= 34) else seg.label
                if bw >= 42:
                    p.drawText(QRectF(x0, y_off_dir_top + 1, bw, 20), Qt.AlignCenter, top_txt)
                    p.setFont(f_dur)
                    p.setPen(QColor(TEXT_MAIN if dropped else TEXT_MUTED))
                    p.drawText(QRectF(x0, y_off_dir_top + 20, bw, 15), Qt.AlignCenter, f"{dur:.1f}ms")
                else:
                    p.drawText(rect, Qt.AlignCenter, top_txt)

        # --- 上段: AC OFF ボタン押下ブロック ---
        for seg in self._btns:
            if seg.end_ms <= self._win_start or seg.start_ms >= self._win_end:
                continue
            x0 = max(pad_l, x_of(seg.start_ms))
            x1 = min(w - pad_r, x_of(seg.end_ms))
            bw = max(3.0, x1 - x0)
            dur = seg.end_ms - seg.start_ms
            hits = count_sampled_frames(seg.start_ms, seg.end_ms, f_ms, self._phase_ms)
            dropped = (hits == 0)

            fill = QColor(248, 81, 73, 80) if dropped else QColor(188, 140, 255, 72)
            edge = QColor(ACCENT_RED if dropped else ACCENT_PURPLE)
            rect = QRectF(x0, y_off_btn_top, bw, y_off_btn_h)
            p.setBrush(fill)
            p.setPen(QPen(edge, 1.6 if dropped else 1.1))
            p.drawRoundedRect(rect, 4, 4)
            if bw >= 22:
                p.setFont(f_dur)
                p.setPen(QColor("#ff7b72" if dropped else "#e2d4ff"))
                blbl = get_button_label(seg.btn_bit) or seg.label
                txt = f"{blbl} {dur:.0f}ms" if bw >= 62 else blbl
                p.drawText(rect, Qt.AlignCenter, txt)

        # --- 下段: AC ON 仮想シミュレーション（レバー＆ボタン） ---
        if self._show_ac:
            for sim in self._ac_dirs:
                if sim.ac_end_ms <= self._win_start or sim.sim_start_ms >= self._win_end:
                    continue
                if sim.ac_end_ms <= sim.sim_start_ms:
                    continue
                seg = sim.seg
                x0 = max(pad_l, x_of(sim.sim_start_ms))
                x_body = min(w - pad_r, x_of(sim.sim_end_ms))
                x_ac = min(w - pad_r, x_of(sim.ac_end_ms))
                bw_body = max(2.0, x_body - x0)
                bw_tot = max(3.0, x_ac - x0)
                dropped_ac = (sim.ac_hits == 0)

                if sim.ac_applied:
                    # Mountain-H 公式 AC ON 風：本体（深赤）＋右端に鮮やかな「AC」保持延長帯
                    body_fill = QColor(220, 48, 48, 95) if sim.orig_hits == 0 else QColor(245, 158, 11, 78)
                    body_edge = QColor("#ff5252" if sim.orig_hits == 0 else ACCENT_AMBER)
                    body_txt = QColor("#ff8a80" if sim.orig_hits == 0 else "#fde68a")
                    p.setBrush(body_fill)
                    p.setPen(QPen(body_edge, 1.4))
                    p.drawRoundedRect(QRectF(x0, y_ac_dir_top, bw_body, y_ac_dir_h), 3, 3)

                    ext_w = max(2.0, x_ac - x_body)
                    ext_rect = QRectF(x_body, y_ac_dir_top, ext_w, y_ac_dir_h)
                    p.setBrush(QColor(235, 45, 58, 185))
                    p.setPen(QPen(QColor("#ff6b6b"), 1.5))
                    p.drawRoundedRect(ext_rect, 3, 3)

                    if bw_body >= 16:
                        p.setPen(body_txt)
                        p.setFont(f_arrow)
                        p.drawText(QRectF(x0, y_ac_dir_top, bw_body, y_ac_dir_h), Qt.AlignCenter, seg.label)
                    if ext_w >= 18:
                        p.setPen(QColor("white"))
                        p.setFont(f_badge)
                        if ext_w >= 34:
                            p.drawText(QRectF(x_body, y_ac_dir_top + 4, ext_w, 16), Qt.AlignCenter, "AC")
                            p.drawText(QRectF(x_body, y_ac_dir_top + 19, ext_w, 15), Qt.AlignCenter, f"+{sim.ac_added_ms:.0f}")
                        else:
                            p.drawText(ext_rect, Qt.AlignCenter, "AC")
                else:
                    orig_dur = sim.orig_end_ms - sim.orig_start_ms
                    fill, edge, txt_col = self._dir_colors(seg.direction, seg.numpad, orig_dur, f_ms, dropped_ac)
                    pen = QPen(edge, 1.5 if dropped_ac else 1.2, Qt.DashLine if sim.excluded_short else Qt.SolidLine)
                    rect = QRectF(x0, y_ac_dir_top, bw_tot, y_ac_dir_h)
                    p.setBrush(fill)
                    p.setPen(pen)
                    p.drawRoundedRect(rect, 4, 4)
                    if bw_tot >= 18:
                        p.setPen(txt_col)
                        p.setFont(f_arrow)
                        top_txt = f"✕{seg.label}" if (dropped_ac and bw_tot >= 34) else seg.label
                        if bw_tot >= 42:
                            p.drawText(QRectF(x0, y_ac_dir_top + 1, bw_tot, 20), Qt.AlignCenter, top_txt)
                            p.setFont(f_dur)
                            sub_t = tr("tl_below_th") if (sim.excluded_short and dropped_ac) else f"{(sim.ac_end_ms - sim.sim_start_ms):.1f}ms"
                            p.setPen(QColor(TEXT_MAIN if dropped_ac else TEXT_MUTED))
                            p.drawText(QRectF(x0, y_ac_dir_top + 20, bw_tot, 15), Qt.AlignCenter, sub_t)
                        else:
                            p.drawText(rect, Qt.AlignCenter, top_txt)

            # 下段: AC ON ボタン帯
            for sim in self._ac_btns:
                if sim.ac_end_ms <= self._win_start or sim.sim_start_ms >= self._win_end:
                    continue
                if sim.ac_end_ms <= sim.sim_start_ms:
                    continue
                seg = sim.seg
                x0 = max(pad_l, x_of(sim.sim_start_ms))
                x_body = min(w - pad_r, x_of(sim.sim_end_ms))
                x_ac = min(w - pad_r, x_of(sim.ac_end_ms))
                bw_body = max(2.0, x_body - x0)
                bw_tot = max(3.0, x_ac - x0)
                dropped_ac = (sim.ac_hits == 0)

                if sim.ac_applied:
                    p.setBrush(QColor(188, 140, 255, 85))
                    p.setPen(QPen(QColor(ACCENT_PURPLE), 1.2))
                    p.drawRoundedRect(QRectF(x0, y_ac_btn_top, bw_body, y_ac_btn_h), 3, 3)

                    ext_w = max(2.0, x_ac - x_body)
                    p.setBrush(QColor(235, 45, 58, 185))
                    p.setPen(QPen(QColor("#ff6b6b"), 1.3))
                    p.drawRoundedRect(QRectF(x_body, y_ac_btn_top, ext_w, y_ac_btn_h), 3, 3)

                    if bw_body >= 20:
                        p.setFont(f_dur)
                        p.setPen(QColor("#e2d4ff"))
                        p.drawText(QRectF(x0, y_ac_btn_top, bw_body, y_ac_btn_h), Qt.AlignCenter, get_button_label(seg.btn_bit) or seg.label)
                    if ext_w >= 18:
                        p.setFont(f_badge)
                        p.setPen(QColor("white"))
                        p.drawText(QRectF(x_body, y_ac_btn_top, ext_w, y_ac_btn_h), Qt.AlignCenter, "AC")
                else:
                    fill = QColor(248, 81, 73, 78) if dropped_ac else QColor(188, 140, 255, 72)
                    edge = QColor(ACCENT_RED if dropped_ac else ACCENT_PURPLE)
                    pen = QPen(edge, 1.5 if dropped_ac else 1.1, Qt.DashLine if sim.excluded_short else Qt.SolidLine)
                    rect = QRectF(x0, y_ac_btn_top, bw_tot, y_ac_btn_h)
                    p.setBrush(fill)
                    p.setPen(pen)
                    p.drawRoundedRect(rect, 4, 4)
                    if bw_tot >= 22:
                        p.setFont(f_dur)
                        p.setPen(QColor("#ff7b72" if dropped_ac else "#e2d4ff"))
                        p.drawText(rect, Qt.AlignCenter, get_button_label(seg.btn_bit) or seg.label)

        # 読取点の白丸（●）を最前面に描画
        for x, _ in tick_xs:
            p.setPen(QPen(QColor("#0b0f14"), 1.5))
            p.setBrush(QColor("#e6edf3"))
            p.drawEllipse(QPointF(x, y_off_dir_mid), 3.1, 3.1)
            p.drawEllipse(QPointF(x, y_off_btn_mid), 2.3, 2.3)
            if self._show_ac:
                p.drawEllipse(QPointF(x, y_ac_dir_mid), 3.1, 3.1)
                p.drawEllipse(QPointF(x, y_ac_btn_mid), 2.3, 2.3)


class TimelineWidget(QFrame):
    """Mountain-H 風 60fps 読取タイムライン＋AC OFF/ON 仮想保持比較＋過去スクロール＆ジャンプ。"""

    ac_threshold_changed = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self._frozen = False
        self._follow_live = True
        self._view_end_ms = 166.67
        self._data_min_ms = 0.0
        self._data_max_ms = 166.67
        self._highlight_range = None
        self._phase_ms = 0.0
        self._window_ms = 166.67   # 10F デフォルト
        self._show_ac = True
        self._ac_threshold_ms = DEFAULT_AC_THRESHOLD_MS
        self._cached_snap = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)

        # ヘッダー行（タイトル・AC比較ON/OFF・AC閾値・ズーム・位相スライダー・一時停止）
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        self.lbl_tl_title = QLabel()
        self.lbl_tl_title.setObjectName("secTitle")
        hdr.addWidget(self.lbl_tl_title)
        hdr.addStretch()

        self.chk_show_ac = QCheckBox()
        self.chk_show_ac.setChecked(True)
        self.chk_show_ac.toggled.connect(self._on_show_ac_toggled)
        hdr.addWidget(self.chk_show_ac)

        self.lbl_ac_th_cap = QLabel()
        hdr.addWidget(self.lbl_ac_th_cap)
        self.spin_ac_thresh = QDoubleSpinBox()
        self.spin_ac_thresh.setRange(1.0, 16.0)
        self.spin_ac_thresh.setSingleStep(0.5)
        self.spin_ac_thresh.setDecimals(1)
        self.spin_ac_thresh.setSuffix(" ms")
        self.spin_ac_thresh.setValue(DEFAULT_AC_THRESHOLD_MS)
        self.spin_ac_thresh.setFixedWidth(82)
        self.spin_ac_thresh.valueChanged.connect(self._on_ac_thresh_changed)
        hdr.addWidget(self.spin_ac_thresh)

        self.lbl_zoom_cap = QLabel()
        hdr.addWidget(self.lbl_zoom_cap)
        self.combo_zoom = QComboBox()
        self.combo_zoom.addItem("6 F (100ms)", 100.0)
        self.combo_zoom.addItem("10 F (167ms)", 166.67)
        self.combo_zoom.addItem("20 F (333ms)", 333.33)
        self.combo_zoom.addItem("40 F (667ms)", 666.67)
        self.combo_zoom.setCurrentIndex(1)
        self.combo_zoom.currentIndexChanged.connect(self._on_zoom_changed)
        hdr.addWidget(self.combo_zoom)

        self.lbl_phase = QLabel()
        self.lbl_phase.setObjectName("mutedText")
        self.lbl_phase.setMinimumWidth(98)
        hdr.addWidget(self.lbl_phase)

        self.slider_phase = QSlider(Qt.Horizontal)
        self.slider_phase.setRange(0, 166)  # 0.0 .. 16.6 ms
        self.slider_phase.setFixedWidth(105)
        self.slider_phase.valueChanged.connect(self._on_phase_changed)
        hdr.addWidget(self.slider_phase)

        self.btn_freeze = QPushButton()
        self.btn_freeze.setCheckable(True)
        self.btn_freeze.toggled.connect(self._on_freeze_toggled)
        hdr.addWidget(self.btn_freeze)
        lay.addLayout(hdr)

        # AC 仮想シミュレーション集計バー（セッション全体の定量的効果）
        self.ac_bar = QFrame()
        self.ac_bar.setStyleSheet(
            f"QFrame {{ background:#1a1316; border:1px solid rgba(248, 81, 73, 0.45); border-radius:6px; }}"
        )
        ab = QHBoxLayout(self.ac_bar)
        ab.setContentsMargins(10, 5, 10, 5)
        ab.setSpacing(14)

        self.lbl_ab_tag = QLabel()
        self.lbl_ab_tag.setStyleSheet(
            "background:#d9303b; color:white; font-weight:bold; font-size:10px; border-radius:4px; padding:2px 6px;"
        )
        ab.addWidget(self.lbl_ab_tag)

        self.lbl_ac_drop = QLabel("0F消失: 0 → 0回")
        self.lbl_ac_drop.setTextFormat(Qt.RichText)
        self.lbl_ac_drop.setStyleSheet(f"color:{TEXT_MAIN}; font-size:11px;")
        ab.addWidget(self.lbl_ac_drop)

        self.lbl_ac_sub = QLabel("1F未満(危険): 0 → 0回")
        self.lbl_ac_sub.setTextFormat(Qt.RichText)
        self.lbl_ac_sub.setStyleSheet(f"color:{TEXT_MAIN}; font-size:11px;")
        ab.addWidget(self.lbl_ac_sub)

        self.lbl_ac_excl = QLabel("閾値未満除外: 0回")
        self.lbl_ac_excl.setTextFormat(Qt.RichText)
        self.lbl_ac_excl.setStyleSheet(f"color:{TEXT_MUTED}; font-size:11px;")
        ab.addWidget(self.lbl_ac_excl)

        self.lbl_ac_delay = QLabel("仮想保持遅延: 平均 +0.0ms / 最大 +0.0ms")
        self.lbl_ac_delay.setTextFormat(Qt.RichText)
        self.lbl_ac_delay.setStyleSheet(f"color:{TEXT_MUTED}; font-size:11px;")
        ab.addWidget(self.lbl_ac_delay)
        ab.addStretch()
        lay.addWidget(self.ac_bar)

        # タイムライン本体（ドラッグ＆ホイールで過去スクロール可能）
        self.canvas = _TimelineCanvas()
        self.canvas.pan_requested.connect(self._on_canvas_pan)
        self.canvas.zoom_requested.connect(self._on_canvas_zoom)
        lay.addWidget(self.canvas)

        # 過去データ スクロール＆消失ジャンプバー
        nav = QHBoxLayout()
        nav.setSpacing(6)

        self.btn_prev_drop = QPushButton("◀ 前の消失")
        self.btn_prev_drop.setToolTip("現在の表示位置より過去にある 0F消失（認識不可）入力へジャンプします")
        self.btn_prev_drop.setFixedHeight(24)
        self.btn_prev_drop.setStyleSheet("padding:2px 8px; font-size:11px;")
        self.btn_prev_drop.clicked.connect(lambda: self._jump_dropped(-1))
        nav.addWidget(self.btn_prev_drop)

        self.btn_next_drop = QPushButton("次の消失 ▶")
        self.btn_next_drop.setToolTip("現在の表示位置より新しい 0F消失（認識不可）入力へジャンプします")
        self.btn_next_drop.setFixedHeight(24)
        self.btn_next_drop.setStyleSheet("padding:2px 8px; font-size:11px;")
        self.btn_next_drop.clicked.connect(lambda: self._jump_dropped(1))
        nav.addWidget(self.btn_next_drop)

        self.scroll_time = QScrollBar(Qt.Horizontal)
        self.scroll_time.setRange(0, 0)
        self.scroll_time.setFixedHeight(16)
        self.scroll_time.setToolTip("左右にスクロールして過去の波形を確認できます（右端で最新自動追従）")
        self.scroll_time.valueChanged.connect(self._on_scroll_changed)
        nav.addWidget(self.scroll_time, 1)

        self.lbl_pos = QLabel("LIVE (最新)")
        self.lbl_pos.setMinimumWidth(112)
        self.lbl_pos.setAlignment(Qt.AlignCenter)
        self.lbl_pos.setStyleSheet(f"color:{ACCENT_GREEN}; font-size:11px; font-weight:bold;")
        nav.addWidget(self.lbl_pos)

        self.btn_live = QPushButton("最新へ (LIVE)")
        self.btn_live.setFixedHeight(24)
        self.btn_live.setToolTip("最新の入力へ戻り、リアルタイム自動追従を再開します")
        self.btn_live.setStyleSheet("padding:2px 9px; font-size:11px;")
        self.btn_live.clicked.connect(self.return_to_live)
        nav.addWidget(self.btn_live)
        lay.addLayout(nav)

        # 下部 1行目：「AC OFF（生入力）でゲームに届く指令」
        bot_off = QHBoxLayout()
        bot_off.setSpacing(10)
        self.lbl_delivered = QLabel("AC OFF で届く指令: —（レバーやボタンを押すと表示されます）")
        self.lbl_delivered.setTextFormat(Qt.RichText)
        self.lbl_delivered.setStyleSheet(f"color:{TEXT_MAIN}; font-size:12px;")
        bot_off.addWidget(self.lbl_delivered, 1)

        self.lbl_verdict = QLabel("")
        self.lbl_verdict.setStyleSheet(f"color:{TEXT_MUTED}; font-size:11px; font-weight:bold;")
        bot_off.addWidget(self.lbl_verdict)
        lay.addLayout(bot_off)

        # 下部 2行目：「AC ON（仮想保持）でゲームに届く指令」
        self.ac_bot_wrap = QWidget()
        bot_ac = QHBoxLayout(self.ac_bot_wrap)
        bot_ac.setContentsMargins(0, 0, 0, 0)
        bot_ac.setSpacing(10)
        self.lbl_delivered_ac = QLabel("AC ON 仮想で届く指令: —")
        self.lbl_delivered_ac.setTextFormat(Qt.RichText)
        self.lbl_delivered_ac.setStyleSheet(f"color:{TEXT_MAIN}; font-size:12px;")
        bot_ac.addWidget(self.lbl_delivered_ac, 1)

        self.lbl_verdict_ac = QLabel("")
        self.lbl_verdict_ac.setStyleSheet(f"color:{TEXT_MUTED}; font-size:11px; font-weight:bold;")
        bot_ac.addWidget(self.lbl_verdict_ac)
        lay.addWidget(self.ac_bot_wrap)
        self.retranslate()

    def retranslate(self):
        self.lbl_tl_title.setText(tr("tl_title"))
        self.chk_show_ac.setText(tr("tl_show_ac"))
        self.lbl_ac_th_cap.setText(tr("tl_ac_th"))
        self.lbl_zoom_cap.setText(tr("tl_zoom"))
        self.lbl_phase.setText(tr("tl_phase", ms=self._phase_ms))
        self.btn_freeze.setText(tr("tl_resume") if self._frozen else tr("tl_pause"))
        self.lbl_ab_tag.setText(tr("tl_ac_tag"))
        self.btn_prev_drop.setText(tr("tl_prev_drop"))
        self.btn_next_drop.setText(tr("tl_next_drop"))
        self.btn_live.setText(tr("tl_live_btn"))
        self._update_nav_controls()
        if self._cached_snap:
            self._redraw()
        else:
            self.lbl_delivered.setText(f'<span style="color:{TEXT_MUTED};">{tr("tl_off_empty")}</span>')
            self.lbl_delivered_ac.setText(f'<span style="color:{TEXT_MUTED};">{tr("tl_ac_empty", th=self._ac_threshold_ms)}</span>')
            self._update_ac_summary_bar({})
            self.canvas.update()

    def set_ac_threshold(self, val):
        self.spin_ac_thresh.blockSignals(True)
        self.spin_ac_thresh.setValue(float(val))
        self.spin_ac_thresh.blockSignals(False)
        self._ac_threshold_ms = float(self.spin_ac_thresh.value())
        self._redraw()

    def set_mode(self, mode):
        self.canvas._is_stick_mode = (mode == "stick")
        self.canvas.update()

    def return_to_live(self):
        self._follow_live = True
        self._highlight_range = None
        if self._frozen:
            self.btn_freeze.setChecked(False)
        self._redraw()

    def jump_to_time(self, start_ms, end_ms=None):
        """指定された時刻範囲（履歴テーブルのクリック等）を画面中央に表示するようジャンプする。"""
        if end_ms is None or end_ms < start_ms:
            end_ms = start_ms + 1.0
        center = (float(start_ms) + float(end_ms)) / 2.0
        self._follow_live = False
        self._view_end_ms = center + self._window_ms * 0.5
        self._highlight_range = (float(start_ms), float(end_ms))
        self._redraw()

    def reset_view(self):
        self._follow_live = True
        self._highlight_range = None
        self._data_min_ms = 0.0
        self._data_max_ms = self._window_ms
        self._view_end_ms = self._window_ms
        self.btn_freeze.setChecked(False)

    def _on_show_ac_toggled(self, on):
        self._show_ac = bool(on)
        self.ac_bar.setVisible(self._show_ac)
        self.ac_bot_wrap.setVisible(self._show_ac)
        self._redraw()

    def _on_ac_thresh_changed(self, val):
        self._ac_threshold_ms = float(val)
        self.ac_threshold_changed.emit(self._ac_threshold_ms)
        self._redraw()

    def _on_zoom_changed(self):
        old_center = self._view_end_ms - self._window_ms * 0.5
        self._window_ms = float(self.combo_zoom.currentData() or 166.67)
        if not self._follow_live:
            self._view_end_ms = old_center + self._window_ms * 0.5
        self._redraw()

    def _on_canvas_zoom(self, step):
        idx = self.combo_zoom.currentIndex() + int(step)
        idx = max(0, min(self.combo_zoom.count() - 1, idx))
        if idx != self.combo_zoom.currentIndex():
            self.combo_zoom.setCurrentIndex(idx)

    def _on_canvas_pan(self, delta_ms):
        min_end = self._data_min_ms + self._window_ms
        max_end = max(min_end, self._data_max_ms)
        new_end = max(min_end, min(max_end, self._view_end_ms + float(delta_ms)))
        self._view_end_ms = new_end
        self._highlight_range = None
        self._follow_live = (not self._frozen) and (new_end >= max_end - 2.0)
        self._redraw()

    def _on_scroll_changed(self, val):
        min_end = self._data_min_ms + self._window_ms
        max_end = max(min_end, self._data_max_ms)
        self._view_end_ms = max(min_end, min(max_end, float(val)))
        self._highlight_range = None
        self._follow_live = (not self._frozen) and (val >= int(round(max_end)) - 2)
        self._redraw()

    def _jump_dropped(self, direction):
        """記録済みタイムラインから現在位置の前/次にある 0F消失入力を探してジャンプする。"""
        snap = self._cached_snap
        if not snap:
            return
        frame_ms = float(snap.get("threshold_ms") or ONE_FRAME_MS)
        dropped = []
        for s in (snap.get("tl_dirs") or []):
            if count_sampled_frames(s.start_ms, s.end_ms, frame_ms, self._phase_ms) == 0:
                dropped.append((s.start_ms, s.end_ms))
        for s in (snap.get("tl_btns") or []):
            if count_sampled_frames(s.start_ms, s.end_ms, frame_ms, self._phase_ms) == 0:
                dropped.append((s.start_ms, s.end_ms))
        if not dropped:
            return
        dropped.sort(key=lambda x: x[0])

        cur_center = self._view_end_ms - self._window_ms * 0.5
        if direction < 0:
            cands = [d for d in dropped if (d[0] + d[1]) * 0.5 < cur_center - 4.0]
            target = cands[-1] if cands else dropped[0]
        else:
            cands = [d for d in dropped if (d[0] + d[1]) * 0.5 > cur_center + 4.0]
            target = cands[0] if cands else dropped[-1]
        self.jump_to_time(target[0], target[1])

    def _on_phase_changed(self, val):
        self._phase_ms = val / 10.0
        self.lbl_phase.setText(tr("tl_phase", ms=self._phase_ms))
        self._redraw()

    def _on_freeze_toggled(self, on):
        self._frozen = bool(on)
        self.btn_freeze.setText(tr("tl_resume") if on else tr("tl_pause"))
        if on:
            self._follow_live = False
            self.btn_freeze.setStyleSheet(
                f"background:{ACCENT_AMBER}; color:{BG_MAIN}; font-weight:bold; border:1px solid {ACCENT_AMBER}; border-radius:6px; padding:5px 11px;"
            )
        else:
            self.btn_freeze.setStyleSheet("")
        self._update_nav_controls()

    def update_timeline(self, analysis_snap):
        if self._frozen and self._cached_snap is not None:
            if analysis_snap and "ac_sim" in analysis_snap:
                self._cached_snap["ac_sim"] = analysis_snap["ac_sim"]
                self._update_ac_summary_bar(self._cached_snap)
            return
        self._cached_snap = analysis_snap
        self._redraw()

    def refresh_ac_summary(self, ac_sim):
        if self._cached_snap is not None:
            self._cached_snap["ac_sim"] = ac_sim
            self._update_ac_summary_bar(self._cached_snap)

    def _update_nav_controls(self):
        min_end = self._data_min_ms + self._window_ms
        max_end = max(min_end, self._data_max_ms)
        i_min = int(round(min_end))
        i_max = int(round(max_end))
        i_val = max(i_min, min(i_max, int(round(self._view_end_ms))))

        self.scroll_time.blockSignals(True)
        self.scroll_time.setRange(i_min, i_max)
        self.scroll_time.setPageStep(max(10, int(round(self._window_ms))))
        self.scroll_time.setSingleStep(17)
        self.scroll_time.setValue(i_val)
        self.scroll_time.blockSignals(False)

        lag_ms = max(0.0, max_end - self._view_end_ms)
        if self._follow_live and not self._frozen:
            self.lbl_pos.setText(tr("tl_live_badge"))
            self.lbl_pos.setStyleSheet(f"color:{ACCENT_GREEN}; font-size:11px; font-weight:bold;")
            self.btn_live.setStyleSheet("padding:2px 9px; font-size:11px;")
        else:
            if lag_ms >= 1000.0:
                lag_txt = tr("tl_lag_s", s=lag_ms / 1000.0)
            elif lag_ms >= 5.0:
                lag_txt = tr("tl_lag_ms", ms=lag_ms)
            else:
                lag_txt = tr("tl_paused_near")
            self.lbl_pos.setText(lag_txt)
            self.lbl_pos.setStyleSheet(f"color:{ACCENT_CYAN}; font-size:11px; font-weight:bold;")
            self.btn_live.setStyleSheet(
                f"background:{ACCENT_BLUE}; color:white; font-weight:bold; border:1px solid {ACCENT_BLUE}; border-radius:6px; padding:2px 9px; font-size:11px;"
            )

    def _update_ac_summary_bar(self, snap):
        ac = snap.get("ac_sim") or {}
        th = float(ac.get("ac_threshold_ms", self._ac_threshold_ms))
        o_drp = int(ac.get("orig_dropped", 0))
        a_drp = int(ac.get("ac_dropped", 0))
        r_drp = int(ac.get("rescued_dropped", 0))
        r_pct = float(ac.get("drop_rescue_pct", 0.0))

        o_sub = int(ac.get("orig_subframe", 0))
        a_sub = int(ac.get("ac_subframe", 0))
        r_sub = int(ac.get("rescued_subframe", 0))
        excl = int(ac.get("excluded_short", 0))
        avg_d = float(ac.get("avg_added_ms", 0.0))
        max_d = float(ac.get("max_added_ms", 0.0))
        exp_off = float(ac.get("expected_drops_off", 0.0))
        exp_on = float(ac.get("expected_drops_on", 0.0))

        if o_drp > 0:
            col_d = ACCENT_GREEN if r_drp > 0 else ACCENT_AMBER
            self.lbl_ac_drop.setText(tr("acbar_drop", cr=ACCENT_RED, cg=col_d, o=o_drp, a=a_drp, r=r_drp, p=r_pct))
        else:
            self.lbl_ac_drop.setText(tr("acbar_drop0", cg=ACCENT_GREEN))

        if o_sub > 0:
            self.lbl_ac_sub.setText(tr("acbar_sub", ca=ACCENT_AMBER, cc=ACCENT_CYAN, o=o_sub, a=a_sub, r=r_sub))
        else:
            self.lbl_ac_sub.setText(tr("acbar_sub0"))

        self.lbl_ac_excl.setText(tr("acbar_excl", th=th, cp=ACCENT_PURPLE if excl else TEXT_MUTED, e=excl))
        self.lbl_ac_delay.setText(tr("acbar_delay", eo=exp_off, ea=exp_on, cg=ACCENT_GREEN, avg=avg_d, mx=max_d))

    def _redraw(self):
        snap = self._cached_snap
        if not snap:
            return
        dirs = snap.get("tl_dirs") or []
        btns = snap.get("tl_btns") or []
        frame_ms = float(snap.get("threshold_ms") or ONE_FRAME_MS)
        anchor = float(snap.get("last_active_ms") or 0.0)
        ac_th = self._ac_threshold_ms

        # 記録済みデータの全時間範囲を計算
        starts = []
        ends = [anchor]
        if dirs:
            starts.append(dirs[0].start_ms)
            ends.append(dirs[-1].end_ms)
        if btns:
            starts.append(btns[0].start_ms)
            ends.append(btns[-1].end_ms)
        data_max = max(self._window_ms, max(ends) + 18.0)
        data_min = max(0.0, min(starts) - 18.0) if starts else 0.0
        self._data_min_ms = data_min
        self._data_max_ms = data_max

        min_end = data_min + self._window_ms
        max_end = max(min_end, data_max)
        if self._follow_live:
            self._view_end_ms = max_end
        else:
            self._view_end_ms = max(min_end, min(max_end, self._view_end_ms))

        win_end = self._view_end_ms
        win_start = win_end - self._window_ms

        self._update_nav_controls()
        self._update_ac_summary_bar(snap)

        # 表示範囲＋直前120msのルックバック分だけ切り出して高速に AC 仮想シミュレーションを実行
        slice_lo = win_start - 120.0
        slice_hi = win_end + 40.0
        near_dirs = [s for s in dirs if s.end_ms >= slice_lo and s.start_ms <= slice_hi]
        near_btns = [s for s in btns if s.end_ms >= slice_lo and s.start_ms <= slice_hi]

        ac_dirs = simulate_ac_segments(near_dirs, frame_ms, self._phase_ms, ac_th, sequential=True)
        ac_btns = simulate_ac_segments(near_btns, frame_ms, self._phase_ms, ac_th, sequential=False)

        self.canvas.set_data(
            near_dirs, near_btns, ac_dirs, ac_btns, win_start, win_end,
            frame_ms, self._phase_ms, show_ac=self._show_ac, ac_threshold_ms=ac_th,
            highlight_range=self._highlight_range,
        )

        # --- AC OFF でゲームに届く指令 ---
        vis_off = []
        for s in near_dirs:
            if s.end_ms > win_start and s.start_ms < win_end:
                hits = count_sampled_frames(s.start_ms, s.end_ms, frame_ms, self._phase_ms)
                vis_off.append((s.start_ms, "dir", s.label, s.end_ms - s.start_ms, hits))
        for s in near_btns:
            if s.end_ms > win_start and s.start_ms < win_end:
                hits = count_sampled_frames(s.start_ms, s.end_ms, frame_ms, self._phase_ms)
                vis_off.append((s.start_ms, "btn", get_button_label(s.btn_bit) or s.label, s.end_ms - s.start_ms, hits))
        vis_off.sort(key=lambda e: e[0])

        if not vis_off:
            msg_empty = tr("tl_off_empty_past") if (dirs or btns) else tr("tl_off_empty")
            self.lbl_delivered.setText(f'<span style="color:{TEXT_MUTED};">{msg_empty}</span>')
            self.lbl_verdict.setText("")
            self.lbl_delivered_ac.setText(f'<span style="color:{TEXT_MUTED};">{tr("tl_ac_empty", th=ac_th)}</span>')
            self.lbl_verdict_ac.setText("")
            return

        off_tokens = []
        off_dropped = []
        off_sub = 0
        for _t, kind, lbl, dur, hits in vis_off[-14:]:
            if hits == 0:
                off_dropped.append(lbl)
                off_tokens.append(f'<span style="color:{ACCENT_RED}; text-decoration:line-through; font-weight:bold;">{lbl}</span>')
            else:
                if dur < frame_ms:
                    off_sub += 1
                col = ACCENT_PURPLE if kind == "btn" else (ACCENT_AMBER if dur < frame_ms else TEXT_MAIN)
                off_tokens.append(f'<span style="color:{col}; font-weight:bold;">{lbl}</span>')

        self.lbl_delivered.setText(
            f'<span style="color:{TEXT_MUTED};">{tr("tl_off_hdr", ph=self._phase_ms)}</span>  '
            + ' <span style="color:#484f58;">›</span> '.join(off_tokens)
        )
        if off_dropped:
            uniq = " ".join(dict.fromkeys(off_dropped))
            self.lbl_verdict.setText(tr("tl_v_off_drop", u=uniq))
            self.lbl_verdict.setStyleSheet(f"color:{ACCENT_RED}; font-size:11px; font-weight:bold;")
        elif off_sub > 0:
            self.lbl_verdict.setText(tr("tl_v_off_sub"))
            self.lbl_verdict.setStyleSheet(f"color:{ACCENT_AMBER}; font-size:11px; font-weight:bold;")
        else:
            self.lbl_verdict.setText(tr("tl_v_off_ok"))
            self.lbl_verdict.setStyleSheet(f"color:{ACCENT_GREEN}; font-size:11px; font-weight:bold;")

        # --- AC ON 仮想でゲームに届く指令 ---
        vis_ac = []
        for sim in ac_dirs:
            if sim.ac_end_ms > win_start and sim.sim_start_ms < win_end:
                vis_ac.append((sim.sim_start_ms, "dir", sim))
        for sim in ac_btns:
            if sim.ac_end_ms > win_start and sim.sim_start_ms < win_end:
                vis_ac.append((sim.sim_start_ms, "btn", sim))
        vis_ac.sort(key=lambda e: e[0])

        ac_tokens = []
        ac_dropped = []
        ac_rescued = []
        ac_applied_cnt = 0
        ac_max_add = 0.0
        for _t, kind, sim in vis_ac[-14:]:
            lbl = (get_button_label(sim.seg.btn_bit) or sim.seg.label) if kind == "btn" else sim.seg.label
            if sim.ac_hits == 0:
                ac_dropped.append((lbl, sim.excluded_short))
                ac_tokens.append(f'<span style="color:{ACCENT_RED}; text-decoration:line-through; font-weight:bold;">{lbl}</span>')
            elif sim.ac_applied:
                ac_applied_cnt += 1
                if sim.ac_added_ms > ac_max_add:
                    ac_max_add = sim.ac_added_ms
                if sim.orig_hits == 0:
                    ac_rescued.append(lbl)
                    ac_tokens.append(
                        f'<span style="color:#ff6b6b; font-weight:bold;">{lbl}</span>'
                        f'<span style="background:#d9303b; color:white; font-size:9px; font-weight:bold;"> AC </span>'
                    )
                else:
                    ac_tokens.append(
                        f'<span style="color:{ACCENT_CYAN}; font-weight:bold;">{lbl}</span>'
                        f'<span style="color:#ff8a80; font-size:10px;">(+AC)</span>'
                    )
            else:
                col = ACCENT_PURPLE if kind == "btn" else TEXT_MAIN
                ac_tokens.append(f'<span style="color:{col}; font-weight:bold;">{lbl}</span>')

        self.lbl_delivered_ac.setText(
            f'<span style="color:#ff8a80; font-weight:bold;">{tr("tl_ac_hdr", th=ac_th)}</span>  '
            + ' <span style="color:#484f58;">›</span> '.join(ac_tokens)
        )
        if ac_rescued and not ac_dropped:
            uniq_r = " ".join(dict.fromkeys(ac_rescued))
            self.lbl_verdict_ac.setText(tr("tl_v_ac_rescued", u=uniq_r, m=ac_max_add))
            self.lbl_verdict_ac.setStyleSheet(f"color:{ACCENT_GREEN}; font-size:11px; font-weight:bold;")
        elif ac_rescued and ac_dropped:
            uniq_r = " ".join(dict.fromkeys(ac_rescued))
            self.lbl_verdict_ac.setText(tr("tl_v_ac_partial", u=uniq_r, th=ac_th, n=len(ac_dropped)))
            self.lbl_verdict_ac.setStyleSheet(f"color:{ACCENT_AMBER}; font-size:11px; font-weight:bold;")
        elif ac_dropped:
            excl_cnt = sum(1 for _, ex in ac_dropped if ex)
            if excl_cnt == len(ac_dropped):
                self.lbl_verdict_ac.setText(tr("tl_v_ac_excl", th=ac_th, n=excl_cnt))
                self.lbl_verdict_ac.setStyleSheet(f"color:{ACCENT_PURPLE}; font-size:11px; font-weight:bold;")
            else:
                self.lbl_verdict_ac.setText(tr("tl_v_ac_drop", n=len(ac_dropped)))
                self.lbl_verdict_ac.setStyleSheet(f"color:{ACCENT_RED}; font-size:11px; font-weight:bold;")
        elif ac_applied_cnt > 0:
            self.lbl_verdict_ac.setText(tr("tl_v_ac_guard", m=ac_max_add))
            self.lbl_verdict_ac.setStyleSheet(f"color:{ACCENT_CYAN}; font-size:11px; font-weight:bold;")
        else:
            self.lbl_verdict_ac.setText(tr("tl_v_ac_ok"))
            self.lbl_verdict_ac.setStyleSheet(f"color:{ACCENT_GREEN}; font-size:11px; font-weight:bold;")
