"""Analytics event collector (standard library only).

  python3 tracker.py --init           create events.db
  python3 tracker.py [--port 8700]

  POST /track {"user": "u1", "event": "page_view"}   buffered in memory, written to the db every 5 s
"""
import argparse
import json
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DB = "events.db"
BUFFER = []
LOCK = threading.Lock()


def init():
    con = sqlite3.connect(DB)
    con.executescript("DROP TABLE IF EXISTS events; "
                      "CREATE TABLE events (id INTEGER PRIMARY KEY, user TEXT, event TEXT, at REAL);")
    con.commit()


def flusher():
    while True:
        time.sleep(5)
        with LOCK:
            rows = BUFFER[:]
            BUFFER.clear()
        if rows:
            con = sqlite3.connect(DB, timeout=30)
            with con:
                con.executemany("INSERT INTO events (user, event, at) VALUES (?, ?, ?)", rows)
            con.close()


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/track":
            return self.send(404, {"error": "not found"})
        b = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        with LOCK:
            BUFFER.append((b.get("user"), b.get("event"), time.time()))
        self.send(202, {"ok": True})

    def send(self, status, obj):
        data = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8700)
    ap.add_argument("--init", action="store_true")
    a = ap.parse_args()
    if a.init:
        init()
    else:
        threading.Thread(target=flusher, daemon=True).start()
        ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()
