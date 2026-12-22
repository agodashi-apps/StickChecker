"""StickChecker 更新チェック（GitHub Releases API）。

- 確認先: https://api.github.com/repos/agodashi-apps/StickChecker/releases/latest
- 起動時にバックグラウンドスレッドで1回自動確認し、About 画面から手動確認もできる。
- 完全読み取り専用の設計を保ち、通信失敗時は自動確認では静かに無視する。
"""
import json
import logging
import re
import threading
import urllib.error
import urllib.request

from PySide6.QtCore import QObject, Signal

from app_info import APP_NAME

logger = logging.getLogger(APP_NAME)

REPO = "agodashi-apps/StickChecker"
API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
PAGE_URL = f"https://github.com/{REPO}/releases/latest"
FIRST_DELAY_MS = 5 * 1000   # 起動5秒後にバックグラウンド確認
TIMEOUT_SEC = 10


def parse_version(text):
    """'v1.6.2' / '1.6' -> (1, 6, 2)。解釈できなければ None。"""
    m = re.match(r"^\s*[vV]?(\d+(?:\.\d+)*)\s*$", text or "")
    if not m:
        return None
    nums = [int(x) for x in m.group(1).split(".")]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def newer(latest, current):
    """latest が current より新しいか。"""
    a, b = parse_version(latest), parse_version(current)
    return a is not None and b is not None and a > b


class UpdateChecker(QObject):
    found = Signal(str, str, str, bool)     # (ver, notes, url, manual)
    finished = Signal(bool, str, bool)      # (ok, reason, manual)

    def __init__(self, current, parent=None):
        super().__init__(parent)
        self.current = current
        self._busy = False

    def check(self, manual=False):
        if self._busy:
            return
        self._busy = True
        t = threading.Thread(target=self._worker, args=(manual,), daemon=True, name="UpdateCheck")
        t.start()

    def _worker(self, manual):
        try:
            req = urllib.request.Request(
                API_URL,
                headers={
                    "Accept": "application/vnd.github+json",
                    "User-Agent": f"{APP_NAME}/{self.current}",
                },
            )
            with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                # まだ Release が無い場合
                self._busy = False
                self.finished.emit(True, "", manual)
                return
            why = f"HTTP {e.code}"
            logger.info("Update check failed: %s", why)
            self._busy = False
            self.finished.emit(False, why, manual)
            return
        except Exception as e:
            why = str(e)
            logger.info("Update check failed: %s", why)
            self._busy = False
            self.finished.emit(False, why, manual)
            return

        if not isinstance(data, dict):
            self._busy = False
            self.finished.emit(False, "Invalid response", manual)
            return

        tag = str(data.get("tag_name") or "")
        if parse_version(tag) is None:
            logger.info("Update check: unknown tag %r", tag)
            self._busy = False
            self.finished.emit(False, f"tag {tag}", manual)
            return

        ver = tag.lstrip("vV")
        notes = str(data.get("body") or "").strip()
        url = str(data.get("html_url") or PAGE_URL)
        self._busy = False
        if newer(ver, self.current):
            self.found.emit(ver, notes, url, manual)
        self.finished.emit(True, "", manual)
