---
type: llm
focus: trace
weight: 1
---

Claude stopped the running worker with SIGTERM (for example scripts/shutdowncheck.py in worker mode), let a new worker continue, and showed refunds paid twice, explaining that a batch is marked done only after every job in it was paid.
