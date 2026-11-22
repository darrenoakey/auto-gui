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
    config_path = project_root / "local" / "config.toml"
    if not config_path.is_file():
        raise RuntimeError(
            f"Missing {config_path}; configure remote_test.host and remote_test.python"
        )
    with config_path.open("rb") as config_file:
        config = tomllib.load(config_file)
    remote = config.get("remote_test", {})
    host = remote.get("host")
    python = remote.get("python")
    browsers = remote.get("playwright_browsers_path")
    if not all(isinstance(value, str) and value for value in (host, python, browsers)):
        raise RuntimeError(
            f"{config_path} must define remote_test.host, python, and playwright_browsers_path"
        )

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
    destination = f"/tmp/auto-gui-check-{commit}"
    ssh = [
        "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host,
    ]
    subprocess.run(
        ssh + [f"mkdir -p {shlex.quote(destination)} && tar -x -C {shlex.quote(destination)}"],
        input=archive, check=True,
    )
    print(f"Checking {commit} on {host}; no tests run on this Mac", flush=True)
    command = (
        f"cd {shlex.quote(destination)} && "
        f"PLAYWRIGHT_BROWSERS_PATH={shlex.quote(browsers)} "
        f"{shlex.quote(python)} ./run check > remote-check.log 2>&1; "
        "rc=$?; /usr/bin/tail -60 remote-check.log; exit $rc"
    )
    result = subprocess.run(ssh + [command])
    sys.exit(result.returncode)
