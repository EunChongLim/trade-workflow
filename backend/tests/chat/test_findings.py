"""검증 기록 열람 — AI가 이미 반증된 아이디어를 다시 제안하지 않도록."""

import pytest

from swing_trader.chat.findings import FindingsReader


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


# ── 접두 일치 모호성 (Fix round 1 Minor 3) ──────────────────────────────────
#
# 실 저장소 docs/adr/에는 접두가 겹치는 두 문서가 없어(0008은 유일하게
# 시작하는 문서 하나) 위 svc_with_runner 테스트로는 모호성을 재현할 수
# 없다 — tmp_path에 직접 접두가 겹치는 문서 2개를 만들어 검증한다.


def test_ambiguous_prefix_lists_candidates(tmp_path):
    """접두가 둘 이상과 겹치면 하나를 임의로 골라주지 않고 후보를 나열해 거부한다."""
    adr_dir = tmp_path / "docs" / "adr"
    adr_dir.mkdir(parents=True)
    (adr_dir / "0001-alpha.md").write_text("# Alpha\n본문 알파.\n", encoding="utf-8")
    (adr_dir / "0001-beta.md").write_text("# Beta\n본문 베타.\n", encoding="utf-8")
    reader = FindingsReader(docs_root=tmp_path / "docs", context_file=tmp_path / "CONTEXT.md")

    with pytest.raises(ValueError) as exc:
        reader.read("0001")

    assert "0001-alpha" in str(exc.value)
    assert "0001-beta" in str(exc.value)


def test_exact_match_wins_despite_prefix_ambiguity(tmp_path):
    """이름이 정확히 일치하면, 그 이름이 다른 문서의 접두이기도 해도 모호하다고 거부하지 않는다."""
    adr_dir = tmp_path / "docs" / "adr"
    adr_dir.mkdir(parents=True)
    (adr_dir / "0001.md").write_text("# Exact\n본문 정확.\n", encoding="utf-8")
    (adr_dir / "0001-extra.md").write_text("# Extra\n본문 여분.\n", encoding="utf-8")
    reader = FindingsReader(docs_root=tmp_path / "docs", context_file=tmp_path / "CONTEXT.md")

    out = reader.read("0001")

    assert out["name"] == "0001"
    assert out["title"] == "Exact"
