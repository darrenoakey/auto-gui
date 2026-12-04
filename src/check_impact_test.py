"""Prove impact selection against the shipped sources and real Git history."""

import subprocess
from pathlib import Path

import pytest

from check_impact import select_for_commit, select_tests

ROOT = Path(__file__).resolve().parents[1]
SOURCES = {p.relative_to(ROOT).as_posix() for p in (ROOT / 'src').glob('*.py')}


def test_state_fans_out_through_local_imports_and_the_dashboard():
    assert select_tests(ROOT, {'src/state_manager.py'}, SOURCES) == [
        'src/access_test.py', 'src/icon_generator_test.py', 'src/iframe_url_sync_test.py',
        'src/proxy_test.py', 'src/server_test.py', 'src/state_manager_test.py',
    ]


def test_assets_include_the_indirect_browser_consumer():
    assert select_tests(ROOT, {'static/js/main.js', 'templates/index.html'}, SOURCES) == [
        'src/access_test.py', 'src/iframe_url_sync_test.py', 'src/server_test.py',
    ]


def test_narrow_test_changes_are_unioned_without_unrelated_integration():
    assert select_tests(ROOT, {'src/changes_test.py', 'src/health_test.py'}, SOURCES) == [
        'src/changes_test.py', 'src/health_test.py',
    ]


@pytest.mark.parametrize('path', [
    'src/remote_check.py', 'src/check_impact.py', 'src/conftest.py', 'run',
    'pytest.ini', 'requirements.txt', 'greenline.toml', 'src/removed.py',
])
def test_unknown_or_shared_changes_force_full_suite_even_with_known_changes(path):
    assert select_tests(ROOT, {path, 'src/health_test.py'}, SOURCES) is None


def test_baseline_must_be_an_ancestor(tmp_path):
    def git(*args):
        return subprocess.run(
            ['git', '-c', 'commit.gpgsign=false', '-c', 'user.name=Auto-GUI Tests',
             '-c', 'user.email=test@example.invalid', *args],
            cwd=tmp_path, capture_output=True, check=True, text=True,
        ).stdout.strip()

    git('init', '-q')
    src = tmp_path / 'src'
    src.mkdir()
    test = src / 'health_test.py'
    test.write_text('def test_healthy():\n    assert True\n')
    git('add', '.')
    git('commit', '-qm', 'base')
    base = git('rev-parse', 'HEAD')
    test.write_text('def test_healthy():\n    assert 2 + 2 == 4\n')
    git('commit', '-qam', 'candidate')
    head = git('rev-parse', 'HEAD')
    assert select_for_commit(tmp_path, head) is None
    git('update-ref', 'refs/greenline/last-green', base)
    assert select_for_commit(tmp_path, head) == ['src/health_test.py']
    assert select_for_commit(tmp_path, base) is None
    git('update-ref', 'refs/greenline/last-green', head)
    assert select_for_commit(tmp_path, base) is None
