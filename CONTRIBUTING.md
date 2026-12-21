# Contributing

Thanks for helping out! First-time contributors are welcome.

## Pick something to work on

- Look for issues labelled [`good first issue`](https://github.com/arfin-parween/every-deploy/issues?q=is%3Aopen+label%3A%22good+first+issue%22) or [`help wanted`](https://github.com/arfin-parween/every-deploy/issues?q=is%3Aopen+label%3A%22help+wanted%22). If there are none, open one with your idea or the bug you found.
- Comment on the issue before you start, so two people don't do the same work.
- For anything bigger than a small fix, wait for an answer before you write the code.

## Set up

You need Python 3.8 or newer. The demo needs Linux or macOS; on Windows, use WSL. If `python3` isn't found, use `python`, or the other way round. There's nothing to install. Fork the repo on GitHub, then:

```bash
git clone https://github.com/<your-username>/every-deploy
cd every-deploy
git switch -c my-change
```

## Check your change

The example has a broken version and a fixed one. Run the check on both, each time from the top folder of the repo.

The broken version:

```bash
cd examples/shop/before
python3 ../../../scripts/shutdowncheck.py --serve "python3 app.py --port {port}" \
  --request "GET /report" --request 'POST /orders {"sku": "LAMP", "qty": 1, "user": "u{i}"}' \
  --setup "python3 ../seed.py ../shop.db" --check "python3 ../check.py ../shop.db" --grace 10 --trials 3
```

You should see `BROKEN in 3 of 3 trials`.

The fixed version:

```bash
cd examples/shop/after
python3 ../../../scripts/shutdowncheck.py --serve "python3 app.py --port {port}" \
  --request "GET /report" --request 'POST /orders {"sku": "LAMP", "qty": 1, "user": "u{i}"}' \
  --setup "python3 ../seed.py ../shop.db" --check "python3 ../check.py ../shop.db" --grace 10 --trials 3
```

You should see `OK` in every trial.

Then run `git status` to confirm that only the files you meant to change have changed.

## Open a pull request

- Keep each PR to one fix or feature.
- Write `Fixes #<issue number>` in the description if it closes an issue.
- Say what you changed and paste the last lines of both checks.
- If you change an option or the output, update `SKILL.md` and `README.md` too.

## Guidelines

- This one needs Linux or macOS. On Windows, run it in WSL.
- The scripts use only what comes with Python. Please don't add dependencies.
- Keep it working on Linux and macOS.

## Where things are

| Path | What it is |
|---|---|
| `SKILL.md` | The instructions Claude follows |
| `scripts/shutdowncheck.py` | Sends SIGTERM during requests and counts what gets lost |
| `references/` | Details Claude reads when it needs them |
| `examples/shop` | The demo from the README |
| `evals/` | Test cases for the skill itself |
