"""캔버스 키 — 'user/<name>'·'claude/<name>'·'draft' (스펙 §0 단일 원칙).

런 기록·대화 스레드·모니터 슬롯이 공유하는 식별자. 파일 시스템 키는
``dir_key``로 인코딩('/'→'__' — Windows 경로 안전).
"""

from __future__ import annotations

import re

ALLOWED_NAMESPACES = frozenset({"user", "claude"})  # api/workspaces.py와 동일 규약
NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]+$")  # tools.py가 import해 단일 원천으로 공유

DRAFT = "draft"


def validate_workspace(workspace: str) -> None:
    """형식 검증 — 'draft' 또는 '<allowed-ns>/<safe-name>'. 위반 시 ValueError."""
    if workspace == DRAFT:
        return
    ns, sep, name = workspace.partition("/")
    if not sep or ns not in ALLOWED_NAMESPACES or not NAME_PATTERN.fullmatch(name):
        raise ValueError(
            f"캔버스 키 {workspace!r}는 'draft' 또는 'user|claude/<이름>' 형식이어야 한다"
        )


def dir_key(workspace: str) -> str:
    """파일/디렉토리 이름용 키 — '/'를 '__'로."""
    return workspace.replace("/", "__")
