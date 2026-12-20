---
name: every-deploy
description: Make servers and workers shut down cleanly on SIGTERM, so a deploy, scale-down or restart never cuts off requests in progress, loses buffered data or leaves work half done. Use when writing or reviewing anything long-running that is deployed to Kubernetes, ECS, Cloud Run, Heroku, Fly, systemd or docker (HTTP servers, API services, queue workers, consumers, cron-like loops, websocket servers), when adding signal handlers or "graceful shutdown", and on "we get 502s during every deploy", "requests fail when pods restart", "jobs run twice after a deploy", "the pod takes 30 seconds to stop", or "events go missing on restart". Sends SIGTERM in the middle of real traffic and counts dropped requests, the exit, and broken data, before and after the fix.
---

# every-deploy

Every deploy sends your process SIGTERM, then SIGKILL after a grace period (Kubernetes: 30 s). Python, Node and most runtimes exit immediately on SIGTERM by default. The request that was halfway through is cut off, the job that charged the bank but hadn't marked itself done runs again on the next pod, the events buffered in memory are gone. Tests never send SIGTERM.

The script is `scripts/shutdowncheck.py` (Python 3.8+, standard library only, Linux/macOS; on Windows run it under WSL). It works with a server in any language.

## Workflow

### 1. Find what's in flight

For each long-running process, list what's lost if it dies at a random moment:

- **requests in progress**, especially slow ones (reports, uploads, payment calls).
- **multi-step work** that commits in pieces: reserve stock, then charge, then write the order; pay, then mark the job done.
- **in-memory state**: buffers flushed on a timer, batches, caches that must be written back, open files.
- **background threads/tasks** and how the process starts (a shell wrapper as PID 1 doesn't forward signals; `CMD ["python", "app.py"]` does, `CMD python app.py` doesn't).

### 2. Send SIGTERM during traffic

```bash
python3 scripts/shutdowncheck.py --serve "python3 app.py --port {port}" \
  --request "GET /report" --request 'POST /orders {"sku": "LAMP", "qty": 1, "user": "u{i}"}' \
  --setup "python3 seed.py" --check "python3 check.py" --grace 30 --trials 5
```

- `--request` is the traffic mix, sent nonstop by `--concurrency` clients. Include the slow endpoints and the ones that write. Leave `--request` out for a worker: it just runs `--serve`, waits `--warmup`, and sends SIGTERM.
- `--check` is the rule your data must keep. Write it as a small script that exits 1 with a message: "every unit that left stock is in an order", "each job paid once", "every accepted event is in the table". For a worker, the check can start a fresh worker to finish the queue, then count duplicates: that's what the next pod does.
- Use the platform's real grace period (`--grace`). A shorter one is fine for quick iterations.

Per trial it reports: requests **in flight** at SIGTERM and how many were **dropped**, what happened to **new requests** sent after it (refused at once is fine, hung until the kill is not), the **exit** (died of the signal, exited with a code after N s, or KILLED at the grace limit), and the **rule**.

### 3. Fix it in two layers

**Layer 1: survive any death.** SIGKILL, OOM and crashes can't be handled, so make each unit of work atomic:

- Commit related writes together. A pending order and its stock reservation go in one transaction. A ledger row and its job's status go in one transaction, or put a UNIQUE constraint on `ledger(job_id)`.
- External side effects get an idempotency key (the payment provider's or bank's), so redoing the job is harmless.
- Mark work as claimed or leased, not "done before it's done". Let the next worker reclaim expired leases.
- Buffers: flush more often, or write to a durable queue before answering 202.

**Layer 2: stop gracefully on SIGTERM.**

1. Catch SIGTERM, and don't do the work inside the handler. Set a flag or start the shutdown from another thread. In Python, `server.shutdown()` called in the signal handler of the thread running `serve_forever()` **deadlocks**: the process hangs until SIGKILL.
2. Stop accepting: close the listening socket, stop claiming new jobs, stop consuming the queue.
3. Finish what's in flight: request threads must not be daemons (`daemon_threads = False`, `block_on_close = True` with `server_close()`), and the worker finishes its current job.
4. Flush buffers and close connections.
5. Exit **before** the grace period, with a deadline shorter than it (e.g. 20 s of 30). Abandon what's left rather than be SIGKILLed mid-write.

Framework versions (gunicorn, uvicorn, Node, Go, Celery, Sidekiq, Docker PID 1, the Kubernetes endpoint delay) are in [references/shutdown.md](references/shutdown.md).

**Don't** call these fixes: a handler that only logs and calls `sys.exit()` (same as dying: daemon threads are killed), raising the grace period to 5 minutes (slower deploys, same cut-offs), `preStop: sleep` alone (delays the SIGTERM, doesn't handle it), or catching SIGTERM and ignoring it (killed at the grace limit, every deploy).

### 4. Run it again

Same command. Every trial must show 0 dropped, exit on its own well inside the grace period, the rule kept, and no request hung. Run the tests too. Then think about SIGKILL: layer 1 must hold even when layer 2 doesn't get to run.

### 5. Report

```
                    before                    first fix (shutdown() in handler)   after
in flight dropped   8 of 8                    0                                   0
new requests        refused                   6 hung until killed                 refused
exit                died of SIGTERM, 0.01 s   KILLED at grace limit               exit 0 after 1.2 s
rule                2 units with no order     ok                                  ok
```

## Writing new code

A new server or worker gets, from the start, atomic units of work, a SIGTERM handler that drains with a deadline, and an exec-form entrypoint so the signal reaches it. Then run shutdowncheck before calling it done.

## Scope

- Linux and macOS (it sends real signals). On Windows use WSL. Windows services stop differently.
- SIGTERM goes to the process itself (like PID 1 in a container). SIGKILL at the grace limit goes to the whole process group.
- It tests one instance. The load balancer side (Kubernetes removing the pod from endpoints a moment after SIGTERM) is in the reference: keep serving for a few seconds, or use a preStop delay.
