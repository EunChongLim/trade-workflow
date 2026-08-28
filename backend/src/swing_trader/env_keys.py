"""EnvKeyStore — 설정 모달에서 관리하는 런타임 API 키 저장소.

노드가 동적으로 추가되면(ADR 0015 빌드 잡) 필요한 외부 API 키도 함께 늘어난다
— 예: news_score의 NAVER_CLIENT_ID/SECRET. .env 손편집·재시작 대신 설정 모달
표에서 추가/수정/삭제하고 **즉시 os.environ에 반영**한다(어댑터들은 호출 시점에
``os.environ.get``을 읽으므로 재시작 불필요).

- 저장: 로컬 플레인텍스트 JSON(KIS ``.env``와 동일 신뢰 모델 — ADR 0009의
  oauth_token.json과 같은 결).
- 우선순위: **이 스토어가 .env보다 나중에 적용**된다(UI에서 고친 값 = 최신 의도).
  같은 키가 .env에도 있으면 스토어 값이 덮고, 스토어에서 삭제하면 .env 값이
  즉시 복귀한다(이슈 07 — dotenv_path 배선 시; delete docstring 참조).
- 조회는 마스킹 미리보기만 — 값 전문은 API로 되돌려주지 않는다(수정 = 덮어쓰기).
- ``ANTHROPIC_API_KEY``는 등록 거부: 이 앱은 Claude를 OAuth(키 0원)로 쓰고
  채팅 어댑터가 이 키를 프로세스에서 제거한다(ADR 0010) — 등록을 허용하면
  가드와 충돌하고 과금 경로가 열린다.
"""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

from dotenv import dotenv_values

_NAME_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_VALUE_MAX = 4096
_PREVIEW_TAIL = 4

# 등록 금지 키 — 각 항목의 근거를 명시한다(목록이 늘 땐 근거도 함께).
_FORBIDDEN: dict[str, str] = {
    "ANTHROPIC_API_KEY": (
        "이 앱은 Claude를 OAuth(키 비용 0원)로 사용한다 — API 키를 등록하면 "
        "과금 경로가 열리고 채팅 어댑터의 키 제거 가드(ADR 0010)와 충돌한다"
    ),
}


def _preview(value: str) -> str:
    if len(value) > _PREVIEW_TAIL * 2:
        return "****" + value[-_PREVIEW_TAIL:]
    return "****"


class EnvKeyStore:
    def __init__(self, path: Path, dotenv_path: Path | None = None) -> None:
        self._path = Path(path)
        # 삭제 시 .env 폴백 복원용(이슈 07) — 없으면 복원 없이 unset만 한다.
        self._dotenv_path = Path(dotenv_path) if dotenv_path is not None else None
        self._lock = threading.Lock()
        self._data: dict[str, str] = self._load()

    def _load(self) -> dict[str, str]:
        # 부재/손상 파일은 빈 스토어로 회복 (SettingsStore와 동일 관용)
        try:
            parsed = json.loads(self._path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError, OSError):
            return {}
        if not isinstance(parsed, dict):
            return {}
        return {
            k: v for k, v in parsed.items()
            if isinstance(k, str) and isinstance(v, str)
        }

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(self._path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        tmp.replace(self._path)

    def list(self) -> list[dict[str, str]]:
        """이름 + 마스킹 미리보기 — 값 전문은 내보내지 않는다."""
        with self._lock:
            return [
                {"name": name, "preview": _preview(value)}
                for name, value in sorted(self._data.items())
            ]

    def list_effective(self) -> list[dict[str, object]]:
        """실효 키 목록 — 스토어 키와 .env 키를 한 표로.

        설정 화면이 스토어만 보여주면 .env에 이미 유효한 키가 있어도 "키가
        하나도 없다"로 읽힌다 — 그 상태에서 새로 입력한 (잘못된) 값이 유효한
        .env 값을 조용히 덮은 실사고(2026-08-28 NAVER 401)의 뿌리 교정.
        source가 실제로 쓰이는 값의 출처(스토어가 .env보다 우선)이고,
        overrides_dotenv는 스토어 값이 .env 값을 덮는 중임을 알린다.
        _FORBIDDEN 키는 .env에 있어도 안 싣는다 — 프로세스에서 제거되는 키를
        '실효'로 보여주면 거짓말이 된다(ADR 0010의 ANTHROPIC_API_KEY).
        """
        dotenv: dict[str, str] = {}
        if self._dotenv_path is not None:
            try:
                dotenv = {
                    k: v
                    for k, v in dotenv_values(self._dotenv_path).items()
                    if isinstance(v, str) and k not in _FORBIDDEN
                }
            except OSError:
                dotenv = {}
        with self._lock:
            rows: list[dict[str, object]] = []
            for name in sorted(set(self._data) | set(dotenv)):
                in_store = name in self._data
                rows.append(
                    {
                        "name": name,
                        "preview": _preview(
                            self._data[name] if in_store else dotenv[name]
                        ),
                        "source": "store" if in_store else "dotenv",
                        "overrides_dotenv": in_store and name in dotenv,
                    }
                )
            return rows

    def set(self, name: str, value: str) -> None:
        """추가/수정 — 저장과 동시에 os.environ 핫 반영."""
        if not _NAME_PATTERN.fullmatch(name or ""):
            raise ValueError(
                f"키 이름 {name!r}은 대문자·숫자·언더스코어(첫 글자는 대문자) "
                "형식이어야 한다 — 예: NAVER_CLIENT_ID"
            )
        if name in _FORBIDDEN:
            raise ValueError(f"{name}은 등록할 수 없다 — {_FORBIDDEN[name]}")
        if not value or not isinstance(value, str):
            raise ValueError("값이 비어 있다")
        if len(value) > _VALUE_MAX:
            raise ValueError(f"값이 너무 길다 (최대 {_VALUE_MAX}자)")
        with self._lock:
            self._data[name] = value
            self._save()
            os.environ[name] = value

    def delete(self, name: str) -> None:
        """삭제 — 같은 키가 .env에 있으면 즉시 그 값으로 되돌리고(이슈 07,
        재시작 불필요 계약을 삭제에도 지킨다), 없으면 os.environ에서 뺀다.

        스토어가 덮기 전에 셸 환경변수로 들어온 값은 복원할 수 없다 — set()이
        os.environ을 직접 덮어 원래 값이 남지 않는다(.env와 달리 재독 경로 없음).
        """
        with self._lock:
            if name not in self._data:
                raise ValueError(f"등록된 키 {name!r}이 없다")
            del self._data[name]
            self._save()
            fallback = self._dotenv_fallback(name)
            if fallback is not None:
                os.environ[name] = fallback
            else:
                os.environ.pop(name, None)

    def _dotenv_fallback(self, name: str) -> str | None:
        if self._dotenv_path is None:
            return None
        try:
            value = dotenv_values(self._dotenv_path).get(name)
        except OSError:
            return None
        return value if isinstance(value, str) else None

    def apply_to_environ(self) -> None:
        """기동 시 1회 — 저장된 키 전부를 os.environ에 반영 (load_dotenv 뒤에)."""
        with self._lock:
            for name, value in self._data.items():
                os.environ[name] = value
