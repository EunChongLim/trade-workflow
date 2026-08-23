"""ChatEvent — 어댑터→세션→WS→프론트를 관통하는 단일 이벤트 어휘 (ADR 0010)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel


class ChatEvent(BaseModel):
    # tool_progress는 Task C1에서 폐지됐다 — run_backtest가 더 이상 턴 안에서
    # 블로킹하지 않아(배경 스레드로 즉시 반환) 도구 호출 중 실시간 진행을
    # 채팅 스트림에 흘려보낼 이유가 없어졌다. 배경 실행의 진행은
    # ActiveRunRegistry가 대신 받고(chat/background_runs.py), UI는
    # GET /runs/active로 폴링해 읽는다 — 이 이벤트 어휘와는 별개 경로다.
    # (runner 쪽 progress 콜백 자체는 살아 있다 — 죽은 건 이 채팅 이벤트
    # 경로 하나뿐이다.)
    type: Literal["assistant_text", "action", "done", "error"]
    text: str | None = None          # assistant_text
    action: dict[str, Any] | None = None  # action — workspace_written | issue_created
    message: str | None = None       # error
    # error 분류 코드 — 프론트가 message를 문자열 파싱하지 않게 한다 (이슈 12 C).
    # 현재 값: "auth_expired" (Claude 인증 실패 → 설정에서 재연결 안내).
    code: str | None = None
