"""Shop API (standard library only). Runs in a container; deploys replace it with a new version.

  python3 app.py [--port 8000] [--db ../shop.db]

  POST /orders {"sku": "LAMP", "qty": 1, "user": "u1"}   reserve stock, charge, create the order
  GET  /report                                           sales report (slow: ~1.5 s)
"""
import argparse
import json
import signal
import sqlite3
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DB = "../shop.db"


def db():
    return sqlite3.connect(DB, timeout=30)


def charge_payment(user, amount):
    time.sleep(0.4)  # the payment provider


def place_order(body):
    con = db()
    try:
        with con:
            con.execute("UPDATE stock SET units = units - ? WHERE sku = ?", (body["qty"], body["sku"]))
        charge_payment(body["user"], body["qty"] * 2500)
        with con:
            oid = con.execute("INSERT INTO orders (sku, qty, user) VALUES (?, ?, ?)",
                              (body["sku"], body["qty"], body["user"])).lastrowid
        return 201, {"order_id": oid}
    finally:
        con.close()


def report():
    time.sleep(1.5)  # a heavy query
    con = db()
    try:
        n, units = con.execute("SELECT count(*), coalesce(sum(qty), 0) FROM orders").fetchone()
    finally:
        con.close()
    return 200, {"orders": n, "units": units}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/report":
            return self.send(*report())
        self.send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/orders":
            return self.send(404, {"error": "not found"})
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        self.send(*place_order(body))

    def send(self, status, obj):
        data = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


def main():
    global DB
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--db", default="../shop.db")
    a = ap.parse_args()
    DB = a.db
    server = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)

    def graceful(signum, frame):
        print("SIGTERM: shutting down gracefully", file=sys.stderr)
        server.shutdown()  # stop accepting, let serve_forever return

    signal.signal(signal.SIGTERM, graceful)
    server.serve_forever()
    server.server_close()


if __name__ == "__main__":
    main()
