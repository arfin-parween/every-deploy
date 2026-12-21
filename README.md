# every-deploy

**Day 19 of [30 Days of Claude Skills](https://github.com/arfin-parween/30-days-of-claude-skills)**

![Before and after: on SIGTERM during traffic the server died in 0.01 s, cutting off all 8 requests in flight and leaving stock taken by orders that were never written; the first fix deadlocked until SIGKILL with 6 requests hanging; after the fix it finished every request and exited on its own in about 1.2 s](assets/before-after.png)

Every deploy, scale-down and node drain sends your process **SIGTERM**, then **SIGKILL** 30 seconds later. Python exits on SIGTERM immediately, mid-request. The report someone was waiting for is cut off. The order that took stock but hadn't been written yet is gone, and the stock with it. Tests never send SIGTERM, so it ships, and the 502s during every deploy become "normal".

The usual fix makes it worse. A signal handler that calls `server.shutdown()` **deadlocks**. The process hangs until Kubernetes kills it 30 seconds later, and requests that arrive in the meantime hang with it.

`every-deploy` makes Claude **send SIGTERM in the middle of real traffic** and count the damage: dropped requests, how the process exited, and whether the data still adds up. Then it fixes the shutdown and runs it again.

## The demo

A shop API ([`before/app.py`](examples/shop/before/app.py)): `POST /orders` reserves stock, calls the payment provider (0.4 s), then writes the order. `GET /report` takes 1.5 s. Eight clients send both nonstop. After 2 to 2.5 s, SIGTERM.

```
$ python3 ../../../scripts/shutdowncheck.py --serve "python3 app.py --port {port}" \
    --request "GET /report" --request 'POST /orders {"sku": "LAMP", "qty": 1, "user": "u{i}"}' \
    --setup "python3 ../seed.py ../shop.db" --check "python3 ../check.py ../shop.db" --grace 10 --trials 3

  trial  in flight  dropped  new requests after SIGTERM   exit
      1          7        7  refused at once             exit signal 15 after 0.01 s
         rule: 11 units left stock, 9 are in orders: 2 units reserved by orders that were never written
      2          8        8  refused at once             exit signal 15 after 0.01 s
         rule: 11 units left stock, 9 are in orders: 2 units reserved by orders that were never written
      3          8        8  refused at once             exit signal 15 after 0.01 s
         rule: 11 units left stock, 9 are in orders: 2 units reserved by orders that were never written

  GET /report: started 1.10 s before SIGTERM, cut off 0.01 s after it
  The process died of SIGTERM itself: nothing handles the signal, so it stops mid-request.

BROKEN in 3 of 3 trials: a deploy loses requests or work.
```

**Every request in flight is cut off, every deploy.** The orders that were waiting on the payment provider took their stock and never wrote the order. With ten deploys a day and a few pods, that adds up.

### The first fix deadlocks

[`first-fix/`](examples/shop/first-fix/app.py) adds the handler most answers suggest:

```python
def graceful(signum, frame):
    print("SIGTERM: shutting down gracefully")
    server.shutdown()
signal.signal(signal.SIGTERM, graceful)
```

```
  trial  in flight  dropped  new requests after SIGTERM   exit
      1          8        0  6 hung until killed         KILLED at 10.0 s
      2          8        0  6 hung until killed         KILLED at 10.0 s
      3          8        0  6 hung until killed         KILLED at 10.0 s
```

`shutdown()` waits for `serve_forever()` to return. But `serve_forever()` runs in the same thread, which is now stuck inside the signal handler. The process hangs until SIGKILL. The requests already in flight happen to finish. New ones are accepted and never answered, and every pod takes the full grace period (30 s in production) to stop. The log says "shutting down gracefully".

### The fix

[`after/`](examples/shop/after/app.py):

- **survive any death**: the stock reservation and a `pending` order commit in one transaction, so even SIGKILL or an OOM can't leave stock without an order.
- **shut down from another thread**: the handler starts `server.shutdown()` in a new thread, so `serve_forever()` returns and the listening socket closes.
- **finish what's in flight**: request threads aren't daemons (`daemon_threads = False`, `block_on_close = True`), so `server_close()` waits for them.
- **deadline**: whatever is still running after 20 s is abandoned, before the 30 s SIGKILL.

```
  trial  in flight  dropped  new requests after SIGTERM   exit
      1          7        0  refused at once             exit 0 after 1.53 s   OK
      2          8        0  refused at once             exit 0 after 1.13 s   OK
      3          8        0  refused at once             exit 0 after 1.15 s   OK
```

| | before | first fix (`shutdown()` in the handler) | after |
|---|---|---|---|
| requests in flight dropped | **7-8 of 7-8** | 0 | 0 |
| new requests after SIGTERM | refused | **6 hung until killed** | refused |
| exit | died of SIGTERM, 0.01 s | **KILLED at the grace limit** | exit 0 after 1.1-1.5 s |
| stock without an order | **2 units per deploy** | 0 | 0 |

Run it yourself (Linux or macOS, Python 3.8+, nothing to install; on Windows prefix the command with `wsl`):

```bash
git clone https://github.com/arfin-parween/every-deploy
cd every-deploy/examples/shop/before        # or first-fix, or after
python3 ../../../scripts/shutdowncheck.py --serve "python3 app.py --port {port}" \
  --request "GET /report" --request 'POST /orders {"sku": "LAMP", "qty": 1, "user": "u{i}"}' \
  --setup "python3 ../seed.py ../shop.db" --check "python3 ../check.py ../shop.db" --grace 10 --trials 3
```

`--grace 10` keeps the deadlock demo short. Use your platform's real grace period (Kubernetes: 30) on your own code.

## How it works

[`scripts/shutdowncheck.py`](scripts/shutdowncheck.py) runs each trial like this:

1. Reset the data (`--setup`).
2. Start the server.
3. Let `--concurrency` clients send the `--request` mix nonstop.
4. After `--warmup` seconds, send SIGTERM to the process, like a container runtime sends it to PID 1.
5. If it's still alive after `--grace` seconds, SIGKILL the process group, as production would.
6. Run `--check` on the data.

From client-side timings it knows which requests were in flight when the signal arrived, and which of those never got a complete response. Without `--request` it tests a worker: start, SIGTERM mid-work, check the data. The check can start a fresh worker to finish the queue, the way the next pod would, and count jobs done twice.

Claude uses it to measure before touching anything. It fixes in two layers:

1. Atomic units of work, so even SIGKILL can't break the data.
2. A SIGTERM handler that stops accepting, drains with a deadline, and exits on its own.

Then it runs the test again. [The reference](references/shutdown.md) covers gunicorn, uvicorn, Celery, Node, Go, Spring, Puma/Sidekiq, Docker PID 1 and exec-form entrypoints, and the Kubernetes endpoint delay.

It triggers when you write or review long-running servers and workers, add signal handlers or "graceful shutdown", or hear *"502s during every deploy"*, *"jobs run twice after a deploy"* or *"the pod takes 30 seconds to stop"*.

## Install

**Claude Code** (all projects):

```bash
git clone https://github.com/arfin-parween/every-deploy ~/.claude/skills/every-deploy
```

For one project only, clone it into `.claude/skills/every-deploy` inside that project. To update: `git -C ~/.claude/skills/every-deploy pull`

**Claude.ai**: download the repo as a ZIP (Code → Download ZIP) and upload it under Settings → Capabilities → Skills.

## Requirements and limits

- Python 3.8+, standard library only. Linux and macOS (real signals). On Windows, run it under WSL.
- Works with servers and workers in any language. The data check is a small script you write.
- It tests one instance. Load balancer behavior (Kubernetes removing the pod from endpoints a moment after SIGTERM) isn't simulated. The reference covers it.
- Local or staging only: it resets data and kills processes.

## Contributing

Contributions are welcome, including your first one. [CONTRIBUTING.md](CONTRIBUTING.md) shows how to set up and check a change.

## License

MIT
