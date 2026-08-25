"""게이트 러너 — worktree에서 pytest·ruff를 순서대로, 첫 실패에서 중단."""

from pathlib import Path
from types import SimpleNamespace

from swing_trader.nodebuild.gates import run_gates


def _fake_runner(results):
    """argv를 기록하고 미리 정한 (returncode, output)을 차례로 반환."""
    calls = []

    def runner(argv, *, cwd):
        rc, out = results[len(calls)]
        calls.append({"argv": argv, "cwd": Path(cwd)})
        return SimpleNamespace(returncode=rc, stdout=out, stderr="")

    runner.calls = calls
    return runner


def test_all_green(tmp_path):
    runner = _fake_runner([(0, ""), (0, "")])
    ok, output = run_gates(tmp_path, runner=runner)
    assert ok is True
    assert output == ""
    assert len(runner.calls) == 2
    # pytest → ruff 순서, cwd는 worktree/backend
    assert "pytest" in runner.calls[0]["argv"]
    assert "ruff" in runner.calls[1]["argv"]
    assert runner.calls[0]["cwd"] == tmp_path / "backend"


def test_pytest_failure_stops_before_ruff(tmp_path):
    runner = _fake_runner([(1, "FAILED test_x.py::test_y - boom")])
    ok, output = run_gates(tmp_path, runner=runner)
    assert ok is False
    assert "boom" in output
    assert len(runner.calls) == 1  # ruff 미실행


def test_output_tail_capped(tmp_path):
    runner = _fake_runner([(1, "x" * 10_000)])
    ok, output = run_gates(tmp_path, runner=runner)
    assert ok is False
    assert len(output) <= 4000
