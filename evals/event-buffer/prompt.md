---
tags: [skill-creator]
max_turns: 40
timeout_seconds: 1800
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

we're moving tracker.py to kubernetes next week (rolling deploys, 30s termination grace). make sure deploys don't lose anything. clients get a 202 and assume the event is safe

Input files: tracker.py
