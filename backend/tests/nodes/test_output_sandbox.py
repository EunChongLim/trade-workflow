"""파일 출력 샌드박스 (이슈 14 D항) — 임의 경로 쓰기 차단.

1인용 도구에서는 `filename`이 "내 컴퓨터의 내 파일"이었다. 멤버가 생기는 순간
그건 **서버 파일시스템 임의 쓰기**다. 여기서 고정하는 것은 두 가지다:
  1. 경로 이탈은 조용히 정규화되지 않고 **명확한 에러**로 거부된다.
  2. API·WS 파이프라인 경로가 사용자 루트를 **항상** 싣는다(배선 회귀 가드).
"""

from __future__ import annotations

import pandas as pd
import pytest

from swing_trader.nodes.base import ExecutionContext
from swing_trader.nodes.errors import NodeContractError
from swing_trader.nodes.library.outputs import ExcelDownloadOutputNode
from swing_trader.nodes.library.persist import (
    DiscoveryPersistOutputNode,
    DiscoveryPersistParams,
)
from swing_trader.nodes.sandbox import (
    UnsafeOutputPathError,
    outputs_root,
    safe_output_path,
)

# 스펙이 요구한 형태들 — 심볼릭 링크는 명시적으로 범위 밖.
ESCAPES = [
    "../escape.xlsx",
    "..\\escape.xlsx",
    "sub/../../escape.xlsx",
    "C:\\Windows\\evil.xlsx",
    "c:/temp/evil.xlsx",
    "/etc/passwd",
    "\\\\server\\share\\evil.xlsx",
    "/absolute/inside-looking.xlsx",
]


@pytest.mark.parametrize("raw", ESCAPES)
def test_safe_output_path_rejects_escapes(tmp_path, raw):
    with pytest.raises(UnsafeOutputPathError):
        safe_output_path(tmp_path, raw)


@pytest.mark.parametrize("raw", ["", "   ", "."])
def test_safe_output_path_rejects_empty(tmp_path, raw):
    with pytest.raises(UnsafeOutputPathError):
        safe_output_path(tmp_path, raw)


@pytest.mark.parametrize(
    "raw", ["picks.xlsx", "./picks.xlsx", "sub/picks.xlsx", "sub\\deep\\picks.xlsx"]
)
def test_safe_output_path_accepts_relative_inside(tmp_path, raw):
    resolved = safe_output_path(tmp_path, raw)
    assert tmp_path.resolve() in resolved.parents


def test_dotdot_is_rejected_even_when_it_would_land_inside(tmp_path):
    """`a/../b`는 결과적으로 안전하지만 거부한다 — 규칙이 단순해야 뚫리지 않는다."""
    with pytest.raises(UnsafeOutputPathError):
        safe_output_path(tmp_path, "a/../b.xlsx")


def test_error_message_says_where_files_go(tmp_path):
    """거부는 "안 된다"로 끝나지 않고 **어디에 쓸 수 있는지**를 말한다."""
    with pytest.raises(UnsafeOutputPathError) as e:
        safe_output_path(tmp_path, "C:\\evil.xlsx")
    assert "상대 경로" in str(e.value)


# ── 엑셀 노드 ───────────────────────────────────────────────────────────────


def _df() -> pd.DataFrame:
    return pd.DataFrame({"ticker": ["005930"], "name": ["삼성전자"]})


@pytest.mark.parametrize("raw", ESCAPES)
def test_excel_download_rejects_escape_with_user_context(tmp_path, raw):
    node = ExcelDownloadOutputNode(ExcelDownloadOutputNode.Params(filename=raw))
    ctx = ExecutionContext(user_data_root=tmp_path)
    with pytest.raises(NodeContractError):
        node.run([_df()], ctx)


def test_excel_download_writes_into_the_user_outputs_dir(tmp_path):
    node = ExcelDownloadOutputNode(
        ExcelDownloadOutputNode.Params(filename="picks/today.xlsx")
    )
    node.run([_df()], ExecutionContext(user_data_root=tmp_path))
    assert (outputs_root(tmp_path) / "picks" / "today.xlsx").exists()


def test_excel_download_without_user_context_keeps_legacy_behavior(tmp_path):
    """엔진 직접 사용·스크립트·자동매매 스케줄러 경로 — 사용자 개념이 없다."""
    target = tmp_path / "legacy.xlsx"
    node = ExcelDownloadOutputNode(
        ExcelDownloadOutputNode.Params(filename=str(target))
    )
    node.run([_df()], ExecutionContext())
    assert target.exists()


# ── 발굴 DB ─────────────────────────────────────────────────────────────────


def test_discovery_db_default_maps_to_the_user_file(tmp_path):
    """기존 워크스페이스에 저장된 기본값(`.cache/swing-trader.db`)은 이관된 내 파일로."""
    node = DiscoveryPersistOutputNode(DiscoveryPersistParams(table_name="picks"))
    node.run([_df()], ExecutionContext(user_data_root=tmp_path))
    assert (tmp_path / "swing-trader.db").exists()
    assert not (tmp_path / ".cache").exists()


def test_discovery_db_rejects_escape(tmp_path):
    node = DiscoveryPersistOutputNode(
        DiscoveryPersistParams(table_name="picks", db_path="../../evil.db")
    )
    with pytest.raises(NodeContractError):
        node.run([_df()], ExecutionContext(user_data_root=tmp_path))


def test_discovery_db_custom_relative_path_stays_inside(tmp_path):
    node = DiscoveryPersistOutputNode(
        DiscoveryPersistParams(table_name="picks", db_path="dbs/mine.db")
    )
    node.run([_df()], ExecutionContext(user_data_root=tmp_path))
    assert (tmp_path / "dbs" / "mine.db").exists()
