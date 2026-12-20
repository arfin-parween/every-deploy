# Graceful shutdown patterns

## What happens on a deploy (Kubernetes)

1. The pod is marked Terminating. In parallel: the kubelet runs `preStop` and then sends **SIGTERM** to PID 1 of each container, and the endpoints controller removes the pod from Services and load balancers. The removal takes a moment to propagate (often 1-5 s).
2. During that moment, new requests can still arrive. If you close the listener on SIGTERM immediately, they get "connection refused", and the load balancer may return 502.
3. After `terminationGracePeriodSeconds` (default 30), the remaining processes get **SIGKILL**.

So: keep serving for a few seconds after SIGTERM (or `preStop: exec: sleep 5`), then stop accepting, drain, and exit well before the grace period. ECS (`stopTimeout`, default 30 s), Cloud Run (10 s), Heroku (30 s), Fly, `docker stop` (10 s) and systemd (`TimeoutStopSec`, 90 s) all do SIGTERM-then-SIGKILL.

## PID 1 and signals

- Exec form: `CMD ["python", "app.py"]`. Shell form `CMD python app.py` runs `/bin/sh -c`, which may not forward SIGTERM, so your app only gets SIGKILL.
- Entrypoint scripts must `exec` the final command: `exec python app.py`.
- PID 1 has no default signal handlers in Linux: an app that doesn't install a SIGTERM handler ignores it as PID 1 and gets killed at the grace limit. Use `tini` / `--init` or handle the signal.
- `npm start` as PID 1 historically didn't forward signals. Run `node server.js` directly.

## Python

**http.server / socketserver**: see `examples/shop/after/app.py`.

```python
server.daemon_threads = False
server.block_on_close = True
def on_term(signum, frame):
    threading.Thread(target=server.shutdown, daemon=True).start()   # NOT server.shutdown() here
    threading.Timer(DRAIN_SECONDS, lambda: os._exit(1)).start()
signal.signal(signal.SIGTERM, on_term)
server.serve_forever()
server.server_close()   # joins request threads
```

**gunicorn**: handles SIGTERM as graceful: workers finish their requests within `--graceful-timeout` (default 30 s, set it below the platform grace, e.g. 25). Your code still needs atomic work. With `--preload` and threads, make sure background threads are told to stop (`worker_exit` hook).

**uvicorn / FastAPI / Starlette**: handles SIGTERM, stops accepting and waits for requests, bounded by `--timeout-graceful-shutdown`. Put cleanup in the `lifespan` shutdown part, not in `atexit`. Long `StreamingResponse`/websockets need their own stop signal.

**Django dev server / Flask `app.run`**: not for production; no drain.

**asyncio services**: `loop.add_signal_handler(signal.SIGTERM, stop_event.set)`, then cancel or await tasks with `asyncio.wait_for(..., timeout)`.

**Celery**: SIGTERM = warm shutdown (finish current tasks). Use `acks_late=True` + idempotent tasks, so a killed task is redelivered and redoing it is harmless. Set `visibility_timeout` (Redis/SQS) above your longest task.

**RQ / custom loops**: check a `stopping` flag between jobs; never between "do the side effect" and "record that it's done".

## Node

```js
const server = app.listen(port);
process.on('SIGTERM', () => {
  server.close(() => process.exit(0));          // stops accepting, waits for open requests
  setTimeout(() => process.exit(1), 20000).unref();
});
```

`server.close()` waits for keep-alive connections too. Use `server.closeIdleConnections()` (Node 18.2+), or send `Connection: close` while shutting down. Close DB pools after the server closes. Libraries: `http-terminator`, `@godaddy/terminus` (also handles readiness).

## Go

```go
srv := &http.Server{Addr: ":8080", Handler: mux}
go srv.ListenAndServe()
ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, os.Interrupt)
<-ctx.Done(); stop()
shutdownCtx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
defer cancel()
srv.Shutdown(shutdownCtx)   // stops listeners, waits for active requests
```

Background goroutines need their own context cancellation and a `WaitGroup`.

## Java / Spring Boot

`server.shutdown=graceful` and `spring.lifecycle.timeout-per-shutdown-phase=20s`. Executors: `shutdown()` then `awaitTermination`.

## Ruby

Puma: SIGTERM is graceful; set `worker_shutdown_timeout`. Sidekiq: SIGTERM stops fetching and waits up to `-t` (default 25 s), then pushes unfinished jobs back. Make jobs idempotent.

## Workers and queues

- A job's side effect and "job done" commit together, or the effect is idempotent (UNIQUE per job, idempotency key downstream).
- Claim with a lease (`UPDATE jobs SET status='running', lease_until=now()+5m WHERE id=? AND status='queued'`). A new worker picks up expired leases.
- On SIGTERM: stop claiming, finish the current job, exit. Don't claim a batch of 100 if you can't finish 100 inside the grace period: claim fewer, or release the unstarted ones on shutdown.
- Consumers (Kafka, SQS, RabbitMQ): commit/ack after processing, process idempotently, stop polling on SIGTERM, then commit offsets and close.

## Buffers

An in-memory buffer answered with `202 Accepted` is a promise you can't keep across SIGKILL. Flush on SIGTERM (layer 2), keep the interval short, and if losing events matters, write to a durable queue or table before answering.

## Health checks

- Readiness: fail it as soon as SIGTERM arrives (if your platform uses it to stop routing), keep serving existing traffic.
- Liveness: keep it passing while draining, or the platform kills you early.
