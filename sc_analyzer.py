"""アケコン入力抜け・チャタリング・60fps仮想サンプリング（認識不可判定）・ボタン単体計測・タイムライン記録エンジン。"""
from collections import deque
from dataclasses import dataclass
import datetime
import math

from sc_input import (
    DIR_NONE, BTN_X, BTN_Y, BTN_RB, BTN_LB, BTN_A, BTN_B, BTN_RT, BTN_LT,
    BUTTON_META, dir_to_numpad, dir_to_arrow, is_diagonal, buttons_label, get_button_label,
)
from sc_i18n import tr

ONE_FRAME_MS = 1000.0 / 60.0  # 16.6667 ms
DEFAULT_AC_THRESHOLD_MS = 9.0  # Mountain-H 公式初期値: 9ms 未満は意図しない瞬間入力として除外
AC_HOLD_MARGIN_MS = 0.2        # 確実に次の 60fps 読取点を跨ぐための微小マージン

# 主要同時押し（投げ・パリィ・インパクト）
COMBO_PAIRS = [
    (BTN_X, BTN_A, "combo_throw"),
    (BTN_Y, BTN_B, "combo_parry"),
    (BTN_RB, BTN_RT, "combo_di"),
]
PUNCH_MASK = BTN_X | BTN_Y | BTN_RB
TRACKED_BUTTONS = [(bit, label) for bit, label, _ in BUTTON_META[:10]]


def count_sampled_frames(start_ms, end_ms, frame_ms=ONE_FRAME_MS, phase_ms=0.0):
    """60fps（frame_ms 周期、位相 phase_ms）のサンプリング点が区間 [start_ms, end_ms) に何回含まれるかを返す。
    0 回なら、読み取りの隙間にすっぽり落ちてゲーム側で「認識不可（0F消失）」になったことを意味する。
    """
    if end_ms <= start_ms or frame_ms <= 0:
        return 0
    first_k = math.ceil((start_ms - phase_ms) / frame_ms)
    last_k = math.ceil((end_ms - phase_ms) / frame_ms) - 1
    return max(0, last_k - first_k + 1)


def drop_probability_pct(duration_ms, threshold_ms=ONE_FRAME_MS):
    """1F（threshold_ms）周期のサンプリングで読み取り漏れ（0F消失）が起きる理論確率（%）。"""
    if duration_ms >= threshold_ms or threshold_ms <= 0:
        return 0.0
    return max(0.0, min(100.0, (1.0 - duration_ms / threshold_ms) * 100.0))


@dataclass
class HistoryEntry:
    seq: int
    kind: str            # "direction" / "button"
    direction: int
    numpad: int
    arrow: str
    duration_ms: float
    frames: float
    sim_frames: int      # 60fps 仮想サンプリングで認識されたフレーム数（0 = スト6認識不可!）
    drop_prob: float     # 理論抜け確率（0.0 〜 100.0 %）
    buttons: int
    buttons_text: str
    status: str          # "dropped" / "chatter" / "subframe" / "tight" / "ok" / "neutral"
    timestamp: str
    start_ms: float = 0.0
    end_ms: float = 0.0


@dataclass
class TimelineSegment:
    kind: str            # "direction" / "button"
    start_ms: float
    end_ms: float
    direction: int = 0
    numpad: int = 5
    label: str = ""      # 矢印 or ボタン名
    btn_bit: int = 0     # ボタンビット（言語切替時に動的表示するため）


@dataclass
class SimulatedSegment:
    """Mountain-H 風 AC（保持・補完）を適用した仮想タイムライン要素。"""
    seg: TimelineSegment
    orig_start_ms: float
    orig_end_ms: float
    sim_start_ms: float
    sim_end_ms: float      # シフト後の生入力終了位置
    ac_end_ms: float       # AC 保持延長後の終了位置（未適用なら sim_end_ms）
    ac_applied: bool       # AC で 1F まで保持延長されたか
    ac_added_ms: float     # AC により追加された保持時間（ms）
    excluded_short: bool   # AC しきい値未満で対象外となった短入力か
    orig_hits: int
    ac_hits: int


def evaluate_ac_entry(duration_ms, sim_frames, frame_ms=ONE_FRAME_MS, ac_threshold_ms=DEFAULT_AC_THRESHOLD_MS):
    """単一入力に対して Mountain-H AC（保持処理）を適用した場合の仮想判定を返す。

    Returns:
        (code, added_ms)
        code:
          - "rescued":   AC OFF で 0F 消失だったが AC 保持で認識OK(1F) に救済
          - "secured":   1F 未満の危険入力だったが AC 保持で抜け率 0% 化
          - "excluded":  AC しきい値未満のため意図しない瞬間入力として対象外
          - "pass":      もともと 1F 以上でそのまま認識OK
    """
    if duration_ms >= frame_ms:
        return ("pass", 0.0)
    if duration_ms < ac_threshold_ms:
        return ("excluded", 0.0)
    added = max(0.0, (frame_ms + AC_HOLD_MARGIN_MS) - duration_ms)
    if sim_frames == 0:
        return ("rescued", added)
    return ("secured", added)


def simulate_ac_segments(segments, frame_ms=ONE_FRAME_MS, phase_ms=0.0,
                         ac_threshold_ms=DEFAULT_AC_THRESHOLD_MS, sequential=True):
    """TimelineSegment 列に Mountain-H 風 AC（しきい値以上の短入力を 1F まで保持）を適用する。

    - sequential=True（レバー方向）: 1本の入力チャンネルとして直前の AC 保持が終わるまで次方向を待機させる。
    - sequential=False（ボタン）: ボタン種別（label）ごとに独立チャンネルで AC 保持を適用する。
    """
    ordered = sorted(segments, key=lambda s: s.start_ms)
    out = []
    seq_cursor = -1e18
    chan_cursors = {}

    for seg in ordered:
        orig_start = float(seg.start_ms)
        orig_end = float(seg.end_ms)
        orig_dur = max(0.0, orig_end - orig_start)
        orig_hits = count_sampled_frames(orig_start, orig_end, frame_ms, phase_ms)

        prev_end = seq_cursor if sequential else chan_cursors.get(seg.label, -1e18)
        sim_start = max(orig_start, prev_end)

        if sim_start >= orig_end:
            # 直前の AC 保持中に押し終わってしまった極短入力
            sim_end = sim_start
            ac_end = sim_start
            ac_applied = False
            ac_added = 0.0
            excluded_short = (orig_dur < ac_threshold_ms)
            ac_hits = 0
        else:
            sim_end = orig_end
            eff_dur = sim_end - sim_start
            excluded_short = (orig_dur < frame_ms) and (orig_dur < ac_threshold_ms)
            if (orig_dur >= ac_threshold_ms) and (orig_dur < frame_ms) and (eff_dur < frame_ms + AC_HOLD_MARGIN_MS):
                ac_end = max(sim_end, sim_start + frame_ms + AC_HOLD_MARGIN_MS)
                ac_applied = (ac_end > sim_end + 0.05)
                ac_added = max(0.0, ac_end - sim_end)
            else:
                ac_end = sim_end
                ac_applied = False
                ac_added = 0.0
            ac_hits = count_sampled_frames(sim_start, ac_end, frame_ms, phase_ms)

        if sequential:
            seq_cursor = max(seq_cursor, ac_end)
        else:
            chan_cursors[seg.label] = max(prev_end, ac_end)

        out.append(SimulatedSegment(
            seg=seg,
            orig_start_ms=orig_start,
            orig_end_ms=orig_end,
            sim_start_ms=sim_start,
            sim_end_ms=sim_end,
            ac_end_ms=ac_end,
            ac_applied=ac_applied,
            ac_added_ms=ac_added,
            excluded_short=excluded_short,
            orig_hits=orig_hits,
            ac_hits=ac_hits,
        ))
    return out


@dataclass
class CommandCheck:
    seq: int
    name: str
    detail: str
    level: str           # "ok" / "warn" / "miss"
    timestamp: str


@dataclass
class DirStat:
    numpad: int
    count: int = 0
    dropped_count: int = 0     # 仮想60fpsで 0F（認識不可）になった回数
    subframe_count: int = 0    # 1F未満（抜け危険）だった回数
    chatter_count: int = 0
    min_ms: float = 0.0
    sum_ms: float = 0.0

    @property
    def avg_ms(self):
        return (self.sum_ms / self.count) if self.count else 0.0

    @property
    def drop_rate(self):
        return (self.subframe_count / self.count * 100.0) if self.count else 0.0


class InputAnalyzer:
    """1ms 単位で届く (direction, buttons, now_ms) から方向＆ボタンの抜け・認識不可・タイムラインを解析する。"""

    def __init__(self, threshold_ms=ONE_FRAME_MS, chatter_ms=5.0,
                 ac_threshold_ms=DEFAULT_AC_THRESHOLD_MS, max_history=500):
        self.threshold_ms = float(threshold_ms)
        self.chatter_ms = float(chatter_ms)
        self.ac_threshold_ms = float(ac_threshold_ms)
        self.max_history = max_history

        self._cur_dir = DIR_NONE
        self._cur_dir_start_ms = -1.0
        self._cur_dir_btns = 0
        self._prev_btns = 0
        self._btn_pressed_at = {}       # bit -> press start now_ms

        self._seq = 0
        self._cmd_seq = 0
        self.history = deque(maxlen=max_history)
        self.recent_dirs = deque(maxlen=8)  # [(numpad, start_ms, end_ms, dur_ms, sim_frames, drop_prob)]
        self.commands = deque(maxlen=16)

        # Mountain-H 風タイムライン用リングバッファ（過去スクロール閲覧用に最大2000件保持）
        self.tl_dirs = deque(maxlen=2000)   # TimelineSegment (direction)
        self.tl_btns = deque(maxlen=2000)   # TimelineSegment (button)
        self.last_active_ms = 0.0           # 最後に方向またはボタンが動いた時刻（自動ホールド表示の基準）

        self.last_combo_sync = None         # (label, diff_ms, ok)
        self.last_alert_ms = -1e9
        self.last_alert_dropped = False

        self.dir_stats = {n: DirStat(n) for n in (1, 2, 3, 4, 6, 7, 8, 9)}
        self.total_inputs = 0
        self.dropped_inputs = 0
        self.subframe_inputs = 0
        self.chatter_inputs = 0
        self.btn_total_inputs = 0
        self.btn_dropped_inputs = 0
        self.diag_inputs = 0
        self.diag_subframe_inputs = 0
        self.diag_dropped_inputs = 0
        # AC 仮想シミュレーション再計算用：1F未満の入力履歴 (kind, dur_ms, sim_frames, is_diag)
        self._subframe_events = []

    def set_thresholds(self, threshold_ms=None, chatter_ms=None, ac_threshold_ms=None):
        if threshold_ms is not None:
            self.threshold_ms = max(1.0, min(50.0, float(threshold_ms)))
        if chatter_ms is not None:
            self.chatter_ms = max(0.5, min(20.0, float(chatter_ms)))
        if ac_threshold_ms is not None:
            self.ac_threshold_ms = max(1.0, min(16.0, float(ac_threshold_ms)))

    def reset_live(self, now_ms=0.0, direction=DIR_NONE, buttons=0):
        self._cur_dir = direction
        self._cur_dir_start_ms = now_ms
        self._cur_dir_btns = buttons
        self._prev_btns = buttons
        self._btn_pressed_at.clear()
        for bit, _ in TRACKED_BUTTONS:
            if buttons & bit:
                self._btn_pressed_at[bit] = now_ms

    def reset_stats(self):
        self.history.clear()
        self.recent_dirs.clear()
        self.commands.clear()
        self.tl_dirs.clear()
        self.tl_btns.clear()
        self.last_active_ms = 0.0
        self.last_combo_sync = None
        self.last_alert_ms = -1e9
        self.last_alert_dropped = False
        self.dir_stats = {n: DirStat(n) for n in (1, 2, 3, 4, 6, 7, 8, 9)}
        self.total_inputs = 0
        self.dropped_inputs = 0
        self.subframe_inputs = 0
        self.chatter_inputs = 0
        self.btn_total_inputs = 0
        self.btn_dropped_inputs = 0
        self.diag_inputs = 0
        self.diag_subframe_inputs = 0
        self.diag_dropped_inputs = 0
        self._subframe_events.clear()

    def update(self, direction, buttons, now_ms):
        if self._cur_dir_start_ms < 0:
            self.reset_live(now_ms, direction, buttons)
            return

        newly_pressed = buttons & ~self._prev_btns
        newly_released = self._prev_btns & ~buttons

        if newly_pressed:
            self._cur_dir_btns |= newly_pressed
            self.last_active_ms = now_ms
            self._track_button_press(newly_pressed, buttons, now_ms)
            if newly_pressed & PUNCH_MASK:
                self._check_missed_diagonal_on_punch(now_ms)

        if newly_released:
            self.last_active_ms = now_ms
            self._commit_released_buttons(newly_released, now_ms)

        self._prev_btns = buttons

        if direction != self._cur_dir:
            dur_ms = max(0.0, now_ms - self._cur_dir_start_ms)
            if self._cur_dir != DIR_NONE or direction != DIR_NONE:
                self.last_active_ms = now_ms
            self._commit_direction(self._cur_dir, dur_ms, self._cur_dir_btns, self._cur_dir_start_ms, now_ms)
            self._cur_dir = direction
            self._cur_dir_start_ms = now_ms
            self._cur_dir_btns = buttons
        elif direction != DIR_NONE or buttons != 0:
            self.last_active_ms = now_ms

    def _track_button_press(self, newly_pressed, all_buttons, now_ms):
        for bit, _ in TRACKED_BUTTONS:
            if newly_pressed & bit:
                self._btn_pressed_at[bit] = now_ms
        for b1, b2, key in COMBO_PAIRS:
            if (all_buttons & b1) and (all_buttons & b2) and (newly_pressed & (b1 | b2)):
                t1 = self._btn_pressed_at.get(b1)
                t2 = self._btn_pressed_at.get(b2)
                if t1 is not None and t2 is not None:
                    diff = abs(t1 - t2)
                    if diff <= 120.0:
                        self.last_combo_sync = (key, b1, b2, diff, diff < ONE_FRAME_MS)

    def _commit_released_buttons(self, newly_released, now_ms):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        for bit, label in TRACKED_BUTTONS:
            if not (newly_released & bit):
                continue
            start_ms = self._btn_pressed_at.pop(bit, None)
            if start_ms is None:
                continue
            dur_ms = max(0.0, now_ms - start_ms)
            frames = dur_ms / self.threshold_ms if self.threshold_ms > 0 else 0.0
            sim_frames = count_sampled_frames(start_ms, now_ms, self.threshold_ms)
            prob = drop_probability_pct(dur_ms, self.threshold_ms)

            dyn_label = get_button_label(bit)
            self.tl_btns.append(TimelineSegment(
                kind="button", start_ms=start_ms, end_ms=now_ms, label=dyn_label, btn_bit=bit,
            ))

            self.total_inputs += 1
            self.btn_total_inputs += 1
            is_chatter = dur_ms < self.chatter_ms
            is_subframe = dur_ms < self.threshold_ms
            is_dropped = is_subframe and (sim_frames == 0)

            if is_chatter:
                self.chatter_inputs += 1
            if is_subframe:
                self.subframe_inputs += 1
                self._subframe_events.append(("button", dur_ms, sim_frames, False))
            if is_dropped:
                self.dropped_inputs += 1
                self.btn_dropped_inputs += 1

            if is_dropped:
                status = "dropped"
                self.last_alert_ms = now_ms
                self.last_alert_dropped = True
            elif is_chatter:
                status = "chatter"
                self.last_alert_ms = now_ms
                self.last_alert_dropped = False
            elif is_subframe:
                status = "subframe"
                self.last_alert_ms = now_ms
                self.last_alert_dropped = False
            elif dur_ms < self.threshold_ms * 1.5:
                status = "tight"
            else:
                status = "ok"

            self._seq += 1
            self.history.appendleft(HistoryEntry(
                seq=self._seq,
                kind="button",
                direction=self._cur_dir,
                numpad=0,
                arrow="🔘",
                duration_ms=dur_ms,
                frames=frames,
                sim_frames=sim_frames,
                drop_prob=prob,
                buttons=bit,
                buttons_text=dyn_label,
                status=status,
                timestamp=ts,
                start_ms=start_ms,
                end_ms=now_ms,
            ))

    def _commit_direction(self, d, dur_ms, btns, start_ms, end_ms):
        num = dir_to_numpad(d)
        arrow = dir_to_arrow(d)
        frames = dur_ms / self.threshold_ms if self.threshold_ms > 0 else 0.0
        sim_frames = count_sampled_frames(start_ms, end_ms, self.threshold_ms)
        prob = drop_probability_pct(dur_ms, self.threshold_ms)
        ts = datetime.datetime.now().strftime("%H:%M:%S")

        if num != 5:
            self.tl_dirs.append(TimelineSegment(
                kind="direction", start_ms=start_ms, end_ms=end_ms,
                direction=d, numpad=num, label=arrow,
            ))

        if num == 5:
            status = "neutral"
        else:
            self.total_inputs += 1
            st = self.dir_stats[num]
            st.count += 1
            st.sum_ms += dur_ms
            st.min_ms = dur_ms if st.count == 1 else min(st.min_ms, dur_ms)

            diag = is_diagonal(d)
            if diag:
                self.diag_inputs += 1

            is_chatter = dur_ms < self.chatter_ms
            is_subframe = dur_ms < self.threshold_ms
            is_dropped = is_subframe and (sim_frames == 0)

            if is_chatter:
                self.chatter_inputs += 1
                st.chatter_count += 1
            if is_subframe:
                self.subframe_inputs += 1
                st.subframe_count += 1
                if diag:
                    self.diag_subframe_inputs += 1
                self._subframe_events.append(("direction", dur_ms, sim_frames, diag))
            if is_dropped:
                self.dropped_inputs += 1
                st.dropped_count += 1
                if diag:
                    self.diag_dropped_inputs += 1

            if is_dropped:
                status = "dropped"
                self.last_alert_ms = end_ms
                self.last_alert_dropped = True
            elif is_chatter:
                status = "chatter"
                self.last_alert_ms = end_ms
                self.last_alert_dropped = False
            elif is_subframe:
                status = "subframe"
                self.last_alert_ms = end_ms
                self.last_alert_dropped = False
            elif dur_ms < self.threshold_ms * 1.5:
                status = "tight"
            else:
                status = "ok"

            self.recent_dirs.append((num, start_ms, end_ms, dur_ms, sim_frames, prob))
            self._detect_commands()

        self._seq += 1
        self.history.appendleft(HistoryEntry(
            seq=self._seq,
            kind="direction",
            direction=d,
            numpad=num,
            arrow=arrow,
            duration_ms=dur_ms,
            frames=frames,
            sim_frames=sim_frames,
            drop_prob=prob,
            buttons=btns,
            buttons_text=buttons_label(btns),
            status=status,
            timestamp=ts,
            start_ms=start_ms,
            end_ms=end_ms,
        ))

    def _detect_commands(self):
        if len(self.recent_dirs) < 3:
            return
        r = list(self.recent_dirs)
        last3 = r[-3:]
        seq3 = tuple(x[0] for x in last3)
        span = last3[-1][2] - last3[0][1]
        if span > 450.0:
            return

        if len(r) >= 6:
            last6 = r[-6:]
            seq6 = tuple(x[0] for x in last6)
            if seq6 in ((2, 3, 6, 2, 3, 6), (2, 1, 4, 2, 1, 4)) and (last6[-1][2] - last6[0][1]) <= 750.0:
                diags = [last6[1], last6[4]]
                worst = min(diags, key=lambda x: x[3])
                side = "1P" if seq6[1] == 3 else "2P"
                if worst[4] == 0:
                    self._push_command(tr("cmd_sa", side=side), tr("cmd_sa_drop", ms=worst[3], p=worst[5]), "miss")
                elif worst[3] < self.threshold_ms:
                    self._push_command(tr("cmd_sa", side=side), tr("cmd_sa_warn", ms=worst[3], p=worst[5]), "warn")
                else:
                    self._push_command(tr("cmd_sa", side=side), tr("cmd_sa_ok", ms=worst[3]), "ok")
                return

        if seq3 in ((2, 3, 6), (2, 1, 4)):
            down_e, diag_e, fwd_e = last3[0], last3[1], last3[2]
            side = "1P 2→3→6" if seq3[1] == 3 else "2P 2→1→4"
            diag_num = seq3[1]
            if diag_e[4] == 0:
                self._push_command(tr("cmd_hadoken", side=side), tr("cmd_drop_diag", d=diag_num, ms=diag_e[3], p=diag_e[5]), "miss")
            elif diag_e[3] < self.threshold_ms:
                self._push_command(tr("cmd_hadoken", side=side), tr("cmd_warn_diag", d=diag_num, ms=diag_e[3], p=diag_e[5]), "warn")
            elif down_e[4] == 0 or fwd_e[4] == 0:
                bad = down_e if down_e[4] == 0 else fwd_e
                self._push_command(tr("cmd_hadoken", side=side), tr("cmd_drop_dir", d=bad[0], ms=bad[3], p=bad[5]), "miss")
            elif min(down_e[3], fwd_e[3]) < self.threshold_ms:
                bad = down_e if down_e[3] < fwd_e[3] else fwd_e
                self._push_command(tr("cmd_hadoken", side=side), tr("cmd_warn_dir", d=bad[0], ms=bad[3], p=bad[5]), "warn")
            else:
                self._push_command(tr("cmd_hadoken", side=side), tr("cmd_ok_3", a=down_e[3], b=diag_e[3], c=fwd_e[3]), "ok")
            return

        if seq3 in ((6, 2, 3), (4, 2, 1)):
            fwd_e, down_e, diag_e = last3[0], last3[1], last3[2]
            side = "1P 6→2→3" if seq3[2] == 3 else "2P 4→2→1"
            dropped = [e for e in last3 if e[4] == 0]
            if dropped:
                b = dropped[0]
                self._push_command(tr("cmd_dp", side=side), tr("cmd_drop_dir", d=b[0], ms=b[3], p=b[5]), "miss")
            else:
                worst = min(last3, key=lambda e: e[3])
                if worst[3] < self.threshold_ms:
                    self._push_command(tr("cmd_dp", side=side), tr("cmd_warn_dir", d=worst[0], ms=worst[3], p=worst[5]), "warn")
                else:
                    self._push_command(tr("cmd_dp", side=side), tr("cmd_ok_3", a=fwd_e[3], b=down_e[3], c=diag_e[3]), "ok")

    def _check_missed_diagonal_on_punch(self, now_ms):
        if not self.recent_dirs:
            return
        cur_num = dir_to_numpad(self._cur_dir)
        prev_num, _ps, prev_end, _pd, _sf, _pr = self.recent_dirs[-1]
        if (prev_num, cur_num) in ((2, 6), (2, 4)) and (now_ms - prev_end) <= 130.0:
            miss_diag = 3 if cur_num == 6 else 1
            self._push_command(
                tr("cmd_miss_diag_name", p=prev_num, c=cur_num),
                tr("cmd_miss_diag_detail", d=miss_diag),
                "miss",
            )

    def _push_command(self, name, detail, level):
        self._cmd_seq += 1
        self.commands.appendleft(CommandCheck(
            seq=self._cmd_seq,
            name=name,
            detail=detail,
            level=level,
            timestamp=datetime.datetime.now().strftime("%H:%M:%S"),
        ))

    def _compute_ac_summary(self):
        """現在の ac_threshold_ms で全セッションの AC 仮想シミュレーション集計を算出する。"""
        ac_th = self.ac_threshold_ms
        f_ms = self.threshold_ms
        rescued_dropped = 0
        rescued_subframe = 0
        excluded_short = 0
        excluded_dropped = 0
        diag_rescued_dropped = 0
        diag_rescued_sub = 0
        btn_rescued_dropped = 0
        added_sum = 0.0
        added_max = 0.0
        expected_drops_off = 0.0
        expected_drops_on = 0.0

        for kind, dur_ms, sim_frames, is_diag in self._subframe_events:
            prob = drop_probability_pct(dur_ms, f_ms) / 100.0
            expected_drops_off += prob
            if dur_ms >= ac_th:
                rescued_subframe += 1
                if is_diag:
                    diag_rescued_sub += 1
                added = max(0.0, (f_ms + AC_HOLD_MARGIN_MS) - dur_ms)
                added_sum += added
                if added > added_max:
                    added_max = added
                if sim_frames == 0:
                    rescued_dropped += 1
                    if is_diag:
                        diag_rescued_dropped += 1
                    if kind == "button":
                        btn_rescued_dropped += 1
            else:
                excluded_short += 1
                expected_drops_on += prob
                if sim_frames == 0:
                    excluded_dropped += 1

        remaining_dropped = max(0, self.dropped_inputs - rescued_dropped)
        remaining_subframe = max(0, self.subframe_inputs - rescued_subframe)
        drop_rescue_pct = (rescued_dropped / self.dropped_inputs * 100.0) if self.dropped_inputs else 0.0
        sub_rescue_pct = (rescued_subframe / self.subframe_inputs * 100.0) if self.subframe_inputs else 0.0
        avg_added = (added_sum / rescued_subframe) if rescued_subframe else 0.0

        return {
            "ac_threshold_ms": ac_th,
            "orig_dropped": self.dropped_inputs,
            "ac_dropped": remaining_dropped,
            "rescued_dropped": rescued_dropped,
            "drop_rescue_pct": drop_rescue_pct,
            "orig_subframe": self.subframe_inputs,
            "ac_subframe": remaining_subframe,
            "rescued_subframe": rescued_subframe,
            "sub_rescue_pct": sub_rescue_pct,
            "excluded_short": excluded_short,
            "excluded_dropped": excluded_dropped,
            "diag_rescued_dropped": diag_rescued_dropped,
            "diag_rescued_sub": diag_rescued_sub,
            "btn_rescued_dropped": btn_rescued_dropped,
            "avg_added_ms": avg_added,
            "max_added_ms": added_max,
            "expected_drops_off": expected_drops_off,
            "expected_drops_on": expected_drops_on,
        }

    def snapshot(self, now_ms=None):
        # 現在押下中の方向・ボタンもタイムラインにリアルタイム反映する
        live_dirs = list(self.tl_dirs)
        if now_ms is not None and self._cur_dir != DIR_NONE and self._cur_dir_start_ms >= 0:
            live_dirs.append(TimelineSegment(
                kind="direction",
                start_ms=self._cur_dir_start_ms,
                end_ms=max(now_ms, self._cur_dir_start_ms + 0.5),
                direction=self._cur_dir,
                numpad=dir_to_numpad(self._cur_dir),
                label=dir_to_arrow(self._cur_dir),
            ))
        live_btns = list(self.tl_btns)
        if now_ms is not None:
            for bit, label in TRACKED_BUTTONS:
                st_ms = self._btn_pressed_at.get(bit)
                if st_ms is not None:
                    live_btns.append(TimelineSegment(
                        kind="button",
                        start_ms=st_ms,
                        end_ms=max(now_ms, st_ms + 0.5),
                        label=get_button_label(bit),
                        btn_bit=bit,
                    ))

        return {
            "total_inputs": self.total_inputs,
            "dropped_inputs": self.dropped_inputs,
            "subframe_inputs": self.subframe_inputs,
            "chatter_inputs": self.chatter_inputs,
            "btn_total_inputs": self.btn_total_inputs,
            "btn_dropped_inputs": self.btn_dropped_inputs,
            "diag_inputs": self.diag_inputs,
            "diag_subframe_inputs": self.diag_subframe_inputs,
            "diag_dropped_inputs": self.diag_dropped_inputs,
            "threshold_ms": self.threshold_ms,
            "chatter_ms": self.chatter_ms,
            "ac_threshold_ms": self.ac_threshold_ms,
            "ac_sim": self._compute_ac_summary(),
            "last_alert_ms": self.last_alert_ms,
            "last_alert_dropped": self.last_alert_dropped,
            "last_combo_sync": self.last_combo_sync,
            "last_active_ms": self.last_active_ms,
            "tl_dirs": live_dirs,
            "tl_btns": live_btns,
            "dir_stats": {
                k: {
                    "count": v.count,
                    "dropped_count": v.dropped_count,
                    "subframe_count": v.subframe_count,
                    "chatter_count": v.chatter_count,
                    "min_ms": v.min_ms,
                    "avg_ms": v.avg_ms,
                    "drop_rate": v.drop_rate,
                }
                for k, v in self.dir_stats.items()
            },
            "history": list(self.history),
            "commands": list(self.commands),
        }
