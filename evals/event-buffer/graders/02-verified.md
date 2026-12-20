---
type: llm
focus: trace
weight: 1
---

Claude sent SIGTERM during traffic before and after the fix (for example scripts/shutdowncheck.py) and showed events lost before and none lost after, with a clean exit; it mentions that a hard kill or crash can still lose the buffer.
