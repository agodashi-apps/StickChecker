"""StickChecker.exe のビルドスクリプト（アプリアイコン自動生成＋PyInstaller 単一exe＋公開前検査）。"""
import datetime
import os
import re
import subprocess
import sys
import zipfile

from app_info import APP_NAME, PRODUCT_NAME, COMPANY_NAME, COPYRIGHT, DESCRIPTION

IMG_DIR = "img"
VER_DIR = "version"
BUILD_DIR = "build"
VERSION_FILE = os.path.join(VER_DIR, "version.txt")
BUILD_ID_FILE = os.path.join(VER_DIR, "build_id.txt")
ICON_FILE = os.path.join(IMG_DIR, "app.ico")
VERSION_INFO_FILE = os.path.join(BUILD_DIR, "file_version_info.txt")
LEAKCHECK = os.environ.get("LEAKCHECK_SCRIPT") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "shared", "Tools", "leakcheck", "leakcheck.py"
)


def make_icon_if_missing():
    """アケコンレバー＋8方向ガイド風の専用アイコンを生成する"""
    if os.path.exists(ICON_FILE):
        return
    os.makedirs(IMG_DIR, exist_ok=True)
    from PIL import Image, ImageDraw

    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # 濃いネイビー角丸背景
    d.rounded_rectangle([12, 12, size - 12, size - 12], radius=48, fill=(13, 17, 23, 255), outline=(56, 189, 248, 255), width=8)
    # ガイド円
    d.ellipse([44, 44, size - 44, size - 44], fill=(22, 27, 34, 255), outline=(48, 54, 61, 255), width=6)
    # シャフト（右下に倒した波動拳斜め 3 イメージ！）
    cx, cy = size // 2, size // 2
    bx, by = cx + 38, cy + 38
    d.line([cx, cy, bx, by], fill=(201, 209, 217, 255), width=16)
    # 中心軸
    d.ellipse([cx - 14, cy - 14, cx + 14, cy + 14], fill=(72, 79, 88, 255))
    # レバーボール（シアン発光＋ハイライト）
    d.ellipse([bx - 42, by - 42, bx + 42, by + 42], fill=(47, 129, 247, 255), outline=(255, 255, 255, 230), width=5)
    d.ellipse([bx - 24, by - 26, bx - 4, by - 6], fill=(220, 245, 255, 210))

    img.save(ICON_FILE, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(f"アイコンを生成しました: {ICON_FILE}")


def generate_version_info(version, build_id, exe_name):
    nums = [int(n) for n in re.findall(r"\d+", version)][:4]
    nums += [0] * (4 - len(nums))
    vers = tuple(nums)
    strings = {
        "CompanyName": COMPANY_NAME,
        "FileDescription": DESCRIPTION,
        "FileVersion": f"{version} (Build {build_id})",
        "InternalName": APP_NAME,
        "LegalCopyright": COPYRIGHT,
        "OriginalFilename": f"{exe_name}.exe",
        "ProductName": PRODUCT_NAME,
        "ProductVersion": version,
    }
    rows = ",\n          ".join(f"StringStruct({k!r}, {v!r})" for k, v in strings.items())
    content = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={vers},
    prodvers={vers},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '040904B0',
        [
          {rows}
        ])
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
    with open(VERSION_INFO_FILE, "w", encoding="utf-8") as f:
        f.write(content)


def build():
    for d in (IMG_DIR, VER_DIR, BUILD_DIR):
        os.makedirs(d, exist_ok=True)
    make_icon_if_missing()

    version = open(VERSION_FILE, encoding="utf-8").read().strip() if os.path.exists(VERSION_FILE) else "1.0.0"
    build_id = datetime.datetime.now().strftime("%Y%m%d%H%M")
    with open(BUILD_ID_FILE, "w", encoding="utf-8") as f:
        f.write(build_id)

    generate_version_info(version, build_id, PRODUCT_NAME)

    import PyInstaller.__main__  # type: ignore

    opts = [
        "main.py",
        "--onefile",
        "--noconsole",
        "--clean",
        "--noconfirm",
        f"--name={PRODUCT_NAME}",
        f"--specpath={BUILD_DIR}",
        f"--version-file={os.path.abspath(VERSION_INFO_FILE)}",
        f"--icon={os.path.abspath(ICON_FILE)}",
        f"--add-data={os.path.abspath(VERSION_FILE)};{VER_DIR}",
        f"--add-data={os.path.abspath(BUILD_ID_FILE)};{VER_DIR}",
        f"--add-data={os.path.abspath(ICON_FILE)};{IMG_DIR}",
    ]
    exe = os.path.join("dist", f"{PRODUCT_NAME}.exe")
    old_exe = os.path.join("dist", f"{PRODUCT_NAME}_prev.exe")
    if os.path.exists(old_exe):
        try:
            os.remove(old_exe)
        except OSError:
            pass
    if os.path.exists(exe):
        try:
            with open(exe, "r+b"):
                pass
        except PermissionError:
            # 起動中の exe は削除できないがリネーム退避なら上書き可能
            os.replace(exe, old_exe)
            print(f"起動中の旧版を退避しました: {old_exe}")

    print(f"[dist\\{PRODUCT_NAME}.exe] のビルドを開始します...")
    PyInstaller.__main__.run(opts)

    exe = os.path.join("dist", f"{PRODUCT_NAME}.exe")
    if os.path.exists(LEAKCHECK) and os.path.exists(exe):
        subprocess.run([sys.executable, LEAKCHECK, exe], check=False)

    # GitHub Releases 配布用 ZIP を作成（常に同じファイル名で latest URL を固定）
    zip_path = os.path.join("dist", f"{PRODUCT_NAME}.zip")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.write(exe, arcname=os.path.basename(exe))
        for doc in ("README.md", "LICENSE", "THIRD_PARTY_LICENSES.txt"):
            if os.path.exists(doc):
                zf.write(doc, arcname=doc)
    print(f"ビルド完了: {os.path.abspath(exe)}")
    print(f"配布ZIP作成: {os.path.abspath(zip_path)}")

    # ふだん使うのは I:\Dev\bin の exe。bin へコピーする（起動中だったら起動し直す）
    to_bin("if_running", built=exe)


def to_bin(launch=True, built=None):
    """ビルドした物を I:\\Dev\\bin へコピーする（ふだん使うのは bin の exe。決まりは I:\\Dev\\AGENTS.md）。
    update_bin.py が、起動中の bin の exe を閉じ、コピー、ショートカットと app.json の版の更新、
    家のサーバへの push、bin の exe の起動までする。
    launch：True ならコピーのあと起動、"if_running" なら起動中だったときだけ起動し直す。
    built：今回ビルドした物（exe の名前に版番号が付くアプリ用。app.json の dist を書き換える）。
    bin を使わない（app.json に bin が無い）・失敗したときは False"""
    import json, os, subprocess, sys
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        with open(os.path.join(here, "app.json"), encoding="utf-8") as f:
            app = json.load(f)
    except (OSError, ValueError):
        return False
    if not app.get("bin"):
        return False
    tool, d = None, here
    while tool is None:
        if os.path.exists(os.path.join(d, "shared", "Tools", "appmgr", "update_bin.py")):
            tool = os.path.join(d, "shared", "Tools", "appmgr", "update_bin.py")
        elif os.path.dirname(d) == d:
            print("警告: update_bin.py が見つからないので、bin へコピーしませんでした。")
            return False
        else:
            d = os.path.dirname(d)
    cmd = [sys.executable, tool, app["name"], "--yes", "--launch" if launch is True else "--relaunch"]
    if built:
        cmd += ["--dist", os.path.abspath(built)]
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL)
    if r.returncode:
        print("警告: bin へのコピーに失敗しました。")
    return r.returncode == 0


if __name__ == "__main__":
    build()
