"""Run the full Auto-GUI check for an exact commit on the configured test Mac.

The release host may be a laptop on which automated tests are forbidden. The
configured SSH host is therefore the only place this command executes tests.
"""
import shlex
import subprocess
import sys
import tomllib
from pathlib import Path


def run_remote_check(project_root: Path) -> None:
    """Archive HEAD, check it remotely, and return its test verdict."""
    common = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        cwd=project_root, capture_output=True, text=True, check=True,
    ).stdout.strip()
    config_path = Path(common).parent / "local" / "config.toml"
    if not config_path.is_file():
        raise RuntimeError(
            f"Missing {config_path}; configure remote_test.host and remote_test.python"
        )
    with config_path.open("rb") as config_file:
        config = tomllib.load(config_file)
    remote = config.get("remote_test", {})
    host = remote.get("host")
    python = remote.get("python")
    if not all(isinstance(value, str) and value for value in (host, python)):
        raise RuntimeError(f"{config_path} must define remote_test.host and python")

    dirty = subprocess.run(
        ["git", "status", "--porcelain"], cwd=project_root,
        capture_output=True, text=True, check=True,
    ).stdout
    if dirty:
        raise RuntimeError("Remote check requires a committed, clean worktree")
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=project_root,
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    archive = subprocess.run(
        ["git", "archive", commit], cwd=project_root,
        capture_output=True, check=True,
    ).stdout
    ssh = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host]
    print(f"Checking {commit} on {host}; no tests run on this Mac", flush=True)
    command = f"""
set -eu
umask 077
[ "$(hostname -s)" != "Darrens-MBP" ] || {{ echo 'Refusing to test on the laptop' >&2; exit 1; }}
listeners=$(/usr/sbin/netstat -an -p tcp) || exit 1
occupied=$(printf '%s\\n' "$listeners" | /usr/bin/awk '$NF == "LISTEN" && $4 ~ /[.]2000$/ {{ print $4 }}') || exit 1
if [ -n "$occupied" ]; then
  echo 'Refusing: a live service listens on port 2000 on the test Mac' >&2; exit 1
fi
destination=$(mktemp -d /tmp/auto-gui-check-{commit}.XXXXXXXX)
trap 'rm -rf "$destination"' EXIT
cd "$destination"
tar -x
# Only the headless shell is used by this suite. Playwright locks its shared
# cache and selects the revision required by this disposable venv.
export PLAYWRIGHT_BROWSERS_PATH="$HOME/Library/Caches/auto-gui-playwright"
setup_started=$(date +%s)
install_python() {{
  # SSH's non-interactive PATH may omit the standard uv installer location.
  uv=$(command -v uv || true)
  if [ -z "$uv" ] && [ -x "$HOME/.local/bin/uv" ]; then
    uv="$HOME/.local/bin/uv"
  fi
  if [ -n "$uv" ]; then
    {shlex.quote(python)} -m venv --without-pip .venv &&
      "$uv" pip install --python .venv/bin/python -q -r requirements.txt &&
      "$uv" pip check --python .venv/bin/python
  else
    {shlex.quote(python)} -m venv .venv &&
      .venv/bin/python -m pip install -q -r requirements.txt &&
      .venv/bin/python -m pip check
  fi
}}
install_python > remote-install.log 2>&1 \
  || {{ /usr/bin/tail -30 remote-install.log; exit 1; }}
printf 'Remote Python setup: %ss\\n' "$(( $(date +%s) - setup_started ))"
setup_started=$(date +%s)
.venv/bin/python -m playwright install --only-shell chromium > remote-browser.log 2>&1 \
  || {{ /usr/bin/tail -30 remote-browser.log; exit 1; }}
printf 'Remote browser setup: %ss\\n' "$(( $(date +%s) - setup_started ))"
rc=0
.venv/bin/python ./run check > remote-check.log 2>&1 || rc=$?
/usr/bin/tail -60 remote-check.log
exit "$rc"
"""
    result = subprocess.run(ssh + [command], input=archive)
    sys.exit(result.returncode)
