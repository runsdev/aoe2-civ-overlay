"""What goes out and when. twitch.py sends it with the extension's own key, streamer.py through the streamer's browser (bridge.py).

Only civ names and emblem positions are sent, never pictures. live.py describes what is read from the screen.
"""
import ctypes
import json
import os
import time
import urllib.error
import urllib.request
from ctypes import wintypes
from pathlib import Path

HOME = Path(os.environ["LOCALAPPDATA"]) / "aoe2-civ-overlay"
REPEAT = 10        # seconds between repeats, so that viewers who just joined get the civs too
SPACING = 1        # seconds between two messages at least; Twitch allows 100 a minute
LIMIT = 5 * 1024   # bytes in one message
WHOLE = [0, 0, 1, 1]
NOTHING = {"source": "game", "players": []}


class Refused(Exception):
    """The message won't be taken with these settings, so trying again is pointless."""


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _windows_crypt(name, data):
    given, out = Blob(len(data), ctypes.create_string_buffer(data, len(data))), Blob()
    if not getattr(ctypes.windll.crypt32, name)(ctypes.byref(given), None, None, None, None, 1, ctypes.byref(out)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        ctypes.windll.kernel32.LocalFree(out.data)


def protect(data):
    """Encrypted by Windows for this user account."""
    return _windows_crypt("CryptProtectData", data)


def unprotect(data):
    return _windows_crypt("CryptUnprotectData", data)


def message(state, area=WHOLE):
    """The overlay's state as text. `area` is where the game sits in the stream picture: left, top, width, height."""
    left, top, width, height = area
    players = [{"civ": p["civ"], "at": p["at"], "x": round(left + p["x"] * width, 4), "y": round(top + p["y"] * height, 4),
                "w": round(p["w"] * width, 4), "h": round(p["h"] * height, 4)} for p in state["players"]]
    return json.dumps({"v": 1, "source": state["source"], "players": players}, separators=(",", ":"))


def post(url, body, headers):
    """Raises Refused if trying again is pointless, OSError if it isn't."""
    request = urllib.request.Request(url, body, {"Content-Type": "application/json", "User-Agent": "civ-overlay", **headers})
    try:
        urllib.request.urlopen(request, timeout=10).close()
    except urllib.error.HTTPError as e:
        try:
            reason = json.loads(e.read()).get("message", "")
        except (ValueError, OSError, AttributeError):
            reason = ""
        if e.code in (400, 401, 403, 404, 422):
            raise Refused(f"{e.code}{': ' + reason if reason else ''}") from None
        raise OSError(f"the server answered {e.code}") from None


class Sender:
    """Sends on every change and repeats in between. After a failure it waits longer each time, up to a minute."""

    def __init__(self, deliver, area=WHOLE, clock=time.monotonic):
        self.deliver, self.area, self.clock = deliver, area, clock  # deliver(text) sends one message
        self.sent, self.next, self.failures, self.trouble = None, 0.0, 0, ""
        self.last = -SPACING

    def step(self, state):
        now, text = self.clock(), message(state, self.area)
        if now < self.next and (text == self.sent or self.failures or now - self.last < SPACING):
            return
        self.last = now
        try:
            if len(text.encode()) > LIMIT:
                raise Refused(f"the message is larger than Twitch's limit of {LIMIT} bytes")
            self.deliver(text)
        except OSError as e:
            self.failures += 1
            wait = min(60, 5 * 2 ** (self.failures - 1))
            self.next = now + wait
            self.say(f"Not sent: {getattr(e, 'reason', None) or e}. Trying again in {wait} s")
            return
        if self.failures:
            self.say("Sending again")
        self.sent, self.next, self.failures, self.trouble = text, now + REPEAT, 0, ""

    def say(self, text):
        self.trouble = text
        print(time.strftime("%H:%M:%S"), text, flush=True)
