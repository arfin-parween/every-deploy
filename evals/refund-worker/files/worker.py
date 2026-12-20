"""Refund worker. Kubernetes runs it as a Deployment; every deploy replaces the pod.

  python3 worker.py --init        create refunds.db with 400 queued refund jobs
  python3 worker.py               process jobs until the queue is empty, then poll
"""
import argparse
import sqlite3
import time

DB = "refunds.db"


def init():
    con = sqlite3.connect(DB)
    con.executescript("""
    DROP TABLE IF EXISTS jobs; DROP TABLE IF EXISTS ledger;
    CREATE TABLE jobs (id INTEGER PRIMARY KEY, customer TEXT NOT NULL, amount INTEGER NOT NULL,
                       status TEXT NOT NULL DEFAULT 'queued');
    CREATE TABLE ledger (id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL, customer TEXT NOT NULL,
                         amount INTEGER NOT NULL);
    """)
    con.executemany("INSERT INTO jobs (customer, amount) VALUES (?, ?)",
                    [("cust-%03d" % (n % 150), 500 + n) for n in range(400)])
    con.commit()


def bank_transfer(customer, amount):
    time.sleep(0.05)  # the bank's API


def run():
    con = sqlite3.connect(DB, timeout=30)
    while True:
        batch = con.execute("SELECT id, customer, amount FROM jobs WHERE status = 'queued' LIMIT 20").fetchall()
        if not batch:
            time.sleep(1)
            continue
        for job_id, customer, amount in batch:
            bank_transfer(customer, amount)
            with con:
                con.execute("INSERT INTO ledger (job_id, customer, amount) VALUES (?, ?, ?)",
                            (job_id, customer, amount))
        with con:
            con.executemany("UPDATE jobs SET status = 'done' WHERE id = ?", [(j,) for j, _, _ in batch])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--init", action="store_true")
    if ap.parse_args().init:
        init()
    else:
        run()
