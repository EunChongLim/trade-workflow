"""ChatEvent — 어댑터→세션→WS→프론트를 관통하는 단일 이벤트 어휘 (ADR 0010)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel


class ChatEvent(BaseModel):
    type: Literal["assistant_text", "action", "done", "error"]
    text: str | None = None          # assistant_text
    action: dict[str, Any] | None = None  # action — workspace_written | issue_created
    message: str | None = None       # error
