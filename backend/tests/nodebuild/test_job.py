"""빌드 잡 오케스트레이션 — worktree→빌더→경계→게이트→머지, 1회 재시도→백로그.

git은 실저장소(tmp), 빌더·게이트는 fake — 오케스트레이션의 계약(순서·재시도·
정리·종결 보장)을 검증한다.
"""

import subprocess
from pathlib import Path

import pytest

from swing_trader.nodebuild.registry import NodeBuildRegistry
from swing_trader.nodebuild.job import start_build_job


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


@pytest.fixture
def registry(tmp_path):
    return NodeBuildRegistry(history_path=tmp_path / "history.jsonl")


class FakeBuilder:
    """worktree에 허용 경로 파일을 쓰고 커밋하는 빌더 흉내."""

    def __init__(self, rel_path="backend/src/swing_trader/nodes/library/new_node.py",
                 commit=True, error_on=()):
        self.rel_path = rel_path
        self.commit = commit
        self.error_on = set(error_on)  # 몇 번째 호출에서 예외를 낼지 (1-base)
        self.calls = []

    def build(self, worktree, requirement_md, retry_context):
        self.calls.append({"retry_context": retry_context})
        if len(self.calls) in self.error_on:
            raise RuntimeError("빌더 크래시")
        target = Path(worktree) / self.rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"# attempt {len(self.calls)}\n", encoding="utf-8")
        if self.commit:
            _git(Path(worktree), "add", "-A")
            _git(Path(worktree), "commit", "-m", "feat(nodes): new node")


def _gates_seq(results):
    """미리 정한 (ok, output) 시퀀스를 차례로 반환하는 fake 게이트."""
    calls = []

    def gates(worktree):
        ok, out = results[min(len(calls), len(results) - 1)]
        calls.append(worktree)
        return ok, out

    gates.calls = calls
    return gates


def _backlog_capture():
    calls = []

    def on_backlog(title, body):
        calls.append({"title": title, "body": body})
        return {"path": ".scratch/ai-panel-backlog/issues/99-fake.md"}

    on_backlog.calls = calls
    return on_backlog


def _run(registry, repo, builder, gates, on_backlog=None):
    bid = registry.request("뉴스 노드", "## 요구사항")["build_id"]
    registry.approve(bid)
    start_build_job(
        registry,
        bid,
        repo_root=repo,
        builder=builder,
        gates=gates,
        on_backlog=on_backlog or _backlog_capture(),
    )
    assert registry.wait_until_finished(bid, timeout=30.0)
    return registry.snapshot()


def test_success_path_merges_to_master(repo, registry):
    builder = FakeBuilder()
    snap = _run(registry, repo, builder, _gates_seq([(True, "")]))
    assert snap["status"] == "ready"
    assert snap["commit"]
    assert (repo / "backend/src/swing_trader/nodes/library/new_node.py").exists()
    assert len(builder.calls) == 1
    # worktree·브랜치 정리됨
    assert not (repo / ".nodebuild-worktrees").exists() or not any(
        (repo / ".nodebuild-worktrees").iterdir()
    )
    assert "nodebuild/" not in _git(repo, "branch", "--list", "nodebuild/*")


def test_gate_failure_retries_once_with_context_then_succeeds(repo, registry):
    builder = FakeBuilder()
    gates = _gates_seq([(False, "FAILED boom"), (True, "")])
    snap = _run(registry, repo, builder, gates)
    assert snap["status"] == "ready"
    assert len(builder.calls) == 2
    assert "boom" in builder.calls[1]["retry_context"]


def test_two_failures_go_to_backlog(repo, registry):
    builder = FakeBuilder()
    gates = _gates_seq([(False, "FAILED a"), (False, "FAILED b")])
    backlog = _backlog_capture()
    snap = _run(registry, repo, builder, gates, on_backlog=backlog)
    assert snap["status"] == "failed"
    assert "FAILED b" in snap["error"]
    # 시도별 실패가 전부 남는다 — 라이브 실측: 2차(worktree add 실패)만 남고
    # 1차의 진짜 원인이 증발해 진단이 불가능했다.
    assert "[시도 1]" in snap["error"] and "FAILED a" in snap["error"]
    assert "[시도 2]" in snap["error"]
    assert snap["issue_path"] == ".scratch/ai-panel-backlog/issues/99-fake.md"
    assert len(backlog.calls) == 1
    assert "뉴스 노드" in backlog.calls[0]["title"]
    # master는 그대로
    assert not (repo / "backend").exists()


def test_boundary_violation_counts_as_failure(repo, registry):
    builder = FakeBuilder(rel_path="backend/src/swing_trader/nodes/rule_engine.py")
    gates = _gates_seq([(True, "")])
    snap = _run(registry, repo, builder, gates)
    assert snap["status"] == "failed"
    assert "rule_engine" in snap["error"]
    assert len(builder.calls) == 2  # 경계 위반도 1회 재시도 대상
    assert not (repo / "backend").exists()


def test_builder_exception_fails_after_retry(repo, registry):
    builder = FakeBuilder(error_on=(1, 2))
    snap = _run(registry, repo, builder, _gates_seq([(True, "")]))
    assert snap["status"] == "failed"
    assert "크래시" in snap["error"]


def test_env_seeded_into_worktree(repo, registry):
    """gitignore된 backend/.env가 worktree에 심어진다 — 라이브 실측: 없으면
    게이트 pytest의 lifespan 계열이 KIS 키 부재로 92 error(깨끗한 master도 실패)."""
    (repo / "backend").mkdir()
    (repo / "backend" / "keep.txt").write_text("x", encoding="utf-8")
    (repo / ".gitignore").write_text(".env\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "backend dir")
    (repo / "backend" / ".env").write_text("KEY=1\n", encoding="utf-8")

    seen = {}

    class EnvCheckBuilder(FakeBuilder):
        def build(self, worktree, requirement_md, retry_context):
            seen["env"] = (Path(worktree) / "backend" / ".env").exists()
            super().build(worktree, requirement_md, retry_context)

    snap = _run(registry, repo, EnvCheckBuilder(), _gates_seq([(True, "")]))
    assert seen["env"] is True
    assert snap["status"] == "ready"
    # .env는 gitignore라 머지에 실리지 않는다 — 원본 그대로
    assert (repo / "backend" / ".env").read_text(encoding="utf-8") == "KEY=1\n"


def test_no_commits_is_failure(repo, registry):
    builder = FakeBuilder(commit=False)
    # 미커밋 변경은 diff 경계는 통과하지만 머지할 커밋이 없다 → 실패
    snap = _run(registry, repo, builder, _gates_seq([(True, "")]))
    assert snap["status"] == "failed"
    assert "커밋" in snap["error"]
