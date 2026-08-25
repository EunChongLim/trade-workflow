"""NodeBuildRegistry — 노드 빌드의 승인 상태기계 + 단일 슬롯 + JSONL 이력.

ActiveRunRegistry(chat/background_runs.py)와 같은 철학이다: 진행 상태는
in-memory 단일 슬롯(1인 도구 — 동시 빌드는 이득이 없다), 프로세스 재시작은
정말로 잊는다(스레드가 죽었는데 "돈다"고 보고하면 거짓말이다). 다른 점
하나 — **종결된 빌드는 JSONL로 영속**한다(스펙 §3.6): 어떤 요구로 어떤
커밋이 생겼는지는 재시작 후에도 감사할 수 있어야 한다.

상태기계:
  pending_approval → (approve) building → testing → [retrying → building…]
                   → merging → ready | failed
  pending_approval → (reject) rejected

승인 전 실행 불가가 이 레지스트리의 핵심 가드다 — request는 슬롯만 만들고,
잡 기동은 approve를 거친 REST(owner 전용)만 할 수 있다(주인공 원칙).
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_TERMINAL = frozenset({"ready", "failed", "rejected"})
_STAGES = frozenset({"building", "testing", "retrying", "merging"})


@dataclass
class _Build:
    build_id: str
    title: str
    requirement_md: str
    requested_at: float
    status: str = "pending_approval"  # pending_approval|building|ready|failed|rejected
    stage: str | None = None  # building|testing|retrying|merging (진행 중에만)
    error: str | None = None
    commit: str | None = None
    issue_path: str | None = None
    finished_at: float | None = None
    done_event: threading.Event = field(default_factory=threading.Event, repr=False)


class NodeBuildRegistry:
    """프로세스 전역 1개(저장소가 하나라 사용자별로 쪼개지 않는다) — owner 전용
    REST만 상태를 바꾼다."""

    def __init__(self, *, history_path: Path) -> None:
        self._history_path = Path(history_path)
        self._lock = threading.Lock()
        self._build: _Build | None = None

    def request(self, title: str, requirement_md: str) -> dict[str, Any]:
        """승인 대기 슬롯을 연다 — 실행이 아니다. 슬롯 점유 중이면 거부."""
        if not title.strip():
            raise ValueError("title이 비어 있다")
        with self._lock:
            current = self._build
            if current is not None and current.status not in _TERMINAL:
                raise ValueError(
                    f"이미 빌드 {current.title!r}({current.status})가 진행 중이다 — "
                    "끝나거나 거절될 때까지 새 빌드를 요청할 수 없다"
                )
            build = _Build(
                build_id=uuid.uuid4().hex,
                title=title,
                requirement_md=requirement_md,
                requested_at=time.time(),
            )
            self._build = build
            return self._as_dict(build)

    def approve(self, build_id: str) -> dict[str, Any]:
        with self._lock:
            build = self._require(build_id)
            if build.status != "pending_approval":
                raise ValueError(
                    f"빌드 {build_id}는 {build.status} 상태다 — 승인은 pending_approval에서만"
                )
            build.status = "building"
            build.stage = "building"
            return self._as_dict(build)

    def reject(self, build_id: str) -> dict[str, Any]:
        with self._lock:
            build = self._require(build_id)
            if build.status != "pending_approval":
                raise ValueError(
                    f"빌드 {build_id}는 {build.status} 상태다 — 거절은 pending_approval에서만"
                )
            build.status = "rejected"
            build.finished_at = time.time()
            build.done_event.set()
            self._append_history(build)
            return self._as_dict(build)

    def set_stage(self, build_id: str, stage: str) -> None:
        """배경 스레드의 진행 보고 — build_id가 슬롯 주인일 때만 반영."""
        assert stage in _STAGES, stage  # 내부 호출만 — 배선 사고 방어
        with self._lock:
            if self._build is not None and self._build.build_id == build_id:
                self._build.stage = stage

    def finish(
        self,
        build_id: str,
        *,
        status: str,
        error: str | None = None,
        commit: str | None = None,
        issue_path: str | None = None,
    ) -> None:
        assert status in ("ready", "failed"), status  # 내부 호출만
        with self._lock:
            build = self._build
            if build is None or build.build_id != build_id:
                return
            if build.status == "pending_approval":
                raise ValueError("승인되지 않은 빌드는 종결할 수 없다 — 배선 사고")
            build.status = status
            build.stage = None
            build.error = error
            build.commit = commit
            build.issue_path = issue_path
            build.finished_at = time.time()
            build.done_event.set()
            self._append_history(build)

    def snapshot(self) -> dict[str, Any] | None:
        with self._lock:
            return self._as_dict(self._build) if self._build is not None else None

    def wait_until_finished(self, build_id: str, timeout: float = 5.0) -> bool:
        """테스트/동기화 전용 — sleep 없이 종결을 기다린다. 모르는 id면 즉시 True."""
        with self._lock:
            build = self._build
        if build is None or build.build_id != build_id:
            return True
        return build.done_event.wait(timeout=timeout)

    def _require(self, build_id: str) -> _Build:
        if self._build is None or self._build.build_id != build_id:
            raise ValueError(f"빌드 {build_id}를 찾을 수 없다")
        return self._build

    @staticmethod
    def _as_dict(build: _Build) -> dict[str, Any]:
        return {
            "build_id": build.build_id,
            "title": build.title,
            "requirement_md": build.requirement_md,
            "status": build.status,
            "stage": build.stage,
            "error": build.error,
            "commit": build.commit,
            "issue_path": build.issue_path,
            "requested_at": build.requested_at,
            "finished_at": build.finished_at,
        }

    def _append_history(self, build: _Build) -> None:
        # 종결 시에만 — 진행 상태는 영속하지 않는다(모듈 docstring).
        rec = self._as_dict(build)
        rec.pop("requirement_md", None)  # 이력은 감사용 요약 — 전문은 백로그/커밋에 있다
        self._history_path.parent.mkdir(parents=True, exist_ok=True)
        with self._history_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
