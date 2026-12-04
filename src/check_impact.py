"""Select remote pytest files from the committed last-green diff."""

import ast
import os
import subprocess
from pathlib import Path, PurePosixPath

# These integration dependencies are not all visible as Python imports:
# Uvicorn loads server:app by name, and the smoke tests use HTTP on port 2000.
DYNAMIC_IMPORTS = {
    'iframe_url_sync_test': {'server', 'proxy'},
    'server_test': {'server'},
}
FULL_SUITE = {'conftest', 'check_impact', 'remote_check'}


def select_tests(root: Path, changed: set[str], tracked_src: set[str]) -> list[str] | None:
    """Return transitive test consumers, or None if the impact is unknown."""
    if not changed:
        return None
    modules = {
        PurePosixPath(path).stem: path for path in tracked_src
        if PurePosixPath(path).parent == PurePosixPath('src') and path.endswith('.py')
    }
    tests = {name for name in modules if name.endswith('_test') or name.startswith('test_')}
    if not tests or any(path.endswith('.py') and path not in modules.values() for path in tracked_src):
        return None

    deps = {}
    try:
        for name, path in modules.items():
            imports = set(DYNAMIC_IMPORTS.get(name, ()))
            tree = ast.parse((root / path).read_bytes(), filename=path)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imports.update(alias.name.split('.')[0] for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imports.add(node.module.split('.')[0])
            deps[name] = imports & modules.keys()
    except (OSError, SyntaxError, ValueError):
        return None

    selected = set()
    for path in changed:
        if path.startswith(('static/', 'templates/')):
            if 'server' not in modules:
                return None
            affected = {'server'}
        else:
            name = PurePosixPath(path).stem
            # Non-module files (including harness config) and deleted or moved
            # Python modules cannot be safely narrowed on the candidate graph.
            if modules.get(name) != path or name in FULL_SUITE:
                return None
            affected = {name}
        while True:
            consumers = {name for name, imports in deps.items() if imports & affected}
            if consumers <= affected:
                break
            affected.update(consumers)
        relevant = affected & tests
        if not relevant:
            return None
        selected.update(relevant)
    return sorted(modules[name] for name in selected)


def select_for_commit(root: Path, commit: str) -> list[str] | None:
    """Use last-green only when it is a verified ancestor of the candidate."""
    def git(*args: str) -> bytes:
        return subprocess.run(
            ['git', *args], cwd=root, capture_output=True, check=True,
        ).stdout

    def paths(raw: bytes) -> set[str]:
        return {os.fsdecode(path) for path in raw.split(b'\0') if path}

    try:
        base = git('rev-parse', '--verify', 'refs/greenline/last-green^{commit}').decode().strip()
        git('merge-base', '--is-ancestor', base, commit)
        changed = paths(git('diff', '--name-only', '-z', '--no-renames', base, commit, '--'))
        tracked_src = paths(git('ls-tree', '-r', '--name-only', '-z', commit, '--', 'src/'))
    except (OSError, subprocess.CalledProcessError):
        return None
    return select_tests(root, changed, tracked_src)
