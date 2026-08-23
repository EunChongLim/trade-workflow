"""ChatEvent — 어댑터→세션→WS→프론트를 관통하는 단일 이벤트 어휘 (ADR 0010)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel


class ChatEvent(BaseModel):
    type: Literal["assistant_text", "action", "tool_progress", "done", "error"]
    text: str | None = None          # assistant_text
    action: dict[str, Any] | None = None  # action — workspace_written | issue_created
    # tool_progress — 블로킹 중인 도구 호출(현재는 run_backtest)의 진행 보이스.
    # action과 달리 SDK 메시지 루프가 아니라 어댑터의 emit에 직결되어, 도구가
    # 블로킹 중이라 SDK가 메시지를 내보내지 않는 동안에도 배달된다(agent.py
    # _run_turn 참조 — 이게 없으면 4년 백테스트 중 UI는 "생각중"만 10분 보게 된다).
    # 셰이프: {tool, workspace, node_id, phase(짧은 한글 라벨),
    #          phase_code(started|finished|error|node_progress — 프론트 분기용
    #          안정 키, 한글 문자열 비교를 피하려고 phase와 나란히 싣는다),
    #          done, total(있으면 진행 카운트, 없으면 None), elapsed_sec}
    progress: dict[str, Any] | None = None
    message: str | None = None       # error
    # error 분류 코드 — 프론트가 message를 문자열 파싱하지 않게 한다 (이슈 12 C).
    # 현재 값: "auth_expired" (Claude 인증 실패 → 설정에서 재연결 안내).
    code: str | None = None
