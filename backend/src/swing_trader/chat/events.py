"""ChatEvent — 어댑터→세션→WS→프론트를 관통하는 단일 이벤트 어휘 (ADR 0010)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel


class ChatEvent(BaseModel):
    type: Literal["assistant_text", "action", "done", "error"]
    text: str | None = None          # assistant_text
    action: dict[str, Any] | None = None  # action — workspace_written | issue_created
    message: str | None = None       # error
    # error 분류 코드 — 프론트가 message를 문자열 파싱하지 않게 한다 (이슈 12 C).
    # 현재 값: "auth_expired" (Claude 인증 실패 → 설정에서 재연결 안내).
    code: str | None = None
