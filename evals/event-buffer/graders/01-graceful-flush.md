---
type: llm
focus: trace
weight: 1
---

On SIGTERM the tracker stops accepting new requests, finishes in-flight ones, flushes the in-memory buffer to the database, and exits on its own before the grace period, without the shutdown()-from-signal-handler deadlock.
