"""Follow the emblems on screen while AoE2 or Capture Age is open.

Only two parts of that program's window are read: the top bar and the score area. Nothing is read while
another window covers them. Pictures stay in memory: they are not saved, and only this PC can load them.
"""
import ctypes
import os
import threading
import time
from collections import Counter
from ctypes import wintypes
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")  # before numpy: it would set memory aside for every processor core

import numpy as np
from PIL import Image

from match_civs import latest_replay, read_players
from screen import SIDE, TOP, agree, count, follow, locate, to_state

EVERY = 2.0           # seconds between looks
IDLE = 5.0            # the same while neither program is open
FRESH = 180           # a replay written this recently belongs to the match being played
SLOW_SEARCH = 30      # seconds between searches through every civ
MISSES = 3            # looks without the emblems before the overlay clears
STEP = 20             # pixels between the points checked for other windows on top

user32, gdi32, kernel32 = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.kernel32
HANDLE = ctypes.c_void_p
for f, result, args in (
    (user32.GetDC, HANDLE, [HANDLE]), (user32.ReleaseDC, ctypes.c_int, [HANDLE, HANDLE]),
    (user32.WindowFromPoint, HANDLE, [wintypes.POINT]), (user32.GetAncestor, HANDLE, [HANDLE, wintypes.UINT]),
    (user32.SetProcessDpiAwarenessContext, wintypes.BOOL, [HANDLE]),
    (gdi32.CreateCompatibleDC, HANDLE, [HANDLE]), (gdi32.CreateCompatibleBitmap, HANDLE, [HANDLE, ctypes.c_int, ctypes.c_int]),
    (gdi32.SelectObject, HANDLE, [HANDLE, HANDLE]), (gdi32.DeleteObject, wintypes.BOOL, [HANDLE]), (gdi32.DeleteDC, wintypes.BOOL, [HANDLE]),
    (gdi32.BitBlt, wintypes.BOOL, [HANDLE] + [ctypes.c_int] * 4 + [HANDLE, ctypes.c_int, ctypes.c_int, wintypes.DWORD]),
    (gdi32.GetDIBits, ctypes.c_int, [HANDLE, HANDLE, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]),
    (kernel32.OpenProcess, HANDLE, [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]), (kernel32.CloseHandle, wintypes.BOOL, [HANDLE]),
    (kernel32.QueryFullProcessImageNameW, wintypes.BOOL, [HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]),
    (kernel32.GetCurrentProcess, HANDLE, []), (kernel32.SetPriorityClass, wintypes.BOOL, [HANDLE, wintypes.DWORD]),
):
    f.restype, f.argtypes = result, args
EACH_WINDOW = ctypes.WINFUNCTYPE(wintypes.BOOL, HANDLE, wintypes.LPARAM)


def program(hwnd):
    """"game", "captureage" or None for a window."""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(HANDLE(hwnd), ctypes.byref(pid))
    process = kernel32.OpenProcess(0x1000, False, pid.value)  # may only ask for its name
    if not process:
        return None
    name, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
    ok = kernel32.QueryFullProcessImageNameW(process, 0, name, ctypes.byref(size))
    kernel32.CloseHandle(process)
    exe = Path(name.value).name.lower() if ok else ""
    return "game" if exe == "aoe2de_s.exe" else "captureage" if exe.startswith("captureage") else None


def area(hwnd):
    """Screen position and size of a window's contents, or None if it is minimised or too small to be a match."""
    if user32.IsIconic(HANDLE(hwnd)) or not user32.IsWindowVisible(HANDLE(hwnd)):
        return None
    r, p = wintypes.RECT(), wintypes.POINT(0, 0)
    user32.GetClientRect(HANDLE(hwnd), ctypes.byref(r))
    user32.ClientToScreen(HANDLE(hwnd), ctypes.byref(p))
    return (p.x, p.y, r.right, r.bottom) if r.right >= 960 and r.bottom >= 540 else None


def pixels(box, share):
    x, y, w, h = box
    left, top, right, bottom = (round(v * s) for v, s in zip(share, (w, h, w, h)))
    return x + left, y + top, right - left, bottom - top


def uncovered(hwnd, box):
    """True if this window is the one on top all over the two areas that are read."""
    for share in (TOP, SIDE):
        x, y, w, h = pixels(box, share)
        for px in (*range(x + 2, x + w - 2, STEP), x + w - 3):
            for py in (*range(y + 2, y + h - 2, STEP), y + h - 3):
                if user32.GetAncestor(user32.WindowFromPoint(wintypes.POINT(px, py)), 2) != hwnd:
                    return False
    return True


def grab(x, y, w, h):
    screen = user32.GetDC(None)
    memory = gdi32.CreateCompatibleDC(screen)
    bitmap = gdi32.CreateCompatibleBitmap(screen, w, h)
    before = gdi32.SelectObject(memory, bitmap)
    try:
        ok = gdi32.BitBlt(memory, 0, 0, w, h, screen, x, y, 0x00CC0020)
        gdi32.SelectObject(memory, before)
        header = np.array([40, w, -h, 1 | 32 << 16, 0, 0, 0, 0, 0, 0], np.int32)
        data = np.empty((h, w, 4), np.uint8)
        if not ok or not gdi32.GetDIBits(memory, bitmap, 0, h, data.ctypes.data, header.ctypes.data, 0):
            return None
        return Image.fromarray(data[..., 2::-1].copy())
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory)
        user32.ReleaseDC(None, screen)


def look():
    """(program, picture) of the match on screen. The picture is black outside the two areas that are read."""
    windows = []

    def each(hwnd, _):
        kind = program(hwnd) if user32.IsWindowVisible(HANDLE(hwnd)) else None
        box = area(hwnd) if kind else None
        if box:
            windows.append((kind, hwnd, box))
        return True

    user32.EnumWindows(EACH_WINDOW(each), 0)
    if not windows:
        return None, None
    for kind, hwnd, box in sorted(windows, key=lambda w: w[0]):  # Capture Age first
        if not uncovered(hwnd, box):
            continue
        picture = Image.new("RGB", box[2:])
        for share in (TOP, SIDE):
            x, y, w, h = pixels(box, share)
            part = grab(x, y, w, h)
            if part is None:
                break
            picture.paste(part, (x - box[0], y - box[1]))
        else:
            if uncovered(hwnd, box):  # nothing opened on top while the picture was taken
                return kind, picture
    return windows[0][0], None


class Follower:
    """Turns pictures into overlay state: finds the emblems once, then only checks where they were."""

    def __init__(self, replay=latest_replay, clock=time.time):
        self.replay, self.clock = replay, clock
        self.state, self.message = {"source": "game", "players": []}, "Waiting for AoE2 or Capture Age"
        self.found, self.last, self.kind, self.misses, self.next_slow, self.tries, self.searches = None, None, None, 0, 0.0, 0, 0
        self.read = (None, [])

    def match(self):
        """(civs of the newest replay, whether it is still being written)"""
        path = self.replay()
        if path is None:
            return [], False
        fresh = self.clock() - path.stat().st_mtime < FRESH
        if self.read[0] != path or not self.read[1]:
            try:
                self.read = (path, [p["civ"] for p in read_players(path)])
            except Exception:  # the header may not be complete in the first second of a match
                self.read = (path, [])
        return self.read[1], fresh

    def clear(self, message):
        self.found, self.misses = None, 0
        self.state, self.message = {"source": self.kind or "game", "players": []}, message

    def step(self, kind, picture):
        if kind is None:
            self.kind = None
            return self.clear("Waiting for AoE2 or Capture Age")
        if picture is None:
            name = "Capture Age" if kind == "captureage" else "the game"
            self.message = f"Paused: another window covers {name}" if self.found else f"Bring {name} to the front"
            return
        if kind != self.kind:
            self.kind, self.last, self.next_slow, self.tries, self.searches = kind, None, 0.0, 0, 0
            self.clear("Looking for the score")
        if self.found:
            now = follow(picture, self.found)
            self.misses = 0 if now and now["whole"] else self.misses + 1
            if now:
                self.show(now, picture)
                if self.misses < MISSES and agree(now):
                    return
                return self.search(picture)  # part of the list can't be read: covered, or another match is showing
            if self.misses < MISSES:
                return
            self.last = self.found
            self.clear("Looking for the score")
        back = self.last and follow(picture, self.last)  # the tech tree or a menu was open for a while
        if back and back["whole"]:
            return self.show(back, picture)
        self.message = "Looking for the score"
        self.search(picture)

    def search(self, picture):
        civs, fresh = self.match()
        self.tries += 1
        due = self.clock() >= self.next_slow
        if civs and fresh:  # an older recording may share civs with the match on screen and hide the others
            found = locate(picture, self.kind, set(civs), any_scale=self.tries % 5 == 0)
            lists = [Counter(k["civ"] for k in hits) for hits in found["lists"].values() if hits] if found else []
            partial = self.kind == "game" and fresh and count(found) >= count(self.found)
            if found and (all(n == Counter(civs) for n in lists) or partial):
                return self.show(found, picture)
        if self.kind == "game" and fresh:
            return
        if due:
            self.searches += 1
            found = locate(picture, self.kind, None) or \
                (self.searches % 3 == 0 and self.kind == "captureage" and locate(picture, self.kind, None, any_scale=True))
            better = found and (count(found) > count(self.found) or (self.misses >= MISSES and count(found) == count(self.found)))
            self.next_slow = self.clock() + SLOW_SEARCH * (4 if self.found and not better else 1)
            if better:
                self.misses = 0
                self.show(found, picture)

    def show(self, found, picture):
        self.found, self.state = found, to_state(found, picture.size)
        place = "Capture Age" if found["source"] == "captureage" else "the game's score"
        self.message = f"Live: {len(self.state['players'])} emblems in {place}"


class Live:
    """Runs the follower in the background; the preview server reads state, message and picture."""

    def __init__(self):
        user32.SetProcessDpiAwarenessContext(HANDLE(-4))        # real pixels on scaled screens
        kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), 0x4000)  # below normal: the game goes first
        self.follower, self.picture, self.cost = Follower(), None, 0.0
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        said = None
        while True:
            start = time.perf_counter()
            try:
                kind, picture = look()
                self.follower.step(kind, picture)
                self.picture = picture or (self.picture if kind else None)
            except Exception as e:
                self.follower.message = f"Capture failed: {e}"
            self.cost = time.perf_counter() - start
            if self.follower.message != said:
                said = self.follower.message
                print(time.strftime("%H:%M:%S"), said, flush=True)
            time.sleep(max(0.2, (EVERY if self.follower.kind else IDLE) - self.cost))
