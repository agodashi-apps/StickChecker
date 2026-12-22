"""アケコン入力チェッカー（StickChecker）メインアプリ。

完全読み取り専用（仮想ドライバ不要・入力加工なし・ゲームプロセス非接触）。
Brook P5 Plus（XInput / DirectInput HID）の 1000Hz 入力を計測し、
60fps 格闘ゲーム（スト6）で抜けやすい 1F（16.67ms）未満の入力やチャタリングをリアルタイム可視化する。
"""
import csv
import datetime
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import sys
import traceback
import webbrowser

from PySide6.QtCore import Qt, QTimer, QByteArray, QLockFile, QRectF, QPointF
from PySide6.QtGui import QColor, QIcon, QPalette, QPixmap, QPainter, QPainterPath, QPen, QFont
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QComboBox, QCheckBox, QDoubleSpinBox, QFrame, QDialog,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView, QPlainTextEdit,
    QFileDialog, QMessageBox, QListWidget, QListWidgetItem, QSizePolicy,
)

from app_info import APP_NAME, APP_TITLE, PRODUCT_NAME, COPYRIGHT
from sc_analyzer import (
    InputAnalyzer, ONE_FRAME_MS, DEFAULT_AC_THRESHOLD_MS, evaluate_ac_entry,
)
from sc_i18n import LANGUAGES, set_lang, get_lang, tr
from sc_input import PollingEngine, buttons_label, get_button_label
import sc_update
from sc_widgets import (
    StickVisualizer, ButtonPanel, DirectionHeatmap, TimelineWidget,
    BG_MAIN, BG_CARD, BG_INPUT, BORDER, TEXT_MAIN, TEXT_MUTED,
    ACCENT_BLUE, ACCENT_CYAN, ACCENT_GREEN, ACCENT_AMBER, ACCENT_RED, ACCENT_PURPLE,
)

APPDATA_DIR = os.path.join(os.environ.get("APPDATA", "."), APP_NAME)
SETTINGS_FILE = os.path.join(APPDATA_DIR, "settings.json")
LOG_DIR = os.path.join(APPDATA_DIR, "logs")
LOG_FILE = os.path.join(LOG_DIR, "app.log")
LOCK_FILE = os.path.join(APPDATA_DIR, "app.lock")

logger = logging.getLogger(APP_NAME)


def get_base_dir():
    if getattr(sys, "frozen", False):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))


def setup_logging():
    os.makedirs(LOG_DIR, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    fh = RotatingFileHandler(LOG_FILE, maxBytes=500_000, backupCount=2, encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)
    logger.setLevel(logging.INFO)


def load_settings():
    if not os.path.exists(SETTINGS_FILE):
        return {}
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_settings(data):
    try:
        os.makedirs(APPDATA_DIR, exist_ok=True)
        tmp = SETTINGS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, SETTINGS_FILE)
    except OSError:
        logger.exception("Failed to save settings")


def apply_dark_palette(app):
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(BG_MAIN))
    pal.setColor(QPalette.WindowText, QColor(TEXT_MAIN))
    pal.setColor(QPalette.Base, QColor(BG_MAIN))
    pal.setColor(QPalette.AlternateBase, QColor(BG_CARD))
    pal.setColor(QPalette.Text, QColor(TEXT_MAIN))
    pal.setColor(QPalette.Button, QColor(BG_INPUT))
    pal.setColor(QPalette.ButtonText, QColor(TEXT_MAIN))
    pal.setColor(QPalette.Highlight, QColor(ACCENT_BLUE))
    pal.setColor(QPalette.HighlightedText, QColor("white"))
    app.setPalette(pal)


ABOUT_LINKS = (
    ("web", "https://agodashi-apps.github.io/"),
    ("note", "https://note.com/agodashi_nabe"),
    ("x", "https://x.com/NewAgodashi"),
)


def make_about_link_pixmap(kind, size=16):
    dpr = 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(dpr * size / 16.0, dpr * size / 16.0)

    if kind == "web":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#2563eb"))
        p.drawRoundedRect(QRectF(0.5, 0.5, 15.0, 15.0), 3.5, 3.5)
        p.setPen(QPen(QColor("#ffffff"), 1.15))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(3.0, 3.0, 10.0, 10.0))
        p.drawEllipse(QRectF(5.6, 3.0, 4.8, 10.0))
        p.drawLine(QPointF(3.1, 8.0), QPointF(12.9, 8.0))
    elif kind == "note":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#41c9b4"))
        p.drawRoundedRect(QRectF(0.5, 0.5, 15.0, 15.0), 3.5, 3.5)
        p.setPen(QPen(QColor("#ffffff"), 2.1, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        path = QPainterPath()
        path.moveTo(4.7, 11.4)
        path.lineTo(4.7, 5.2)
        path.moveTo(4.7, 6.7)
        path.cubicTo(5.6, 5.1, 7.6, 4.9, 9.2, 5.2)
        path.cubicTo(10.7, 5.5, 11.3, 6.4, 11.3, 7.8)
        path.lineTo(11.3, 11.4)
        p.drawPath(path)
    elif kind == "x":
        p.setPen(QPen(QColor("#555555"), 0.8))
        p.setBrush(QColor("#111111"))
        p.drawRoundedRect(QRectF(0.5, 0.5, 15.0, 15.0), 3.5, 3.5)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ffffff"))
        bar = QPainterPath()
        bar.moveTo(3.6, 3.4)
        bar.lineTo(6.1, 3.4)
        bar.lineTo(12.4, 12.6)
        bar.lineTo(9.9, 12.6)
        bar.closeSubpath()
        p.drawPath(bar)
        p.setPen(QPen(QColor("#ffffff"), 1.35, Qt.SolidLine, Qt.FlatCap))
        p.drawLine(QPointF(11.9, 3.6), QPointF(4.1, 12.4))

    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def build_about_links_widget(parent=None, link_color="#60a5fa"):
    box = QWidget(parent)
    vbox = QVBoxLayout(box)
    vbox.setContentsMargins(0, 6, 0, 4)
    vbox.setSpacing(5)

    sep = QFrame(box)
    sep.setFrameShape(QFrame.HLine)
    sep.setStyleSheet(f"background:{BORDER}; max-height:1px; border:none;")
    vbox.addWidget(sep)

    for kind, url in ABOUT_LINKS:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(7)
        ico = QLabel(box)
        ico.setPixmap(make_about_link_pixmap(kind, 16))
        ico.setFixedSize(18, 18)
        ico.setAlignment(Qt.AlignCenter)
        row.addWidget(ico)

        lbl = QLabel(f'<a href="{url}" style="color:{link_color}; text-decoration:none;">{url}</a>', box)
        lbl.setOpenExternalLinks(True)
        lbl.setTextInteractionFlags(Qt.TextBrowserInteraction)
        lbl.setCursor(Qt.PointingHandCursor)
        row.addWidget(lbl, 1)
        vbox.addLayout(row)

    return box


class UpdateDialog(QDialog):
    def __init__(self, current_ver, new_ver, notes, url, on_skip=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("upd_title"))
        self.setMinimumWidth(420)
        self.setStyleSheet(
            f"QDialog, QWidget {{ background:{BG_MAIN}; color:{TEXT_MAIN}; font-family:'Yu Gothic UI','Segoe UI','Meiryo'; }}"
            f"QLabel {{ background:transparent; border:none; }}"
            f"QPlainTextEdit {{ background:{BG_CARD}; color:{TEXT_MAIN}; border:1px solid {BORDER}; border-radius:6px; padding:6px; }}"
            f"QPushButton {{ background:{BG_INPUT}; color:{TEXT_MAIN}; border:1px solid {BORDER}; border-radius:6px; padding:5px 12px; }}"
            f"QPushButton:hover {{ border-color:{ACCENT_BLUE}; }}"
            f"QPushButton#primaryBtn {{ background:{ACCENT_BLUE}; color:#ffffff; border:none; font-weight:bold; }}"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 16)
        layout.setSpacing(10)

        lbl = QLabel(tr("upd_available", ver=new_ver, cur=current_ver))
        lbl.setWordWrap(True)
        font = lbl.font()
        font.setBold(True)
        lbl.setFont(font)
        layout.addWidget(lbl)

        if notes:
            te = QPlainTextEdit(notes)
            te.setReadOnly(True)
            te.setMaximumHeight(160)
            layout.addWidget(te)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        if on_skip is not None:
            btn_skip = QPushButton(tr("upd_skip"))
            btn_skip.clicked.connect(lambda: (on_skip(), self.reject()))
            btn_row.addWidget(btn_skip)
        btn_row.addStretch()
        btn_open = QPushButton(tr("upd_open"))
        btn_open.setObjectName("primaryBtn")
        btn_open.clicked.connect(lambda: (webbrowser.open(url), self.accept()))
        btn_row.addWidget(btn_open)
        btn_close = QPushButton(tr("upd_close"))
        btn_close.clicked.connect(self.reject)
        btn_row.addWidget(btn_close)
        layout.addLayout(btn_row)


class AboutDialog(QDialog):
    def __init__(self, app_name, version, icon_path, on_check_update=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("about_title"))
        self.setStyleSheet(
            f"QDialog, QWidget {{ background:{BG_MAIN}; color:{TEXT_MAIN}; font-family:'Yu Gothic UI','Segoe UI','Meiryo'; }}"
            f"QLabel {{ background:transparent; border:none; }}"
            f"QPushButton {{ background:{BG_INPUT}; color:{TEXT_MAIN}; border:1px solid {BORDER}; border-radius:6px; padding:5px 14px; }}"
            f"QPushButton:hover {{ border-color:{ACCENT_BLUE}; }}"
        )

        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(20)

        icon_label = QLabel()
        if os.path.exists(icon_path):
            icon_label.setPixmap(QIcon(icon_path).pixmap(64, 64))
        layout.addWidget(icon_label, 0, Qt.AlignTop)

        text_layout = QVBoxLayout()
        name_label = QLabel(app_name)
        font = name_label.font()
        font.setPointSize(12)
        font.setBold(True)
        name_label.setFont(font)
        text_layout.addWidget(name_label)

        text_layout.addWidget(QLabel(f"{tr('about_ver')}: {version}"))

        copy_label = QLabel(f"{COPYRIGHT}\nAll rights reserved.")
        copy_label.setStyleSheet(f"color:{TEXT_MUTED};")
        text_layout.addWidget(copy_label)

        text_layout.addWidget(build_about_links_widget(self))
        text_layout.addStretch()

        btn_layout = QHBoxLayout()
        if on_check_update is not None:
            btn_upd = QPushButton(tr("upd_check_btn"))
            btn_upd.clicked.connect(lambda: (self.accept(), on_check_update()))
            btn_layout.addWidget(btn_upd)
        btn_layout.addStretch()
        btn_ok = QPushButton("OK")
        btn_ok.setFixedWidth(80)
        btn_ok.clicked.connect(self.accept)
        btn_layout.addWidget(btn_ok)
        text_layout.addLayout(btn_layout)

        layout.addLayout(text_layout)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.base_dir = get_base_dir()
        self.version = self._read_version()
        self.settings = load_settings()
        set_lang(self.settings.get("language", "ja"))

        self.analyzer = InputAnalyzer(
            threshold_ms=float(self.settings.get("threshold_ms", round(ONE_FRAME_MS, 2))),
            chatter_ms=float(self.settings.get("chatter_ms", 5.0)),
            ac_threshold_ms=float(self.settings.get("ac_threshold_ms", DEFAULT_AC_THRESHOLD_MS)),
        )
        self.engine = PollingEngine(self.analyzer)
        self._last_hist_seq = -1
        self._last_cmd_seq = -1
        self._last_snapshot = None
        self._rendered_rows = []
        self._init_done = False

        self.setWindowTitle(tr("win_title", ver=self.version))
        icon_path = os.path.join(self.base_dir, "img", "app.ico")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        self.resize(1310, 920)
        self.setMinimumSize(780, 720)

        self._build_ui()
        self._apply_style()
        self._load_ui_settings()
        self._retranslate_ui()
        self._refresh_devices()
        self._push_config()
        self._init_done = True

        self.engine.start()
        self._timer = QTimer(self)
        self._timer.setInterval(16)  # ~60fps UI更新
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

        # 更新チェック（GitHub Releases）
        self._update_told = ""
        self.updater = sc_update.UpdateChecker(self.version, self)
        self.updater.found.connect(self._on_update_found)
        self.updater.finished.connect(self._on_update_checked)
        QTimer.singleShot(sc_update.FIRST_DELAY_MS, self._auto_check_update)

    def _read_version(self):
        p = os.path.join(self.base_dir, "version", "version.txt")
        if os.path.exists(p):
            try:
                return open(p, "r", encoding="utf-8").read().strip() or "1.0.0"
            except OSError:
                pass
        return "1.0.0"

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 10, 12, 8)
        root.setSpacing(10)

        # --- 上部バー ---
        top_card = QFrame()
        top_card.setObjectName("card")
        top = QHBoxLayout(top_card)
        top.setContentsMargins(10, 8, 10, 8)
        top.setSpacing(8)

        self.lbl_dev = QLabel()
        self.lbl_dev.setObjectName("mutedText")
        top.addWidget(self.lbl_dev)

        self.combo_device = QComboBox()
        self.combo_device.setMinimumWidth(190)
        self.combo_device.currentIndexChanged.connect(self._on_config_changed)
        top.addWidget(self.combo_device)

        self.btn_scan = QPushButton()
        self.btn_scan.clicked.connect(self._refresh_devices)
        top.addWidget(self.btn_scan)

        self.lbl_mode = QLabel()
        self.lbl_mode.setObjectName("mutedText")
        top.addWidget(self.lbl_mode)

        self.combo_mode = QComboBox()
        self.combo_mode.addItem("", "stick")
        self.combo_mode.addItem("", "leverless")
        self.combo_mode.addItem("", "pad4")
        self.combo_mode.addItem("", "pad6")
        self.combo_mode.currentIndexChanged.connect(self._on_mode_changed)
        top.addWidget(self.combo_mode)

        self.lbl_conn = QLabel()
        self.lbl_conn.setObjectName("connBadge")
        top.addWidget(self.lbl_conn)

        self.lbl_hz = QLabel("0 Hz")
        self.lbl_hz.setObjectName("mutedText")
        top.addWidget(self.lbl_hz)

        top.addStretch()

        self.lbl_lang = QLabel()
        self.lbl_lang.setObjectName("mutedText")
        top.addWidget(self.lbl_lang)

        self.combo_lang = QComboBox()
        for code, native in LANGUAGES:
            self.combo_lang.addItem(native, code)
        self.combo_lang.currentIndexChanged.connect(self._on_lang_changed)
        top.addWidget(self.combo_lang)

        self.chk_compact = QCheckBox()
        self.chk_compact.toggled.connect(self._on_compact_toggled)
        top.addWidget(self.chk_compact)

        self.chk_topmost = QCheckBox()
        self.chk_topmost.toggled.connect(self._on_topmost_toggled)
        top.addWidget(self.chk_topmost)

        self.btn_export = QPushButton()
        self.btn_export.clicked.connect(self._export_csv)
        top.addWidget(self.btn_export)

        self.btn_reset = QPushButton()
        self.btn_reset.clicked.connect(self._reset_stats)
        top.addWidget(self.btn_reset)

        self.btn_about = QPushButton()
        self.btn_about.clicked.connect(self._show_about)
        top.addWidget(self.btn_about)

        root.addWidget(top_card)

        # --- メイン3カラム ---
        body = QHBoxLayout()
        body.setSpacing(10)

        # 左カラム：レバー・ボタン・サマリー
        left_col = QVBoxLayout()
        left_col.setSpacing(10)

        viz_card = QFrame()
        viz_card.setObjectName("card")
        vl = QVBoxLayout(viz_card)
        vl.setContentsMargins(10, 8, 10, 8)
        vl.setSpacing(4)
        self.lbl_viz_title = QLabel("リアルタイム レバー入力（1000Hz 計測）")
        self.lbl_viz_title.setObjectName("secTitle")
        vl.addWidget(self.lbl_viz_title)
        self.stick_viz = StickVisualizer()
        vl.addWidget(self.stick_viz)
        left_col.addWidget(viz_card)

        self.btn_panel = ButtonPanel()
        left_col.addWidget(self.btn_panel)

        # サマリーカード 2x2
        stat_card = QFrame()
        stat_card.setObjectName("card")
        sl = QGridLayout(stat_card)
        sl.setContentsMargins(10, 8, 10, 8)
        sl.setSpacing(6)
        self.lbl_stat_total, self.val_total = self._make_stat_box(sl, 0, 0, "", TEXT_MAIN)
        self.lbl_stat_dropped, self.val_dropped = self._make_stat_box(sl, 0, 1, "", ACCENT_RED)
        self.lbl_stat_sub, self.val_sub = self._make_stat_box(sl, 1, 0, "", ACCENT_AMBER)
        self.lbl_stat_chatter, self.val_chatter = self._make_stat_box(sl, 1, 1, "", ACCENT_PURPLE)
        left_col.addWidget(stat_card)
        left_col.addStretch()

        left_wrap = QWidget()
        left_wrap.setLayout(left_col)
        left_wrap.setFixedWidth(348)
        body.addWidget(left_wrap)

        # 中央カラム：8方向ヒートマップ・コマンド診断・設定
        self.mid_wrap = QWidget()
        mid_col = QVBoxLayout(self.mid_wrap)
        mid_col.setContentsMargins(0, 0, 0, 0)
        mid_col.setSpacing(10)

        self.heatmap = DirectionHeatmap()
        mid_col.addWidget(self.heatmap)

        # コマンド診断カード
        cmd_card = QFrame()
        cmd_card.setObjectName("card")
        cl = QVBoxLayout(cmd_card)
        cl.setContentsMargins(10, 8, 10, 8)
        cl.setSpacing(4)
        self.lbl_cmd_title = QLabel()
        self.lbl_cmd_title.setObjectName("secTitle")
        cl.addWidget(self.lbl_cmd_title)
        self.list_cmds = QListWidget()
        self.list_cmds.setMinimumHeight(110)
        self.list_cmds.setMaximumHeight(165)
        self.list_cmds.setFocusPolicy(Qt.NoFocus)
        cl.addWidget(self.list_cmds)
        mid_col.addWidget(cmd_card)

        # 設定カード
        cfg_card = QFrame()
        cfg_card.setObjectName("card")
        fl = QGridLayout(cfg_card)
        fl.setContentsMargins(10, 8, 10, 8)
        fl.setHorizontalSpacing(10)
        fl.setVerticalSpacing(6)

        self.lbl_cfg_title = QLabel()
        self.lbl_cfg_title.setObjectName("secTitle")
        fl.addWidget(self.lbl_cfg_title, 0, 0, 1, 4)

        self.lbl_dir_src = QLabel()
        fl.addWidget(self.lbl_dir_src, 1, 0)
        self.combo_lever = QComboBox()
        self.combo_lever.addItem("", "auto")
        self.combo_lever.addItem("", "dpad")
        self.combo_lever.addItem("", "stick")
        self.combo_lever.currentIndexChanged.connect(self._on_config_changed)
        fl.addWidget(self.combo_lever, 1, 1)

        self.lbl_hid_cap = QLabel()
        fl.addWidget(self.lbl_hid_cap, 1, 2)
        self.combo_hid = QComboBox()
        self.combo_hid.addItem("", "brook_ps")
        self.combo_hid.addItem("", "xbox")
        self.combo_hid.addItem("", "switch")
        self.combo_hid.currentIndexChanged.connect(self._on_config_changed)
        fl.addWidget(self.combo_hid, 1, 3)

        self.lbl_thresh_cap = QLabel()
        fl.addWidget(self.lbl_thresh_cap, 2, 0)
        self.spin_thresh = QDoubleSpinBox()
        self.spin_thresh.setRange(5.0, 50.0)
        self.spin_thresh.setSingleStep(0.5)
        self.spin_thresh.setDecimals(2)
        self.spin_thresh.setSuffix(" ms")
        self.spin_thresh.setValue(round(ONE_FRAME_MS, 2))
        self.spin_thresh.valueChanged.connect(self._on_config_changed)
        fl.addWidget(self.spin_thresh, 2, 1)

        self.lbl_chatter_cap = QLabel()
        fl.addWidget(self.lbl_chatter_cap, 2, 2)
        self.spin_chatter = QDoubleSpinBox()
        self.spin_chatter.setRange(1.0, 15.0)
        self.spin_chatter.setSingleStep(0.5)
        self.spin_chatter.setDecimals(1)
        self.spin_chatter.setSuffix(" ms")
        self.spin_chatter.setValue(5.0)
        self.spin_chatter.valueChanged.connect(self._on_config_changed)
        fl.addWidget(self.spin_chatter, 2, 3)

        self.chk_show_neutral = QCheckBox()
        self.chk_show_neutral.setChecked(False)
        self.chk_show_neutral.toggled.connect(self._force_history_refresh)
        fl.addWidget(self.chk_show_neutral, 3, 0, 1, 4)

        mid_col.addWidget(cfg_card)
        mid_col.addStretch()
        body.addWidget(self.mid_wrap, 1)

        # 右カラム：リアルタイム入力履歴
        right_card = QFrame()
        right_card.setObjectName("card")
        rl = QVBoxLayout(right_card)
        rl.setContentsMargins(10, 8, 10, 8)
        rl.setSpacing(6)
        hist_hdr = QHBoxLayout()
        self.lbl_hist_title = QLabel()
        self.lbl_hist_title.setObjectName("secTitle")
        hist_hdr.addWidget(self.lbl_hist_title)
        hist_hdr.addStretch()
        self.chk_only_bad = QCheckBox()
        self.chk_only_bad.toggled.connect(self._force_history_refresh)
        hist_hdr.addWidget(self.chk_only_bad)
        rl.addLayout(hist_hdr)

        self.tbl_history = QTableWidget(0, 6)
        self.tbl_history.setHorizontalHeaderLabels(["", "", "", "", "", ""])
        self.tbl_history.verticalHeader().setVisible(False)
        self.tbl_history.verticalHeader().setDefaultSectionSize(26)
        self.tbl_history.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_history.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl_history.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_history.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.tbl_history.setFocusPolicy(Qt.NoFocus)
        self.tbl_history.setShowGrid(False)
        self.tbl_history.setAlternatingRowColors(True)
        self.tbl_history.cellClicked.connect(self._on_history_row_clicked)
        hh = self.tbl_history.horizontalHeader()
        hh.setMinimumSectionSize(52)
        hh.setSectionResizeMode(0, QHeaderView.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.Fixed)
        hh.setSectionResizeMode(3, QHeaderView.Fixed)
        hh.setSectionResizeMode(4, QHeaderView.Fixed)
        hh.setSectionResizeMode(5, QHeaderView.Fixed)
        self.tbl_history.setColumnWidth(0, 66)
        self.tbl_history.setColumnWidth(2, 58)
        self.tbl_history.setColumnWidth(3, 64)
        self.tbl_history.setColumnWidth(4, 118)
        self.tbl_history.setColumnWidth(5, 94)
        rl.addWidget(self.tbl_history, 1)

        right_card.setMinimumWidth(500)
        body.addWidget(right_card, 1)

        root.addLayout(body, 1)

        # Mountain-H 風 60fps 読取タイムライン ＆ AC OFF/ON 仮想比較
        self.timeline = TimelineWidget()
        self.timeline.ac_threshold_changed.connect(self._on_ac_threshold_changed)
        self.timeline.chk_show_ac.toggled.connect(self._on_config_changed)
        root.addWidget(self.timeline)

        # フッター
        self.lbl_foot = QLabel()
        self.lbl_foot.setObjectName("mutedText")
        root.addWidget(self.lbl_foot)

    @staticmethod
    def _make_stat_box(grid, r, c, title, color):
        box = QFrame()
        box.setStyleSheet(f"QFrame {{ background:{BG_INPUT}; border:1px solid {BORDER}; border-radius:6px; }}")
        bl = QVBoxLayout(box)
        bl.setContentsMargins(8, 6, 8, 6)
        bl.setSpacing(1)
        lt = QLabel(title)
        lt.setAlignment(Qt.AlignCenter)
        lt.setStyleSheet(f"color:{TEXT_MUTED}; font-size:10px; border:none; background:transparent;")
        lv = QLabel("0")
        lv.setAlignment(Qt.AlignCenter)
        lv.setStyleSheet(f"color:{color}; font-size:18px; font-weight:bold; border:none; background:transparent;")
        bl.addWidget(lt)
        bl.addWidget(lv)
        grid.addWidget(box, r, c)
        return lt, lv

    def _apply_style(self):
        self.setStyleSheet(f"""
            QMainWindow, QWidget {{ background:{BG_MAIN}; color:{TEXT_MAIN}; font-family:'Yu Gothic UI','Segoe UI','Meiryo'; }}
            QFrame#card {{ background:{BG_CARD}; border:1px solid {BORDER}; border-radius:8px; }}
            QLabel {{ background:transparent; border:none; }}
            QLabel#secTitle {{ font-size:12px; font-weight:bold; color:{TEXT_MAIN}; }}
            QLabel#mutedText {{ font-size:11px; color:{TEXT_MUTED}; }}
            QLabel#connBadge {{ background:{BG_INPUT}; color:{TEXT_MUTED}; border-radius:10px; padding:3px 10px; font-weight:bold; font-size:11px; }}
            QPushButton {{ background:{BG_INPUT}; color:{TEXT_MAIN}; border:1px solid {BORDER}; border-radius:6px; padding:5px 11px; }}
            QPushButton:hover {{ border-color:{ACCENT_BLUE}; }}
            QComboBox, QDoubleSpinBox {{ background:{BG_INPUT}; color:{TEXT_MAIN}; border:1px solid {BORDER}; border-radius:6px; padding:4px 8px; min-height:22px; }}
            QComboBox QAbstractItemView {{ background:{BG_CARD}; color:{TEXT_MAIN}; selection-background-color:{ACCENT_BLUE}; }}
            QTableWidget, QListWidget {{ background:{BG_MAIN}; color:{TEXT_MAIN}; border:1px solid {BORDER}; border-radius:6px; alternate-background-color:{BG_CARD}; }}
            QHeaderView::section {{ background:{BG_CARD}; color:{TEXT_MUTED}; border:none; border-bottom:1px solid {BORDER}; padding:4px 6px; font-size:11px; font-weight:bold; }}
        """)

    def _refresh_devices(self):
        cur_id = self.combo_device.currentData() or self.settings.get("device_id", "auto")
        devs = self.engine.enumerate_devices()
        self.combo_device.blockSignals(True)
        self.combo_device.clear()
        for dev_id, label in devs:
            self.combo_device.addItem(label, dev_id)
        idx = self.combo_device.findData(cur_id)
        self.combo_device.setCurrentIndex(max(0, idx))
        self.combo_device.blockSignals(False)
        if self._init_done:
            self._push_config()

    def _load_ui_settings(self):
        geom = self.settings.get("window_geometry")
        if isinstance(geom, str):
            self.restoreGeometry(QByteArray.fromBase64(geom.encode("ascii")))
        self.combo_lang.blockSignals(True)
        lidx = self.combo_lang.findData(get_lang())
        self.combo_lang.setCurrentIndex(max(0, lidx))
        self.combo_lang.blockSignals(False)

        saved_mode = self.settings.get("controller_mode", "stick")
        if saved_mode == "pad":
            saved_mode = "pad4"
        idx = self.combo_mode.findData(saved_mode)
        self.combo_mode.setCurrentIndex(max(0, idx))
        self._apply_controller_mode(self.combo_mode.currentData() or "stick")
        idx = self.combo_lever.findData(self.settings.get("lever_source", "auto"))
        self.combo_lever.setCurrentIndex(max(0, idx))
        idx = self.combo_hid.findData(self.settings.get("hid_layout", "brook_ps"))
        self.combo_hid.setCurrentIndex(max(0, idx))
        self.spin_thresh.setValue(float(self.settings.get("threshold_ms", round(ONE_FRAME_MS, 2))))
        self.spin_chatter.setValue(float(self.settings.get("chatter_ms", 5.0)))
        self.timeline.set_ac_threshold(float(self.settings.get("ac_threshold_ms", DEFAULT_AC_THRESHOLD_MS)))
        self.timeline.chk_show_ac.setChecked(bool(self.settings.get("show_ac", True)))
        self.chk_show_neutral.setChecked(bool(self.settings.get("show_neutral", False)))
        self.chk_only_bad.setChecked(bool(self.settings.get("only_bad", False)))
        self.chk_topmost.setChecked(bool(self.settings.get("topmost", False)))
        self.chk_compact.setChecked(bool(self.settings.get("compact", False)))

    def _retranslate_ui(self):
        self.setWindowTitle(tr("win_title", ver=self.version))
        self.lbl_dev.setText(tr("dev_label"))
        self.btn_scan.setText(tr("rescan"))
        self.btn_scan.setToolTip(tr("rescan_tip"))
        self.lbl_mode.setText(tr("type_label"))
        self.combo_mode.setToolTip(tr("type_tip"))
        mode_keys = ("mode_stick", "mode_leverless", "mode_pad4", "mode_pad6")
        for i, k in enumerate(mode_keys):
            if i < self.combo_mode.count():
                self.combo_mode.setItemText(i, tr(k))
        self.lbl_lang.setText(tr("lang_label"))
        self.chk_compact.setText(tr("compact"))
        self.chk_compact.setToolTip(tr("compact_tip"))
        self.chk_topmost.setText(tr("topmost"))
        self.chk_topmost.setToolTip(tr("topmost_tip"))
        self.btn_export.setText(tr("csv_save"))
        self.btn_reset.setText(tr("reset"))
        self.btn_about.setText(tr("about_btn"))

        self._update_viz_title(self.combo_mode.currentData() or "stick")
        self.lbl_stat_total.setText(tr("stat_total"))
        self.lbl_stat_dropped.setText(tr("stat_dropped"))
        self.lbl_stat_sub.setText(tr("stat_sub"))
        self.lbl_stat_chatter.setText(tr("stat_chatter"))
        self.lbl_cmd_title.setText(tr("cmd_title"))
        self.lbl_cfg_title.setText(tr("cfg_title"))
        self.lbl_dir_src.setText(tr("dir_src"))
        for i, k in enumerate(("src_auto", "src_dpad", "src_stick")):
            if i < self.combo_lever.count():
                self.combo_lever.setItemText(i, tr(k))
        self.lbl_hid_cap.setText(tr("hid_layout"))
        for i, k in enumerate(("hid_ps", "hid_xbox", "hid_switch")):
            if i < self.combo_hid.count():
                self.combo_hid.setItemText(i, tr(k))
        self.lbl_thresh_cap.setText(tr("thresh_1f"))
        self.lbl_chatter_cap.setText(tr("thresh_chatter"))
        self.chk_show_neutral.setText(tr("show_neutral"))
        self.lbl_hist_title.setText(tr("hist_title"))
        self.chk_only_bad.setText(tr("only_bad"))
        self.tbl_history.setHorizontalHeaderLabels([
            tr("col_input"), tr("col_btn"), tr("col_dur"),
            tr("col_fps"), tr("col_judge"), tr("col_ac"),
        ])
        self.lbl_foot.setText(tr("footer"))

        self.stick_viz.retranslate()
        self.btn_panel.retranslate()
        self.heatmap.retranslate()
        self.timeline.retranslate()
        if self.combo_device.count() > 0 and self.combo_device.itemData(0) == "auto":
            self.combo_device.setItemText(0, tr("auto_detect"))
        self._last_hist_seq = -1
        if self._last_snapshot:
            self._render_history(self._last_snapshot["analysis"]["history"])

    def _show_about(self):
        icon_path = os.path.join(self.base_dir, "img", "app.ico")
        dlg = AboutDialog(PRODUCT_NAME, self.version, icon_path,
                          on_check_update=lambda: self.updater.check(manual=True), parent=self)
        dlg.exec()

    def _auto_check_update(self):
        if self.settings.get("update_check", True):
            self.updater.check(manual=False)

    def _on_update_found(self, ver, notes, url, manual):
        if not manual and (ver == self.settings.get("update_skip") or ver == self._update_told):
            return
        self._update_told = ver

        def skip():
            self.settings["update_skip"] = ver
            save_settings(self.settings)

        dlg = UpdateDialog(self.version, ver, notes, url,
                           on_skip=None if manual else skip, parent=self)
        dlg.exec()

    def _on_update_checked(self, ok, why, manual):
        if not manual:
            return
        if not ok:
            QMessageBox.warning(self, tr("upd_check_btn"), f"{tr('upd_failed')}\n{why}")
        elif not self._update_told or not sc_update.newer(self._update_told, self.version):
            QMessageBox.information(self, tr("upd_check_btn"), tr("upd_latest", ver=self.version))

    def _on_lang_changed(self, *_args):
        code = self.combo_lang.currentData() or "ja"
        set_lang(code)
        self._retranslate_ui()
        if self._init_done:
            self._push_config()

    def _push_config(self):
        dev_id = self.combo_device.currentData() or "auto"
        ctrl_mode = self.combo_mode.currentData() or "stick"
        lever = self.combo_lever.currentData() or "auto"
        hid = self.combo_hid.currentData() or "brook_ps"
        th = float(self.spin_thresh.value())
        ch = float(self.spin_chatter.value())
        ac_th = float(self.timeline.spin_ac_thresh.value())
        self.engine.update_config(device_id=dev_id, lever_source=lever, hid_layout=hid)
        self.analyzer.set_thresholds(threshold_ms=th, chatter_ms=ch, ac_threshold_ms=ac_th)
        self.settings.update(
            language=get_lang(),
            device_id=dev_id, controller_mode=ctrl_mode, lever_source=lever, hid_layout=hid,
            threshold_ms=th, chatter_ms=ch, ac_threshold_ms=ac_th,
            show_ac=self.timeline.chk_show_ac.isChecked(),
            show_neutral=self.chk_show_neutral.isChecked(),
            only_bad=self.chk_only_bad.isChecked(),
            topmost=self.chk_topmost.isChecked(),
            compact=self.chk_compact.isChecked(),
        )
        save_settings(self.settings)

    def _update_viz_title(self, mode):
        key = {
            "leverless": "viz_leverless",
            "pad4": "viz_pad4",
            "pad6": "viz_pad6",
        }.get(mode, "viz_stick")
        self.lbl_viz_title.setText(tr(key))

    def _apply_controller_mode(self, mode):
        self.stick_viz.set_mode(mode)
        self.btn_panel.set_mode(mode)
        self.timeline.set_mode(mode)
        self._update_viz_title(mode)

    def _on_mode_changed(self, *_args):
        self._apply_controller_mode(self.combo_mode.currentData() or "stick")
        if self._init_done:
            self._push_config()

    def _on_ac_threshold_changed(self, val):
        self.analyzer.set_thresholds(ac_threshold_ms=float(val))
        self.timeline.refresh_ac_summary(self.analyzer._compute_ac_summary())
        self._last_hist_seq = -1
        if self._last_snapshot:
            self._render_history(self._last_snapshot["analysis"]["history"])
        if self._init_done:
            self._push_config()

    def _on_config_changed(self, *_args):
        if self._init_done:
            self._push_config()

    def _on_topmost_toggled(self, on):
        self.setWindowFlag(Qt.WindowStaysOnTopHint, bool(on))
        self.show()
        if self._init_done:
            self._push_config()

    def _on_compact_toggled(self, on):
        self.mid_wrap.setVisible(not on)
        if on:
            self.setMinimumWidth(690)
            if self.width() > 780:
                self.resize(740, self.height())
        else:
            self.setMinimumWidth(980)
            if self.width() < 1100:
                self.resize(1160, self.height())
        if self._init_done:
            self._push_config()

    def _force_history_refresh(self):
        self._last_hist_seq = -1
        if self._init_done:
            self._push_config()

    def _reset_stats(self):
        self.engine.reset_stats()
        self._last_hist_seq = -1
        self._last_cmd_seq = -1
        self._rendered_rows = []
        self.tbl_history.setRowCount(0)
        self.list_cmds.clear()
        self.timeline.reset_view()
        self.timeline.update_timeline(self.analyzer.snapshot(0.0))

    def _on_history_row_clicked(self, row, _col):
        if 0 <= row < len(self._rendered_rows):
            h = self._rendered_rows[row]
            self.timeline.jump_to_time(h.start_ms, h.end_ms)

    def _export_csv(self):
        snap = self._last_snapshot
        if not snap or not snap["analysis"]["history"]:
            QMessageBox.information(self, APP_TITLE, tr("csv_empty"))
            return
        default_name = f"stick_log_{datetime.datetime.now():%Y%m%d_%H%M%S}.csv"
        path, _ = QFileDialog.getSaveFileName(self, tr("csv_title"), default_name, "CSV (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["Time", "Kind", "Numpad", "Direction", "Buttons", "Duration(ms)", "60fps_Frames", "DropProb(%)", "Status", "AC_Sim", "AC_Hold(ms)"])
                f_ms = self.analyzer.threshold_ms
                ac_th = self.analyzer.ac_threshold_ms
                for h in snap["analysis"]["history"]:
                    if h.status == "neutral":
                        ac_code, ac_add = ("neutral", 0.0)
                    else:
                        ac_code, ac_add = evaluate_ac_entry(h.duration_ms, h.sim_frames, f_ms, ac_th)
                    btxt = get_button_label(h.buttons) if h.kind == "button" else buttons_label(h.buttons)
                    w.writerow([h.timestamp, h.kind, h.numpad if h.kind == "direction" else "", h.arrow, btxt,
                                f"{h.duration_ms:.2f}", h.sim_frames, f"{h.drop_prob:.1f}", h.status, ac_code, f"{ac_add:.2f}"])
            QMessageBox.information(self, APP_TITLE, tr("csv_saved", path=path))
        except OSError as e:
            QMessageBox.warning(self, APP_TITLE, tr("csv_err", err=e))

    def _on_tick(self):
        snap = self.engine.get_snapshot()
        self._last_snapshot = snap
        ana = snap["analysis"]

        # 接続バッジ & Hz
        if snap["connected"]:
            self.lbl_conn.setText(tr("connected", label=snap["device_label"]))
            self.lbl_conn.setStyleSheet(
                f"background:{ACCENT_GREEN}; color:white; border-radius:10px; padding:3px 10px; font-weight:bold; font-size:11px;")
            self.lbl_hz.setText(f"{snap['polling_hz']:.0f} Hz")
        else:
            dev_lbl = snap["device_label"] if snap["device_label"] != "未接続" else tr("unconnected_dev")
            self.lbl_conn.setText(tr("disconnected", label=dev_lbl))
            self.lbl_conn.setStyleSheet(
                f"background:{BG_INPUT}; color:{TEXT_MUTED}; border-radius:10px; padding:3px 10px; font-weight:bold; font-size:11px;")
            self.lbl_hz.setText(tr("waiting"))

        # 1F未満・認識不可アラート減衰（直近 700ms の間光らせる）
        alert_age = snap["now_ms"] - ana["last_alert_ms"]
        alert_str = max(0.0, 1.0 - alert_age / 700.0) if alert_age >= 0 else 0.0
        self.stick_viz.set_state(
            snap["direction"], snap["connected"], snap["current_hold_ms"],
            alert_str, ana["last_alert_dropped"],
            raw_direction=snap.get("raw_direction"),
            dpad_direction=snap.get("dpad_direction"),
            stick_direction=snap.get("stick_direction"),
            buttons=snap["buttons"],
        )

        # ボタンランプ＆同時押しズレ
        self.btn_panel.update_state(snap["buttons"], snap["connected"], ana["last_combo_sync"])

        # サマリー数値
        tot = ana["total_inputs"]
        drp = ana["dropped_inputs"]
        sub = ana["subframe_inputs"]
        ch = ana["chatter_inputs"]
        rate = (sub / tot * 100.0) if tot else 0.0
        self.val_total.setText(f"{tot:,}")
        self.val_dropped.setText(f"{drp:,}")
        self.val_sub.setText(f"{sub:,} ({rate:.1f}%)")
        self.val_chatter.setText(f"{ch:,}")

        # 8方向ヒートマップ
        if self.mid_wrap.isVisible():
            self.heatmap.update_stats(
                ana["dir_stats"], ana["diag_inputs"], ana["diag_subframe_inputs"], ana["diag_dropped_inputs"],
            )

        # Mountain-H 風 60fps 読取タイムライン更新
        self.timeline.update_timeline(ana)

        # コマンド診断更新
        cmds = ana["commands"]
        cmd_seq = cmds[0].seq if cmds else 0
        if cmd_seq != self._last_cmd_seq:
            self._last_cmd_seq = cmd_seq
            self._render_commands(cmds)

        # 入力履歴更新
        hist = ana["history"]
        hist_seq = hist[0].seq if hist else 0
        if hist_seq != self._last_hist_seq:
            self._last_hist_seq = hist_seq
            self._render_history(hist)

    def _render_commands(self, cmds):
        self.list_cmds.clear()
        colors = {"ok": ACCENT_GREEN, "warn": ACCENT_AMBER, "miss": ACCENT_RED}
        for c in cmds:
            item = QListWidgetItem(f"[{c.timestamp}] {c.name} — {c.detail}")
            item.setForeground(QColor(colors.get(c.level, TEXT_MAIN)))
            self.list_cmds.addItem(item)

    def _render_history(self, hist):
        show_n = self.chk_show_neutral.isChecked()
        only_bad = self.chk_only_bad.isChecked()
        rows = []
        for h in hist:
            if not show_n and h.status == "neutral":
                continue
            if only_bad and h.status not in ("dropped", "subframe", "chatter"):
                continue
            rows.append(h)
            if len(rows) >= 200:
                break
        self._rendered_rows = rows
        self.tbl_history.setRowCount(len(rows))

        for r, h in enumerate(rows):
            if h.status == "dropped":
                sim_txt = tr("sim_0f")
                sim_col = ACCENT_RED
                judge_txt = tr("j_dropped", p=h.drop_prob)
                judge_col = ACCENT_RED
                row_bg = QColor(248, 81, 73, 52)
                bold = True
            elif h.status == "chatter":
                sim_txt = f"{h.sim_frames} F"
                sim_col = ACCENT_PURPLE
                judge_txt = tr("j_chatter", p=h.drop_prob)
                judge_col = ACCENT_PURPLE
                row_bg = QColor(188, 140, 255, 34)
                bold = True
            elif h.status == "subframe":
                sim_txt = f"{h.sim_frames} F"
                sim_col = ACCENT_AMBER
                judge_txt = tr("j_sub", p=h.drop_prob)
                judge_col = ACCENT_AMBER
                row_bg = QColor(245, 158, 11, 26)
                bold = True
            elif h.status == "tight":
                sim_txt = f"{h.sim_frames} F"
                sim_col = TEXT_MUTED
                judge_txt = tr("j_tight")
                judge_col = ACCENT_AMBER
                row_bg = None
                bold = False
            elif h.status == "ok":
                sim_txt = f"{h.sim_frames} F"
                sim_col = TEXT_MUTED
                judge_txt = tr("j_ok")
                judge_col = ACCENT_GREEN
                row_bg = None
                bold = False
            else:
                sim_txt = f"{h.sim_frames} F"
                sim_col = TEXT_MUTED
                judge_txt = "—"
                judge_col = TEXT_MUTED
                row_bg = None
                bold = False

            if h.kind == "button":
                col0_txt = tr("row_btn")
                col0_col = ACCENT_PURPLE
                col1_col = ACCENT_PURPLE if h.status != "dropped" else ACCENT_RED
                btn_txt = get_button_label(h.buttons) or h.buttons_text
            else:
                col0_txt = f"{h.arrow} ({h.numpad})"
                col0_col = TEXT_MAIN if h.status != "neutral" else TEXT_MUTED
                col1_col = ACCENT_CYAN
                btn_txt = buttons_label(h.buttons)

            if h.status == "neutral":
                ac_txt, ac_col, ac_bold = "—", TEXT_MUTED, False
            else:
                ac_code, ac_add = evaluate_ac_entry(
                    h.duration_ms, h.sim_frames, self.analyzer.threshold_ms, self.analyzer.ac_threshold_ms
                )
                if ac_code == "rescued":
                    ac_txt, ac_col, ac_bold = tr("ac_rescued", a=ac_add), "#56d364", True
                elif ac_code == "secured":
                    ac_txt, ac_col, ac_bold = tr("ac_secured", a=ac_add), ACCENT_CYAN, False
                elif ac_code == "excluded":
                    ac_txt, ac_col, ac_bold = tr("ac_excluded"), ACCENT_PURPLE, False
                else:
                    ac_txt, ac_col, ac_bold = tr("ac_pass"), TEXT_MUTED, False

            vals = [
                (col0_txt, col0_col, Qt.AlignCenter),
                (btn_txt, col1_col, Qt.AlignLeft | Qt.AlignVCenter),
                (f"{h.duration_ms:5.1f}ms", judge_col if bold else TEXT_MAIN, Qt.AlignRight | Qt.AlignVCenter),
                (sim_txt, sim_col, Qt.AlignCenter),
                (judge_txt, judge_col, Qt.AlignCenter),
                (ac_txt, ac_col, Qt.AlignCenter),
            ]
            for c, (text, color, align) in enumerate(vals):
                it = QTableWidgetItem(text)
                it.setTextAlignment(int(align))
                it.setForeground(QColor(color))
                if (bold and c in (2, 3, 4)) or (h.kind == "button" and c == 1) or (ac_bold and c == 5):
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                if row_bg is not None:
                    it.setBackground(row_bg)
                self.tbl_history.setItem(r, c, it)

    def closeEvent(self, event):
        self._timer.stop()
        self.engine.stop()
        self.settings["window_geometry"] = self.saveGeometry().toBase64().data().decode("ascii")
        save_settings(self.settings)
        event.accept()


def main():
    setup_logging()
    app = QApplication(sys.argv)
    apply_dark_palette(app)

    os.makedirs(APPDATA_DIR, exist_ok=True)
    lock = QLockFile(LOCK_FILE)
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        QMessageBox.information(None, APP_TITLE, f"{APP_TITLE} はすでに起動しています。")
        return 0

    def excepthook(et, ev, tb):
        logger.critical("Unhandled exception", exc_info=(et, ev, tb))
        detail = "".join(traceback.format_exception(et, ev, tb))
        box = QMessageBox(QMessageBox.Critical, f"{APP_TITLE} - エラー",
                          f"予期しないエラーが発生しました。\nログ: {LOG_FILE}")
        box.setDetailedText(detail)
        box.exec()

    sys.excepthook = excepthook
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
