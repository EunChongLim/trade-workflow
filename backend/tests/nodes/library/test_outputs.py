import pandas as pd
import pytest

from swing_trader.nodes.base import ExecutionContext, NodeCategory, ParamsBase
from swing_trader.nodes.errors import NodeContractError
from swing_trader.nodes.library.outputs import (
    ExcelDownloadOutputNode,
    ResultListOutputNode,
)


def test_result_list_metadata():
    assert ResultListOutputNode.category == NodeCategory.OUTPUT
    assert ResultListOutputNode.type_name == "result_list"


def test_result_list_passes_through():
    df = pd.DataFrame([{"ticker": "005930", "name": "삼성전자"}])
    out = ResultListOutputNode(ParamsBase()).run([df], ExecutionContext())
    assert out is df


# ----------------------------- ExcelDownloadOutputNode -----------------------------


def test_excel_download_metadata():
    assert ExcelDownloadOutputNode.category == NodeCategory.OUTPUT
    assert ExcelDownloadOutputNode.type_name == "excel_download"


def test_excel_download_writes_xlsx_file(tmp_path):
    out_path = tmp_path / "result.xlsx"
    df = pd.DataFrame(
        [
            {"ticker": "005930", "name": "삼성전자", "score": 90.0},
            {"ticker": "000660", "name": "SK하이닉스", "score": 80.0},
        ]
    )
    node = ExcelDownloadOutputNode(
        ExcelDownloadOutputNode.Params(filename=str(out_path))
    )
    node.run([df], ExecutionContext())

    assert out_path.exists()
    loaded = pd.read_excel(out_path, dtype={"ticker": str})
    assert list(loaded["ticker"]) == ["005930", "000660"]
    assert list(loaded["name"]) == ["삼성전자", "SK하이닉스"]


def test_excel_download_respects_include_columns(tmp_path):
    out_path = tmp_path / "result.xlsx"
    df = pd.DataFrame(
        [{"ticker": "005930", "name": "삼성전자", "score": 90.0, "extra": "drop"}]
    )
    node = ExcelDownloadOutputNode(
        ExcelDownloadOutputNode.Params(
            filename=str(out_path), include_columns=["ticker", "score"]
        )
    )
    node.run([df], ExecutionContext())

    loaded = pd.read_excel(out_path)
    assert list(loaded.columns) == ["ticker", "score"]


def test_excel_download_raises_on_missing_include_columns(tmp_path):
    out_path = tmp_path / "result.xlsx"
    df = pd.DataFrame([{"ticker": "005930"}])
    node = ExcelDownloadOutputNode(
        ExcelDownloadOutputNode.Params(
            filename=str(out_path), include_columns=["ticker", "score_nonexistent"]
        )
    )
    with pytest.raises(NodeContractError, match="score_nonexistent"):
        node.run([df], ExecutionContext())


def test_excel_download_returns_input_dataframe_passthrough(tmp_path):
    out_path = tmp_path / "result.xlsx"
    df = pd.DataFrame([{"ticker": "A"}])
    node = ExcelDownloadOutputNode(
        ExcelDownloadOutputNode.Params(filename=str(out_path))
    )
    out = node.run([df], ExecutionContext())
    assert out is df


def test_excel_download_params_validation():
    with pytest.raises(Exception):
        ExcelDownloadOutputNode.Params(filename="")  # 빈 경로 거부
