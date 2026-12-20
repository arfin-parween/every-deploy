#!/usr/bin/env python3
"""Send SIGTERM to your server in the middle of traffic, the way every deploy does, and count the damage.

  python3 shutdowncheck.py --serve "python3 app.py --port {port}" \\
      --request "GET /report" --request 'POST /orders {"sku": "LAMP", "qty": 1, "user": "u{i}"}' \\
      --setup "python3 seed.py" --check "python3 check.py" [--grace 30] [--trials 5]

  python3 shutdowncheck.py --serve "python3 worker.py" --setup ... --check ...     # no --request: a worker

Each trial: --setup resets the data, the server starts, clients send requests nonstop (--concurrency),
and after --warmup seconds the server gets SIGTERM, like Kubernetes, ECS, systemd, Heroku and docker stop
send it. The script keeps the clients going for a moment, then waits. If the process is still alive after
--grace seconds (Kubernetes default: 30), it gets SIGKILL, as it would in production. Then --check runs:
the rule your data must satisfy (exit non-zero with a message if it's broken).

It reports per trial:
  in flight     requests the server had accepted before SIGTERM
  dropped       of those, how many never got a complete response (connection reset, cut off)
  new requests  sent after the signal: refused at once (fine: traffic moves elsewhere), served
                (fine while draining), or hung until the process died (bad: clients wait, then fail)
  exit          how long until the process was gone, and how: exit code, or killed by SIGKILL at --grace
  rule          --check

Linux and macOS (signals). On Windows, run it under WSL.
Exit status: 0 if every trial dropped nothing, exited on its own within --grace and kept the rule;
1 if not; 2 on a setup problem.
"""
import argparse
import http.client
import os
import random
import re
import shlex
import signal
import socket
import subprocess
import sys
import threading
import time

_IDX = re.compile(r"\{i(?:%(\d+))?\}")


def fill(text, i):
    return _IDX.sub(lambda m: str(i % int(m.group(1))) if m.group(1) else str(i), text)


def sh(cmd):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def parse_request(spec):
    parts = spec.strip().split(None, 2)
    if len(parts) < 2:
        raise SystemExit("bad --request %r: expected 'METHOD /path [body]'" % spec)
    return parts[0].upper(), parts[1], (parts[2] if len(parts) > 2 else None)


class Load:
    def __init__(self, port, specs, concurrency, timeout):
        self.port, self.specs, self.concurrency, self.timeout = port, specs, concurrency, timeout
        self.records = []  # (start, end, outcome, spec_index)
        self.lock = threading.Lock()
        self.stop_at = None
        self.counter = 0
        self.threads = []

    def one(self, i):
        idx = i % len(self.specs)
        method, path, body = self.specs[idx]
        data = fill(body, i).encode() if body is not None else None
        hdrs = {"Content-Type": "application/json"} if data is not None else {}
        start = time.monotonic()
        try:
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=self.timeout)
            c.request(method, fill(path, i), body=data, headers=hdrs)
            r = c.getresponse()
            r.read()
            c.close()
            outcome = "ok" if r.status < 500 else "http %d" % r.status
        except ConnectionRefusedError:
            outcome = "refused"
        except socket.timeout:
            outcome = "timeout"
        except (http.client.HTTPException, OSError) as e:
            outcome = "cut off" if not isinstance(e, ConnectionRefusedError) else "refused"
        with self.lock:
            self.records.append((start, time.monotonic(), outcome, idx))

    def worker(self):
        while True:
            with self.lock:
                if self.stop_at is not None and time.monotonic() >= self.stop_at:
                    return
                i = self.counter
                self.counter += 1
            self.one(i)

    def start(self):
        self.threads = [threading.Thread(target=self.worker, daemon=True) for _ in range(self.concurrency)]
        for t in self.threads:
            t.start()

    def stop(self, at, wait):
        with self.lock:
            self.stop_at = at
        end = time.monotonic() + wait
        for t in self.threads:
            t.join(max(0.1, end - time.monotonic()))


def wait_port(port, proc, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        if proc.poll() is not None:
            return False
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
            return True
        except OSError:
            time.sleep(0.05)
    return False


def kill_group(proc, sig):
    try:
        os.killpg(proc.pid, sig)
    except OSError:
        pass


def one_trial(a, specs, trial, rnd):
    if a.setup:
        r = sh(a.setup.replace("{trial}", str(trial)))
        if r.returncode != 0:
            raise SystemExit("--setup failed:\n" + (r.stderr or r.stdout)[-600:])
    port = free_port()
    argv = shlex.split(a.serve.replace("{port}", str(port)))
    proc = subprocess.Popen(argv, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if specs and not wait_port(port, proc):
        err = proc.stderr.read().decode(errors="replace")[-800:] if proc.poll() is not None else ""
        kill_group(proc, signal.SIGKILL)
        raise SystemExit("server did not start listening on port %d\n%s" % (port, err))
    load = None
    if specs:
        load = Load(port, specs, a.concurrency, a.timeout)
        load.start()
    time.sleep(a.warmup + rnd.uniform(0, a.jitter))
    t_term = time.monotonic()
    if proc.poll() is not None:
        raise SystemExit("the process exited before SIGTERM (exit %s):\n%s" % (
            proc.returncode, proc.stderr.read().decode(errors="replace")[-600:]))
    proc.send_signal(signal.SIGTERM)  # to the process itself, like PID 1 in a container
    killed = False
    try:
        proc.wait(timeout=a.grace)
    except subprocess.TimeoutExpired:
        kill_group(proc, signal.SIGKILL)
        killed = True
        proc.wait()
    t_exit = time.monotonic()
    kill_group(proc, signal.SIGKILL)  # children left behind
    if load:
        load.stop(t_term + a.after, wait=5)
    time.sleep(a.settle)
    rule = None
    if a.check:
        r = sh(a.check)
        if r.returncode != 0:
            rule = ((r.stdout + r.stderr).strip().splitlines() or ["broken"])[-1]
    res = {"exit_after": t_exit - t_term, "killed": killed, "code": proc.returncode, "rule": rule,
           "in_flight": 0, "dropped": 0, "after_refused": 0, "after_hung": 0, "after_ok": 0, "examples": []}
    if load:
        margin = 0.02
        for start, end, outcome, idx in load.records:
            if start < t_term - margin and end > t_term:
                res["in_flight"] += 1
                if outcome != "ok":
                    res["dropped"] += 1
                    if len(res["examples"]) < 3:
                        m, p, _ = specs[idx]
                        res["examples"].append("%s %s: started %.2f s before SIGTERM, %s %.2f s after it" % (
                            m, p, t_term - start, outcome, end - t_term))
            elif start >= t_term:
                if outcome == "ok":
                    res["after_ok"] += 1
                elif outcome == "refused" or end - start < 0.5:
                    res["after_refused"] += 1
                else:
                    res["after_hung"] += 1
    res["bad"] = bool(res["dropped"] or killed or rule or res["after_hung"])
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--serve", required=True, help="command that starts the server or worker ({port})")
    ap.add_argument("--request", action="append", default=[], help="'METHOD /path [JSON body]' ({i}, {i%%K})")
    ap.add_argument("--setup", help="reset the data before each trial ({trial})")
    ap.add_argument("--check", help="rule the data must satisfy after shutdown (non-zero exit = broken)")
    ap.add_argument("--trials", type=int, default=5)
    ap.add_argument("--grace", type=float, default=30, help="seconds before SIGKILL (default 30, as Kubernetes)")
    ap.add_argument("--warmup", type=float, default=2, help="seconds of traffic before SIGTERM (default 2)")
    ap.add_argument("--jitter", type=float, default=0.5, help="random extra seconds before SIGTERM")
    ap.add_argument("--after", type=float, default=1.0, help="seconds clients keep sending after SIGTERM")
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--timeout", type=float, default=60, help="client timeout per request")
    ap.add_argument("--settle", type=float, default=0.3)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args(argv)
    if os.name == "nt":
        print("Signals need Linux or macOS. On Windows, run this under WSL:  wsl python3 shutdowncheck.py ...")
        return 2
    specs = [parse_request(s) for s in a.request]
    rnd = random.Random(a.seed)
    try:
        print("SIGTERM after %.1f-%.1f s%s, SIGKILL if still running %g s later.\n" % (
            a.warmup, a.warmup + a.jitter, " of traffic (%d clients)" % a.concurrency if specs else " of work",
            a.grace))
        if specs:
            print("  trial  in flight  dropped  new requests after SIGTERM   exit")
        else:
            print("  trial  exit")
        results = []
        for t in range(1, a.trials + 1):
            res = one_trial(a, specs, t, rnd)
            results.append(res)
            how = ("KILLED at %.1f s" % res["exit_after"]) if res["killed"] else \
                "exit %s after %.2f s" % (res["code"] if res["code"] >= 0 else "signal %d" % -res["code"],
                                          res["exit_after"])
            if specs:
                if res["after_hung"]:
                    after = "%d hung until killed" % res["after_hung"]
                elif res["after_ok"] and not res["after_refused"]:
                    after = "served (%d)" % res["after_ok"]
                else:
                    after = "refused at once"
                line = "  %5d  %9d  %7d  %-26s  %s" % (t, res["in_flight"], res["dropped"], after, how)
            else:
                line = "  %5d  %s" % (t, how)
            print(line + ("" if res["bad"] else "   OK"))
            if res["rule"]:
                print("         rule: " + res["rule"])
        bad = [r for r in results if r["bad"]]
        print()
        ex = [e for r in results for e in r["examples"]][:3]
        for e in ex:
            print("  " + e)
        if any(r["code"] == -signal.SIGTERM for r in results):
            print("  The process died of SIGTERM itself: nothing handles the signal, so it stops mid-%s."
                  % ("request" if specs else "job"))
        if any(r["killed"] for r in results):
            print("  Still running %g s after SIGTERM, so it was SIGKILLed: every deploy waits the full grace "
                  "period, then cuts off whatever was running." % a.grace)
        if any(r["after_hung"] for r in results):
            print("  Requests that arrived after SIGTERM were accepted but never answered until the kill.")
        if bad:
            print("\nBROKEN in %d of %d trials: a deploy loses requests or work." % (len(bad), a.trials))
        else:
            print("OK: every trial finished what it had accepted, exited on its own and kept the rule.")
        return 1 if bad else 0
    except SystemExit as e:
        if isinstance(e.code, str):
            print(e.code)
            return 2
        raise


if __name__ == "__main__":
    sys.exit(main())
