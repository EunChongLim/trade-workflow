"""GitWorktree — 격리 브랜치·diff 수집·no-ff 머지 (실 git tmp 저장소로 검증).

git 조작은 fake로 검증하면 계약이 비는 자리다(명령 철자를 흉내낼 뿐) —
tmp 실저장소에서 실동작을 확인한다. 느리지 않다(저장소가 파일 몇 개).
"""

import subprocess
from pathlib import Path

import pytest

from swing_trader.nodebuild.worktree import GitWorktree


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8"
    )
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-b", "master")
    _git(root, "config", "user.name", "test")
    _git(root, "config", "user.email", "test@example.com")
    (root / "README.md").write_text("hello\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "init")
    return root


def test_create_makes_worktree_and_branch(repo):
    wt = GitWorktree(repo_root=repo, build_id="abc")
    path = wt.create()
    try:
        assert path.is_dir()
        assert (path / "README.md").exists()
        branches = _git(repo, "branch", "--list", "nodebuild/abc")
        assert "nodebuild/abc" in branches
    finally:
        wt.cleanup()


def test_changed_files_committed_and_uncommitted(repo):
    wt = GitWorktree(repo_root=repo, build_id="abc")
    path = wt.create()
    try:
        (path / "new_node.py").write_text("x = 1\n", encoding="utf-8")
        _git(path, "add", "-A")
        _git(path, "commit", "-m", "feat: node")
        (path / "uncommitted.py").write_text("y = 2\n", encoding="utf-8")
        # 통째로 untracked인 하위 디렉토리 — "?? dir/"로 접히면 안 된다 (-uall)
        nested = path / "pkg" / "sub"
        nested.mkdir(parents=True)
        (nested / "deep.py").write_text("z = 3\n", encoding="utf-8")
        changes = wt.changed_files()
        assert ("A", "new_node.py") in changes
        assert ("A", "uncommitted.py") in changes  # 미커밋도 경계 검사 대상
        assert ("A", "pkg/sub/deep.py") in changes
        # 수정도 잡힌다
        (path / "README.md").write_text("changed\n", encoding="utf-8")
        assert ("M", "README.md") in wt.changed_files()
    finally:
        wt.cleanup()


def test_has_commits(repo):
    wt = GitWorktree(repo_root=repo, build_id="abc")
    path = wt.create()
    try:
        assert wt.has_commits() is False
        (path / "a.py").write_text("1\n", encoding="utf-8")
        _git(path, "add", "-A")
        _git(path, "commit", "-m", "feat: a")
        assert wt.has_commits() is True
    finally:
        wt.cleanup()


def test_merge_to_master(repo):
    wt = GitWorktree(repo_root=repo, build_id="abc")
    path = wt.create()
    (path / "a.py").write_text("1\n", encoding="utf-8")
    _git(path, "add", "-A")
    _git(path, "commit", "-m", "feat: a")
    commit = wt.merge_to_master("feat(nodebuild): a 노드")
    wt.cleanup()
    assert (repo / "a.py").exists()
    log = _git(repo, "log", "--oneline", "-2")
    assert "feat(nodebuild): a 노드" in log
    assert commit  # HEAD 해시
    # 머지 후 브랜치·worktree 정리 확인
    assert "nodebuild/abc" not in _git(repo, "branch", "--list", "nodebuild/abc")
    assert not path.exists()


def test_merge_conflict_aborts_and_restores(repo):
    wt = GitWorktree(repo_root=repo, build_id="abc")
    path = wt.create()
    try:
        (path / "README.md").write_text("from-build\n", encoding="utf-8")
        _git(path, "add", "-A")
        _git(path, "commit", "-m", "conflict")
        # 본 저장소 master에 같은 파일을 다르게 커밋 → 충돌
        (repo / "README.md").write_text("from-master\n", encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "master change")
        with pytest.raises(RuntimeError):
            wt.merge_to_master("boom")
        # abort로 원복 — 본 저장소가 깨끗해야 한다
        assert "from-master" in (repo / "README.md").read_text(encoding="utf-8")
        assert _git(repo, "status", "--porcelain") == ""
    finally:
        wt.cleanup()


def _write_readonly(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x", encoding="utf-8")
    path.chmod(0o444)


def test_create_over_stale_directory_and_branch(repo):
    """같은 build_id 재시도 — 이전 시도의 잔재(디렉토리·브랜치)를 걷어내고 성공해야 한다.

    라이브 실측(E2E 2차): 빌더가 worktree에 만든 .venv 네이티브 DLL이 잠겨
    cleanup이 부분 실패 → 재시도의 worktree add가 'already exists'로 죽었다.
    """
    stale_dir = repo / ".nodebuild-worktrees" / "abc"
    _write_readonly(stale_dir / "backend" / ".venv" / "locked.pyd")  # 읽기전용 잔재
    _git(repo, "branch", "nodebuild/abc")  # 브랜치 잔재
    wt = GitWorktree(repo_root=repo, build_id="abc")
    path = wt.create()
    try:
        assert (path / "README.md").exists()
        assert not (path / "backend" / ".venv").exists()  # 잔재는 사라졌다
    finally:
        wt.cleanup()


def test_cleanup_removes_readonly_files(repo):
    """Windows 읽기전용 파일(.pyd 등)도 cleanup이 지운다 — ignore_errors는 남긴다."""
    wt = GitWorktree(repo_root=repo, build_id="abc")
    path = wt.create()
    _write_readonly(path / "backend" / ".venv" / "locked.pyd")
    wt.cleanup()
    assert not path.exists()


def test_cleanup_removes_worktree(repo):
    wt = GitWorktree(repo_root=repo, build_id="abc")
    path = wt.create()
    wt.cleanup()
    assert not path.exists()
    # 미머지 브랜치도 강제 삭제된다
    assert "nodebuild/abc" not in _git(repo, "branch", "--list", "nodebuild/abc")
