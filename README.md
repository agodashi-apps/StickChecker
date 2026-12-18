# StickChecker

アケコン・レバーレス・ゲームパッド（4ボタン / 6ボタン）の入力を約 **1000Hz** で計測し、60fps の格闘ゲームで抜けやすい **1F（16.67ms）未満の入力・チャタリング・0F 消失（認識不可）** を可視化する Windows 用チェックツールです。

A 1000Hz read-only input analyzer for Arcade Sticks, Leverless controllers, and Gamepads (4-button / 6-button). Visualize sub-1F (<16.67ms) drops, switch chatter, 60fps polling timing, and virtual AC (hold) simulation on Windows 10 / 11.

---

## ダウンロード / Download

- **[StickChecker.zip（最新版 / Latest Release）](https://github.com/agodashi-apps/StickChecker/releases/latest/download/StickChecker.zip)**
- 過去のバージョン・更新履歴は [Releases](https://github.com/agodashi-apps/StickChecker/releases) をご覧ください。

---

## 主な機能 / Features

- **完全読み取り専用（安全設計） / 100% Read-Only**
  - Windows 標準 API（`xinput1_4.dll` / `winmm.dll`）のみを使用。仮想コントローラー（ViGEmBus / HidHide 等）のインストール、入力の加工、ゲームプロセスへのアクセスは一切行いません。
  - Uses standard Windows APIs only. No virtual controller drivers, no input modification, and no game process access.
- **約 1000Hz（1ms 精度）の高精度計測 / ~1000Hz Polling**
  - レバー／方向入力だけでなく、ボタン単体（`弱P〜L2`＋`L3/R3`）の押下時間（ms）、仮想 60fps フレーム数、理論抜け確率（%）、0F 消失（認識不可）を計測します。
- **4 機種のコントローラー図解 ＆ リアルタイム点灯 / 4 Controller Layouts**
  - **アケコン（レバー）** / **レバレス（Hit Box 系・SOCD 表示）** / **パッド（天面 4 ボタン）** / **パッド（天面 6 ボタン・ファイティングコマンダー系）** に対応。
  - 方向入力と押下ボタンを本体イラスト上でリアルタイム点灯表示します。
- **60fps 読取タイムライン ＆ AC（保持処理）仮想比較 / 60fps Timeline & AC Simulation**
  - 16.67ms ごとの仮想読取点と入力帯を可視化し、**読取位相スライダー（0.0〜16.6ms）** でタイミングのズレを検証できます。
  - Mountain-H 等の AC（しきい値以上の短入力を次の読取点まで保持する仕組み）を入れた場合の **AC OFF vs AC ON 仮想比較** と、セッション全体の救済数・期待抜け数・保持遅延を表示します。
  - 最大 2,000 入力分を保持し、スクロールバー・左右ドラッグ・マウスホイール・前後 0F 消失ジャンプ・履歴クリック連動で過去の波形を遡れます。
- **8 方向抜け診断ヒートマップ ＆ コマンド診断 / Heatmap & Command Check**
  - 8 方向＋斜め全体の 1F 未満発生率・最短／平均入力時間、波動・昇龍・SA・斜め完全抜け、同時押しズレ（投げ・パリィ・インパクト）を自動診断します。
- **10 か国語対応 / 10 Languages**
  - 日本語 / English / 简体中文 / 繁體中文 / 한국어 / Español / Français / Deutsch / Português / Italiano（アプリ内から再起動なしで切替可能）。
- **その他 / Utilities**
  - CSV 出力、コンパクト表示、常に手前に表示（最前面）、認識不可・危険入力のみの絞り込み。

---

## 使い方 / How to Use

### 1. 配布版（EXE）を使う場合 / Pre-built Binary
1. `StickChecker.zip` をダウンロードし、「すべて展開」で解凍します（zip の中から直接起動しないでください）。
2. `StickChecker.exe` をダブルクリックして起動します（インストール不要）。
3. 上部バーから **デバイス**・**種別（アケコン / レバレス / 4ボタンパッド / 6ボタンパッド）**・**言語** を選んで操作してください。

### 2. ソースコードから実行する場合 / Run from Source
Python 3.11+（Windows 10 / 11）が必要です。

```powershell
pip install -r requirements.txt
python main.py
```

ビルドして実行ファイルを作る場合：

```powershell
python build.py
```

---

## 初めて起動するときの警告について / Windows SmartScreen Notice

個人制作の未署名 `.exe` のため、初回起動時に「Windows によって PC が保護されました」と表示される場合があります。
「詳細情報」→「実行」で起動できます。気になる方はソースコードから `python main.py` で直接実行することもできます。

Because this executable is unsigned, Windows SmartScreen may show "Windows protected your PC" on first launch. Click **More info** → **Run anyway**, or run directly from source with `python main.py`.

---

## 注意・免責事項 / Notes & Disclaimer

- 本ソフトウェアは個人制作の非公式ツールです。株式会社カプコン（ストリートファイター6）、RED FERRUM（Mountain-H）、Brook Gaming その他各社とは一切関係ありません。
- タイムライン上の「AC ON」表示は、公開情報をもとにした**画面上の簡易シミュレーション**であり、実機ファームウェアの完全な再現ではありません。また、本ツール自体がコントローラーの入力を補完・変換することはありません。
- 本ソフトウェアの使用により生じたいかなる損害についても、作者は一切の責任を負いません。
- This is an unofficial independent tool and is not affiliated with Capcom, RED FERRUM, Brook Gaming, or any other hardware/game manufacturer. The "AC ON" mode is a visual simulation only and does not alter actual controller input. Use at your own risk.

---

## ライセンス / License

- ソースコード：[MIT License](LICENSE)
- 同梱・利用ライブラリ：[THIRD_PARTY_LICENSES.txt](THIRD_PARTY_LICENSES.txt)（PySide6: LGPL-3.0 / Pillow: MIT-CMU）

Copyright (C) 2026 agodashi-apps.
