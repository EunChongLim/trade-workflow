"""앱 설정 — 작은 단일 JSON 영속 key→value 저장소 (ADR 0004 "추가").

최소 범용: 지금 쓰는 키는 ``max_inflight`` 하나지만 키 추가가 사소하도록
형태만 일반화(스키마/검증/마이그레이션 없는 비-프레임워크). 값 검증은
경계(설정 API / KisClient)에서 한다 — 저장소는 단순 read/write.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

# 동시 in-flight KIS 요청 캡의 안전 기본값 (ADR 0004 "기본 K=2 잠금").
# KisClient 생성자 기본(max_inflight=2)과 동일한 안전 바닥값.
DEFAULT_MAX_INFLIGHT = 2

# AI 패널 기본 모델 (ADR 0010). 어댑터가 매 턴 재조회 — PUT 후 다음 턴부터 반영.
DEFAULT_CHAT_MODEL = "claude-sonnet-4-6"

# AI 패널 턴 타임아웃 기본(초) — hang 시 세션 lock 영구 점유 방지. 설정 모달에서 조절.
DEFAULT_CHAT_TURN_TIMEOUT_SEC = 600

# 노드 빌드(ADR 0015) — 빌더 에이전트 1회 파견의 시간 상한과 모델.
DEFAULT_NODE_BUILD_TIMEOUT_SEC = 1800
DEFAULT_NODE_BUILD_MODEL = DEFAULT_CHAT_MODEL


class SettingsStore:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._lock = threading.Lock()
        self._data: dict[str, Any] = self._load()

    def _load(self) -> dict[str, Any]:
        # 부재/손상 파일은 빈 설정으로 회복 — get이 호출자 기본값 반환
        # (시작을 막지 않는다; 사용자 편집 파일 = 시스템 경계).
        try:
            raw = self._path.read_text(encoding="utf-8")
        except (FileNotFoundError, OSError):
            return {}
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = value
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(self._path.suffix + ".tmp")
            tmp.write_text(
                json.dumps(self._data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            tmp.replace(self._path)
