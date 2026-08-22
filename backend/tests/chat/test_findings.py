"""검증 기록 열람 — AI가 이미 반증된 아이디어를 다시 제안하지 않도록."""

import pytest


def test_listing_returns_adr_titles(svc_with_runner):
    docs = svc_with_runner.read_verified_findings()
    names = [d["name"] for d in docs]
    assert "CONTEXT" in names
    assert any(n.startswith("0008") for n in names)
    assert all("title" in d for d in docs)


def test_reading_one_doc_returns_body(svc_with_runner):
    out = svc_with_runner.read_verified_findings("0008")
    assert out["name"].startswith("0008")
    assert len(out["body"]) > 100


def test_path_traversal_is_refused(svc_with_runner):
    with pytest.raises(ValueError):
        svc_with_runner.read_verified_findings("../../../.env")


def test_unknown_doc_is_refused(svc_with_runner):
    with pytest.raises(ValueError, match="찾을 수 없다"):
        svc_with_runner.read_verified_findings("9999")
