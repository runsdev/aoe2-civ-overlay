"""The connection to Twitch, without a server or a key: the extension's setup page in the streamer's browser sends.

The setup page opens http://127.0.0.1:38217/ as a small window (bridge.html). That window gets every message from here
and hands it to the setup page, which sends it with the streamer's own Twitch login. Only this PC can reach the address,
and bridge.html talks to no page but this extension's.
"""
import json
import queue
import select
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

EXTENSION = "t1i0wc1oe284cihbat07w67ubfp9c6"
PAGE = f"https://{EXTENSION}.ext-twitch.tv"  # where Twitch serves the setup page from
PORT = 38217      # the same number is in overlay/config.js
PATIENCE = 5      # seconds the setup page may take to answer
GONE = "gone"
HERE = Path(__file__).resolve().parent
POLICY = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"


class Handler(BaseHTTPRequestHandler):
    def allowed(self):
        """Only bridge.html itself: no other website may listen in or push the real window out."""
        own = f"127.0.0.1:{self.server.server_port}"
        return self.headers.get("Host") == own and self.headers.get("Origin", f"http://{own}") == f"http://{own}"

    def do_GET(self):
        path = urlsplit(self.path).path
        if not self.allowed():
            return self.send_error(403)
        if path == "/":
            return self.reply("text/html; charset=utf-8", (HERE / "bridge.html").read_text(encoding="utf-8").replace("$PAGE", self.server.bridge.page).encode())
        if path == "/icon.png":
            return self.reply("image/png", (HERE / "icon.png").read_bytes())
        if path == "/events" and self.headers.get("Sec-Fetch-Site", "same-origin") == "same-origin":
            return self.events()
        self.send_error(404)

    def do_POST(self):
        if self.path != "/answer" or not self.allowed() or "Origin" not in self.headers:
            return self.send_error(403)
        try:
            problem = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 2000))).get("problem", "")
        except (ValueError, AttributeError):
            return self.send_error(400)
        self.server.bridge.answer(str(problem)[:300])
        self.send_response(204)
        self.end_headers()

    def events(self):
        """Stays open and passes on every message until either side ends."""
        self.reply("text/event-stream", b"retry: 2000\n\n", length=False)
        mine = self.server.bridge.join()
        try:
            while True:
                try:
                    text = mine.get(timeout=1)
                except queue.Empty:
                    if select.select([self.connection], [], [], 0)[0]:
                        return  # the window was closed
                    continue
                if text is None:
                    return
                self.wfile.write((text if text.startswith("event:") else f"data: {text}\n\n").encode())
        finally:
            self.server.bridge.leave(mine)

    def reply(self, kind, body, length=True):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        if length:
            self.send_header("Content-Length", str(len(body)))
        for name, value in (("Cache-Control", "no-store"), ("Content-Security-Policy", POLICY), ("X-Content-Type-Options", "nosniff"),
                            ("Cross-Origin-Resource-Policy", "same-origin"), ("Referrer-Policy", "no-referrer")):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # on Windows this would let two programs share the port

    def handle_error(self, request, client_address):
        pass  # the window was closed mid-answer


class Bridge:
    def __init__(self, page=PAGE, port=PORT):
        self.page, self.port = page, port
        self.server, self.lock = None, threading.Lock()
        self.window = None                     # the queue of the browser window that is connected
        self.turn = 0                          # counts the windows, so a new one gets the civs at once
        self.waiting, self.problem = None, ""  # since when an answer is due; what the setup page reported

    def start(self):
        """OSError if another program has the port."""
        server = Server(("127.0.0.1", self.port), Handler)
        server.bridge, self.server = self, server
        threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True).start()

    def join(self):
        with self.lock:
            if self.window:
                self.window.put("event: replaced\ndata: 1\n\n")
                self.window.put(None)
            self.window, self.waiting, self.problem = queue.SimpleQueue(), None, ""
            self.turn += 1
            return self.window

    def leave(self, window):
        with self.lock:
            if self.window is window:
                self.window = None

    @property
    def connected(self):
        return self.window is not None

    def deliver(self, text):
        with self.lock:
            if not self.window:
                raise OSError("the browser window was closed")
            self.window.put(text)
            self.waiting = self.waiting or time.monotonic()

    def answer(self, problem):
        self.waiting, self.problem = None, problem

    def trouble(self):
        """What keeps messages from Twitch: GONE, a reason in words, or nothing."""
        due = self.waiting
        return GONE if due and time.monotonic() - due > PATIENCE else self.problem

    def close(self, last):
        """Sends one last message, gives the browser a moment to pass it on, then ends the connection."""
        if self.connected:
            try:
                self.waiting = None
                self.deliver(last)
                end = time.monotonic() + 2
                while self.waiting and time.monotonic() < end:
                    time.sleep(0.05)
            except OSError:
                pass
        with self.lock:
            if self.window:
                self.window.put(None)
        if self.server:
            self.server.shutdown()
            self.server.server_close()
