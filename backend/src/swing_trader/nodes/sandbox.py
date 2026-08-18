"""파일 쓰기 노드의 경로 경계 (이슈 14 D항).

`excel_download`·`discovery_persist`는 **파라미터로 받은 경로에 서버 파일시스템을
직접 쓴다**. 1인용 도구에서는 "내 컴퓨터의 내 파일"이었지만 멤버가 생기는 순간
임의 경로 쓰기가 된다 — `C:\\Windows\\...`, `../../backend/.env`, `/etc/cron.d/x`.

여기서 하는 일은 하나다: **사용자 디렉토리 아래로 강제**하고 벗어나려는 시도를
거부한다. 조용히 정규화하지 않는 이유는 사용자가 "저장했다는데 파일이 어디 갔지"를
겪지 않게 하기 위해서다 — 거부는 어디에 쓸 수 있는지까지 말해 준다.

`user_data_root`가 없는 호출(엔진 직접 사용·스크립트·자동매매 스케줄러)은 예전
동작 그대로다. API·WS 파이프라인 경로는 **항상** 이 루트를 싣는다 —
`tests/api/test_output_sandbox.py`가 그 배선을 못 박는다.
"""

from __future__ import annotations

import ntpath
import posixpath
from pathlib import Path, PurePosixPath, PureWindowsPath

# 노드가 파일을 쓰는 하위 디렉토리 — 사용자 데이터 루트 아래.
OUTPUTS_DIRNAME = "outputs"


class UnsafeOutputPathError(ValueError):
    """사용자 출력 디렉토리를 벗어나려는 경로 — 명확한 거부."""


def _is_rooted(raw: str) -> bool:
    """절대경로·드라이브 지정·UNC를 **양쪽 규약 모두로** 판정한다.

    POSIX에서 돌 때도 `C:\\evil`을 통과시키면 안 된다(스펙이 요구하는 형태다).
    반대로 Windows에서 `/etc/passwd`도 마찬가지다.
    """
    if not raw:
        return False
    if raw[0] in ("/", "\\"):
        return True
    if ntpath.isabs(raw) or posixpath.isabs(raw):
        return True
    return bool(PureWindowsPath(raw).drive or PurePosixPath(raw).is_absolute())


def _parts(raw: str) -> list[str]:
    """구분자를 양쪽 다 인정해 조각으로 쪼갠다(`a/b\\c` 같은 혼합도 포함)."""
    return [p for p in raw.replace("\\", "/").split("/") if p not in ("", ".")]


def safe_output_path(root: Path, raw: str, *, what: str = "파일") -> Path:
    """`raw`를 `root` 아래의 안전한 경로로 해석한다. 벗어나면 예외.

    거부 대상: 절대경로(`/etc/passwd`), 드라이브 지정(`C:\\x`), UNC(`\\\\srv\\s`),
    상위 이동(`../`·`..\\`), 빈 경로. 심볼릭 링크는 범위 밖(스펙 명시).
    """
    root = Path(root).resolve()
    if not raw or not raw.strip():
        raise UnsafeOutputPathError(f"{what} 경로가 비어 있습니다.")
    if _is_rooted(raw):
        raise UnsafeOutputPathError(
            f"{what} 경로에 절대경로·드라이브를 쓸 수 없습니다: {raw!r} — "
            f"내 출력 폴더 기준의 상대 경로(예: 'picks.xlsx')로 적어 주세요."
        )
    parts = _parts(raw)
    if any(p == ".." for p in parts):
        raise UnsafeOutputPathError(
            f"{what} 경로에 상위 폴더(..)를 쓸 수 없습니다: {raw!r} — "
            f"내 출력 폴더 안으로만 저장됩니다."
        )
    if not parts:
        raise UnsafeOutputPathError(f"{what} 경로가 비어 있습니다: {raw!r}")

    resolved = (root / Path(*parts)).resolve()
    # 마지막 방어 — 위 규칙을 다 통과해도 실제로 루트 밖이면 거부한다.
    if not (resolved == root or root in resolved.parents):
        raise UnsafeOutputPathError(
            f"{what} 경로가 내 출력 폴더를 벗어납니다: {raw!r}"
        )
    return resolved


def outputs_root(user_data_root: Path) -> Path:
    return Path(user_data_root) / OUTPUTS_DIRNAME


__all__ = ["OUTPUTS_DIRNAME", "UnsafeOutputPathError", "outputs_root", "safe_output_path"]
