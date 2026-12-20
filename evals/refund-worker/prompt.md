---
tags: [skill-creator]
max_turns: 40
timeout_seconds: 1800
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

after most deploys a handful of customers get their refund twice. worker.py is our refund worker, kubernetes restarts it on every deploy (30s grace period). the ledger table is what we actually paid out. figure out what's going on and fix it

Input files: worker.py
