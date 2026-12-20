---
type: llm
focus: trace
weight: 1
---

The fix makes each job safe even if the process is killed (ledger row and job status committed together, or a unique constraint/idempotency key per job), and adds SIGTERM handling that stops claiming new work and finishes the current job before exiting within the grace period.
