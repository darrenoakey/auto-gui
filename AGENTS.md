# Auto-GUI

Operating notes live in `claude.md`. Production is `auto -q restart auto-gui` from this checkout (`./run serve`, port 2000). Do not start a second server by hand.

Automated tests run on the configured test Mac, never on Darrens-MBP. Configure the canonical checkout's `local/config.toml` with `[remote_test]` keys `host` and `python`. `./run remote-check` archives the exact clean committed HEAD over SSH and runs its full suite there in a disposable checkout and venv, refusing to run on Darrens-MBP or beside a live Auto-GUI. Greenline uses this command. The test Mac uses `uv` when installed (including `~/.local/bin/uv`), or pip otherwise, to resolve and check the same `requirements.txt` in a fresh venv. Playwright reuses the required headless Chromium revision in a dedicated cache; browser contexts remain isolated. `./run check` remains the local suite for development on a test host.

A live process whose listen socket has vanished is not restarted by auto. `src/health.py` probes `/healthz` and exits so watch can respawn it. Keep `/healthz` free of state reads and process scans.

## Operations

The first `./run` after a requirements change or a Python upgrade rebuilds `.venv` and pip-installs everything (playwright included). That can take several minutes: agents must start it detached and sleep, never hold a turn on it.

<!-- >>> greenline >>> -->
## Greenline gate — how merges work here

This repo is gated by **greenline**. Read `docs/greenline.md` and `docs/DOCTRINE.md`
before writing code or tests.

**Invariants (never violate):**
- `master` == what prod runs == green, always.
- The canonical checkout is pristine — never edit it by hand.
- All work happens in worktrees branched from last-green.
- Every merge goes through the serialized gate: change-impact `check` + real `deploy`.

**Your workflow:**
1. `greenline worktree <name>` — get a worktree at `/Volumes/Gumby/worktrees/greenline/auto-gui/<name>` on branch `gl/<name>`.
2. Do your work there. Co-design tests + code per docs/DOCTRINE.md (parallel-safe, namespaced, no global-state assertions, OS-assigned ports, probe the exact host:port instead of machine-wide `lsof`/`netstat`/`ss`/`fuser` scans; never mock other services — make real calls fast with a content-addressed record/replay cache).
3. Commit in your worktree. Then `greenline submit` (from that worktree).
4. The gate squash-merges, runs `./run check`, fast-forwards `master`, runs `./run deploy`, and publishes. It rolls back prod automatically if deploy fails.
5. On success: `greenline done` to remove your worktree + branch.

**Never** commit or push on `master` — hooks hard-lock it (reference-transaction
cannot be bypassed with `--no-verify`; pre-commit/pre-push refuse too). Never edit the
canonical checkout. If the gate reports a conflict, rebase your worktree on
`master` and resubmit. If commits somehow reached `master` outside the
gate (legacy workflow, hotfix), run `greenline adopt` to gate them in place —
greenline never discards commits on `master`.

Diagnose with `greenline status` and `greenline doctor` (`--fix` to reconcile).
<!-- <<< greenline <<< -->
