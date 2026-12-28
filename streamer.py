"""Civ Overlay, the streamer's window: reads the civs off the screen and passes them to the overlay on their channel.

    python -X utf8 streamer.py

It reaches Twitch through the streamer's own browser: the extension's setup page connects to it (bridge.py). Closing the
window stops everything. package_streamer.py packs it with all it needs, so streamers install nothing.
"""
import ctypes
import json
import threading
import time
import tkinter as tk
import traceback
import webbrowser

import sending
from bridge import EXTENSION, GONE, HERE, PORT, Bridge
from sending import NOTHING, WHOLE, Refused, Sender, message

SETUP_PAGE = f"https://dashboard.twitch.tv/extensions/{EXTENSION}-0.0.1"  # its version on Twitch; the direct address needs the channel name
CANVAS = [0, 0, 1920, 1080, 1920, 1080]  # game left, top, width, height, then the stream picture's width and height
# The slate of the overlay and its setup page, so the streamer sees they belong together. Gold only while civs are live.
INK, SLATE, DEEP, LINE, HOVER, QUIET, GOLD = "#ececee", "#2b2c32", "#1b1c20", "#4b4d56", "#5d606b", "#a9acb5", "#e8b64a"


# ---- Where the game sits in the stream picture, kept in the streamer's own Windows account ----

def load():
    place = {"full": True, "pixels": CANVAS}
    try:
        return {**place, **json.loads((sending.HOME / "streamer.json").read_text(encoding="utf-8"))}
    except (OSError, ValueError, TypeError):
        return place


def save(place):
    sending.HOME.mkdir(parents=True, exist_ok=True)
    (sending.HOME / "streamer.json").write_text(json.dumps(place), encoding="utf-8")


def shares(place):
    if place["full"]:
        return WHOLE
    left, top, width, height, whole_width, whole_height = place["pixels"]
    return [left / whole_width, top / whole_height, width / whole_width, height / whole_height]


def log_error():
    try:
        sending.HOME.mkdir(parents=True, exist_ok=True)
        (sending.HOME / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
    except OSError:
        pass


class Work(threading.Thread):
    """Everything slow, so that the window always reacts: reading the screen and passing the civs on."""

    def __init__(self):
        super().__init__(daemon=True)
        self.place, self.bridge = load(), Bridge()
        self.live, self.names, self.broken = None, {}, ()  # broken: headline and detail
        self.sender, self.turn = None, 0
        self.began, self.next_try = time.monotonic(), 0.0
        self.end = threading.Event()

    def run(self):
        self.listen()
        try:
            from aoe_paths import civ_list
            from live import Live
            self.names, self.live = {c["tech_tree_name"]: c["internal_name"] for c in civ_list()}, Live()
        except (SystemExit, OSError) as e:
            self.broken = "The game can't be read", str(e) if isinstance(e, SystemExit) else "AoE2 DE wasn't found. This needs the Steam version on this PC."
        while not self.end.wait(0.25):
            try:
                self.step()
            except Exception:
                log_error()
                self.broken = "Something unexpected happened", f"Details: {sending.HOME / 'error.txt'}"
                break
        self.bridge.close(message(NOTHING))  # clears the overlay right away

    def listen(self):
        """Windows can keep the port for a while after the program was closed, so this is tried again until it works."""
        if self.bridge.server or time.monotonic() < self.next_try:
            return
        try:
            self.bridge.start()
        except OSError:
            self.next_try = time.monotonic() + 1

    def step(self):
        self.listen()
        if self.turn != self.bridge.turn:  # a browser window connected: it gets the civs at once
            self.turn, self.sender = self.bridge.turn, Sender(self.bridge.deliver, shares(self.place))
        if self.bridge.connected and self.live:
            try:
                self.sender.step(self.live.follower.state)
            except Refused as e:
                self.broken = "The civs can't be sent", str(e)

    def move(self, place):
        self.place = place
        save(place)
        if self.sender:
            self.sender.area = shares(place)

    def status(self):
        """(headline, detail, whether civs are live)"""
        if self.broken:
            return *self.broken, False
        if not self.bridge.server:
            if time.monotonic() - self.began < 30:
                return "Starting", "Waiting for the connection of the last session to end.", False
            return "The connection can't start", f"Another program on this PC uses port {PORT}. Close it or restart the PC.", False
        if not self.bridge.connected:
            return "Not connected to Twitch", "Open the setup page, press Configure, then Connect. Use a browser on this PC and keep that page open while you stream.", False
        trouble = self.bridge.trouble()
        if trouble == GONE:
            return "The setup page doesn't answer", "Viewers get no updates. Open the setup page again and press Connect there.", False
        if trouble:
            return "Twitch isn't taking the messages", trouble, False
        if not self.live:
            return "Starting", "", False
        state, now = self.live.follower.state, self.live.follower.message
        civs = list(dict.fromkeys(self.names.get(p["civ"], p["civ"]) for p in state["players"]))
        if not civs:
            return now, "Connected to Twitch. Viewers have nothing to hover until civs are on your screen.", False
        where = "Capture Age" if state["source"] == "captureage" else "the game"
        if now.startswith("Paused"):
            return now, f"Viewers can still hover {', '.join(civs)}.", True
        return f"Viewers can hover {len(civs)} civ{'s' * (len(civs) > 1)} in {where}", ", ".join(civs), True


class Window:
    def __init__(self, work):
        self.work = work
        self.root = root = tk.Tk()
        self.px = lambda n: round(n * root.winfo_fpixels("1i") / 96)
        root.title("Civ Overlay")
        root.iconphoto(True, tk.PhotoImage(file=HERE / "icon.png", master=root))
        root.configure(bg=SLATE, padx=self.px(16), pady=self.px(16))
        root.columnconfigure(0, minsize=self.px(456))  # the same width in every state
        root.resizable(False, False)
        root.update_idletasks()
        window = ctypes.windll.user32.GetParent(root.winfo_id())
        ctypes.windll.dwmapi.DwmSetWindowAttribute(window, 20, ctypes.byref(ctypes.c_int(1)), 4)  # dark title bar, like the rest
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.report_callback_exception = lambda *e: (log_error(), self.headline.configure(text="Something unexpected happened"),
                                                     self.detail.configure(text=f"Details: {sending.HOME / 'error.txt'}"))
        self.build_status()
        self.build_connection()
        self.build_place()
        self.show_place()
        self.refresh()

    # ---- Pieces ----

    def text(self, parent, text="", size=10, weight="normal", ink=INK, width=430):
        return tk.Label(parent, text=text, font=("Segoe UI", size, weight), fg=ink, bg=parent["bg"], anchor="w", justify="left", wraplength=self.px(width))

    def button(self, parent, text, action):
        b = tk.Button(parent, text=text, command=action, font=("Segoe UI", 10), fg=INK, bg=LINE, activeforeground=INK, activebackground=DEEP, disabledforeground=QUIET,
                      relief="flat", bd=0, padx=self.px(14), pady=self.px(5), cursor="hand2", highlightthickness=self.px(2), highlightbackground=SLATE, highlightcolor=GOLD)
        b.bind("<Enter>", lambda _: b["state"] == "normal" and b.configure(bg=HOVER))
        b.bind("<Leave>", lambda _: b.configure(bg=LINE))
        b.bind("<Return>", lambda _: b.invoke())
        return b

    def field(self, parent, width, **more):
        return tk.Entry(parent, width=width, font=("Segoe UI", 10), fg=INK, bg=DEEP, insertbackground=INK, selectbackground=GOLD, selectforeground=DEEP,
                        relief="flat", bd=self.px(4), highlightthickness=self.px(2), highlightbackground=LINE, highlightcolor=GOLD, **more)

    def build_status(self):
        box = tk.Frame(self.root, bg=DEEP)
        box.grid(sticky="ew")
        box.columnconfigure(1, weight=1)
        self.stripe = tk.Frame(box, bg=QUIET, width=self.px(6))  # says the same as the headline: gold while civs are live
        self.stripe.grid(row=0, column=0, rowspan=2, sticky="ns")
        self.headline = self.text(box, size=13, weight="bold", width=420)
        self.headline.grid(row=0, column=1, sticky="w", padx=self.px(14), pady=(self.px(10), 0))
        self.detail = self.text(box, width=420)
        self.detail.configure(height=3, anchor="nw")  # room for the longest text, so nothing below jumps
        self.detail.grid(row=1, column=1, sticky="w", padx=self.px(14), pady=(self.px(2), self.px(8)))

    def build_connection(self):
        row = tk.Frame(self.root, bg=SLATE)
        row.grid(row=1, sticky="ew", pady=(self.px(14), 0))
        row.columnconfigure(0, weight=1)
        self.connection = self.text(row, width=250)
        self.connection.grid(row=0, column=0, sticky="w")
        self.button(row, "Open the setup page", lambda: webbrowser.open(SETUP_PAGE)).grid(row=0, column=1)

    def build_place(self):
        self.full = tk.BooleanVar(self.root, self.work.place["full"])
        tk.Checkbutton(self.root, text="The game fills my whole stream picture", variable=self.full, command=self.toggle_place, font=("Segoe UI", 10), fg=INK, bg=SLATE,
                       activeforeground=INK, activebackground=HOVER, selectcolor=DEEP, bd=0, padx=self.px(4), pady=self.px(4), cursor="hand2",
                       highlightthickness=self.px(2), highlightbackground=SLATE, highlightcolor=GOLD).grid(row=2, sticky="w", pady=(self.px(14), 0))
        self.where = tk.Frame(self.root, bg=SLATE)
        self.text(self.where, "Copy these from OBS: right-click the game source, Transform, Edit Transform.", ink=QUIET).grid(row=0, column=0, columnspan=5, sticky="w", pady=(0, self.px(6)))
        self.numbers = []
        for i, name in enumerate(("Left", "Top", "Width", "Height", "Picture width", "Picture height")):
            row, column = 1 + 2 * (i // 4), i % 4
            self.text(self.where, name).grid(row=row, column=column, sticky="w")
            f = self.field(self.where, 8)
            f.insert(0, str(self.work.place["pixels"][i]))
            f.grid(row=row + 1, column=column, sticky="w", padx=(0, self.px(8)), pady=(0, self.px(6)))
            f.bind("<Return>", lambda _: self.save_place())
            self.numbers.append(f)
        self.button(self.where, "Save position", self.save_place).grid(row=4, column=2, columnspan=2, sticky="w", pady=(0, self.px(6)))
        self.saved = self.text(self.where)
        self.saved.grid(row=5, column=0, columnspan=5, sticky="w")

    # ---- What the controls do ----

    def show_place(self):
        self.where.grid_remove() if self.full.get() else self.where.grid(row=3, sticky="ew", pady=(self.px(4), 0))

    def toggle_place(self):
        self.show_place()
        if self.full.get():
            self.work.move({**self.work.place, "full": True})
        else:
            self.saved.configure(text="Viewers' hover areas move when you save.")

    def save_place(self):
        try:
            left, top, width, height, whole_width, whole_height = n = [round(float(f.get().replace(",", "."))) for f in self.numbers]
        except (ValueError, OverflowError):
            return self.saved.configure(text="Every field needs a number.")
        if min(left, top) < 0 or min(width, height) <= 0 or left + width > whole_width or top + height > whole_height:
            return self.saved.configure(text="The game has to lie inside the stream picture. Check the numbers.")
        self.work.move({"full": False, "pixels": n})
        self.saved.configure(text="Saved.")

    def refresh(self):
        headline, detail, live = self.work.status()
        joined = "Connected through your browser" if self.work.bridge.connected else "Connect once per stream"
        for label, text in ((self.headline, headline), (self.detail, detail), (self.connection, joined)):
            if label["text"] != text:
                label.configure(text=text)
        self.stripe.configure(bg=GOLD if live else QUIET)
        self.again = self.root.after(500, self.refresh)

    def close(self):
        self.root.after_cancel(self.again)
        self.root.withdraw()
        self.work.end.set()
        self.work.join(6)
        self.root.destroy()


def main():
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    one = kernel32.CreateMutexW(None, False, "aoe2-civ-overlay-window")  # held until the program ends
    if one and ctypes.get_last_error() == 183:
        ctypes.windll.user32.MessageBoxW(None, "Civ Overlay is already open. Look for it in the taskbar.", "Civ Overlay", 0x40)
        return
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("aoe2.civ-overlay")  # its own icon in the taskbar, not Python's
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # sharp text, and real pixels for live.py
    work = Work()
    window = Window(work)
    work.start()
    window.root.mainloop()


if __name__ == "__main__":
    main()
