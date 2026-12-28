"""Build civ-overlay-for-streamers.zip: the program with its own copy of Python, so streamers install nothing.

    python -X utf8 package_streamer.py

Everything comes from the Python on this PC; nothing is downloaded or uploaded. The package has no game files (the
program reads the emblems from the streamer's own game) and no secret key.
"""
import py_compile
import shutil
import sys
import tempfile
import zipfile
from importlib.util import find_spec
from pathlib import Path

HERE = Path(__file__).resolve().parent
ZIP = HERE / "civ-overlay-for-streamers.zip"
NAME = "Civ Overlay"
PYTHON = Path(sys.base_prefix)
PROGRAM = ("streamer.py", "bridge.py", "bridge.html", "icon.png", "sending.py", "live.py", "screen.py", "find_emblems.py", "match_civs.py", "aoe_paths.py")
RUNTIME = ("pythonw.exe", "python3.dll", "python{0}{1}.dll", "vcruntime140.dll", "vcruntime140_1.dll")
DLLS = ("_ctypes.pyd", "_socket.pyd", "_ssl.pyd", "_hashlib.pyd", "select.pyd", "unicodedata.pyd", "_tkinter.pyd", "_bz2.pyd", "_lzma.pyd",
        "libffi-8.dll", "libssl-3.dll", "libcrypto-3.dll", "tcl86t.dll", "tk86t.dll", "zlib1.dll")
NOT_NEEDED = {"test", "tests", "idlelib", "turtledemo", "ensurepip", "venv", "site-packages", "pydoc_data", "lib2to3", "__pycache__", "_pyrepl",
              "f2py", "_pyinstaller", "typing", "include", "demos", "tzdata", "msgs", "images"}
HEAVY = ("_avif", "_webp", "_imagingft", "_imagingcms", "_imagingmath", "_imagingmorph", "_imagingtk", "_simd", "_tests", "_umath_tests")
START = f"""@echo off
rem Opens Civ Overlay. The program is in the app folder next to this file.
start "" "%~dp0app\\pythonw.exe" "%~dp0app\\program\\streamer.py"
"""
README = """Civ Overlay for Twitch

Viewers of your stream can hover the civ emblems in AoE2 or Capture Age and open the tech tree.
This program finds the civs on your screen. Your own browser passes them on to Twitch.


Set it up once

1. Extract the whole zip. The program doesn't run from inside it.
2. Install the "AOE2 Civ Tech Tree Overlay" extension on your Twitch channel and activate it as an overlay.


Every stream

1. Open "Civ Overlay" (Windows may ask whether you trust it).
2. Press "Open the setup page". Log in to Twitch as the channel's owner if it asks, then press
   "Configure".
3. Press "Connect to Civ Overlay" there. A small window opens. If your browser blocks it, allow pop-ups for the page.
4. Keep the setup page and the small window open until your stream ends. You can minimise both.

Closing Civ Overlay or the small window clears the overlay.


What it needs

- Windows 10 or 11 and the Steam version of AoE2 DE. Capture Age works too.
- The browser on the same PC as the game. Tested with Chrome.
- AoE2 or Capture Age visible on your screen, with the score showing.
- If the game doesn't fill your whole stream picture, untick that box and enter its position from OBS.


If viewers stop getting civs

The window of Civ Overlay says what is wrong. If the setup page doesn't answer, your browser may have put its tab to
sleep: open it again and press Connect. In Chrome you can prevent this under Settings, Performance, "Always keep these
sites active", by adding dashboard.twitch.tv.


What it does with your screen

It looks at two parts of the game window, the top bar and the emblems in the score, every 2 seconds. It also reads the
civs from your newest AoE2 recording. It sends the civs and the emblem positions, and nothing else: no pictures, no
player names. Nothing is read while another window covers those parts. The program itself only talks to your browser.


Remove it

Delete this folder and %LOCALAPPDATA%\\aoe2-civ-overlay
"""


def wanted(path, root):
    parts = path.relative_to(root).parts
    return path.is_file() and not NOT_NEEDED.intersection(parts[:-1]) and path.suffix not in (".pyi", ".lib", ".pyc", ".a", ".h", ".c") \
        and not (path.suffix == ".pyd" and path.name.startswith(HEAVY))


def copy_tree(source, target):
    for p in source.rglob("*"):
        if wanted(p, source):
            to = target / p.relative_to(source)
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, to)


def standard_library(target):
    """Python's own modules, compiled. The recorded file names are short ones, not paths on this PC."""
    root = PYTHON / "Lib"
    with tempfile.TemporaryDirectory() as t, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(root.rglob("*.py")):
            if wanted(p, root):
                name = p.relative_to(root).as_posix()
                try:
                    done = py_compile.compile(str(p), str(Path(t) / "one.pyc"), name, doraise=True, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
                except py_compile.PyCompileError:
                    continue  # templates that aren't meant to run
                z.write(done, name + "c")


def build(folder):
    app = folder / "app"
    (app / "program").mkdir(parents=True)
    version = sys.version_info
    for name in RUNTIME:
        shutil.copyfile(PYTHON / name.format(*version), app / name.format(*version))
    for name in DLLS:
        shutil.copyfile(PYTHON / "DLLs" / name, app / name)
    standard_library(app / f"python{version[0]}{version[1]}.zip")
    # With this file Python looks nowhere else, whatever is installed on the streamer's PC.
    (app / f"python{version[0]}{version[1]}._pth").write_text(f"python{version[0]}{version[1]}.zip\n.\npackages\nprogram\n", encoding="utf-8")
    for name in ("numpy", "PIL"):
        copy_tree(Path(find_spec(name).origin).parent, app / "packages" / name)
    copy_tree(Path(find_spec("numpy").origin).parent.parent / "numpy.libs", app / "packages" / "numpy.libs")
    for name in ("tcl8.6", "tk8.6"):
        copy_tree(PYTHON / "tcl" / name, app / "tcl" / name)
    for name in PROGRAM:
        shutil.copyfile(HERE / name, app / "program" / name)
    licenses = app / "licenses"
    licenses.mkdir()
    shutil.copyfile(HERE / "LICENSE", licenses / "Civ Overlay.txt")
    shutil.copyfile(PYTHON / "LICENSE.txt", licenses / "Python.txt")
    site = Path(find_spec("numpy").origin).parent.parent
    for info in (*site.glob("numpy-*.dist-info"), *site.glob("pillow-*.dist-info")):
        for p in info.rglob("*"):
            if p.is_file() and p.name.upper().startswith(("LICENSE", "COPYING")):
                shutil.copyfile(p, licenses / f"{info.name.split('-')[0]} {'_'.join(p.relative_to(info).parts[1:] or [p.name])}")
    (folder / f"{NAME}.cmd").write_bytes(START.replace("\n", "\r\n").encode())
    (folder / "Read me.txt").write_bytes(README.replace("\n", "\r\n").encode())


def main():
    with tempfile.TemporaryDirectory() as t:
        folder = Path(t) / NAME
        folder.mkdir()
        build(folder)
        files = sorted(p for p in folder.rglob("*") if p.is_file())
        with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for p in files:
                z.write(p, p.relative_to(folder.parent).as_posix())
        size = sum(p.stat().st_size for p in files)
    print(f"{ZIP.name}: {len(files)} files, {ZIP.stat().st_size / 1e6:.0f} MB, {size / 1e6:.0f} MB extracted. Nothing was uploaded.")


if __name__ == "__main__":
    main()
