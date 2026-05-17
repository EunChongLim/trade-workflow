"""SettingsStore — 작은 단일 JSON 영속 key→value (ADR 0004 "추가").

최소 범용: 지금은 필드 1개(max_inflight)지만 추가가 사소하도록 형태만
일반화. 시작 시 로드, 변경 시 영속, 손상 파일은 기본값으로 회복(경계 방어).
"""

from __future__ import annotations

from swing_trader.settings import SettingsStore


def test_round_trip_default_persist_reload(tmp_path):
    p = tmp_path / "settings.json"
    s = SettingsStore(p)
    # 파일 부재 → 제공한 기본값
    assert s.get("max_inflight", 2) == 2
    # 변경 → 즉시 반영 + 디스크 영속
    s.set("max_inflight", 5)
    assert s.get("max_inflight", 2) == 5
    assert p.exists()
    # 새 인스턴스(재기동 모사) → 디스크에서 재로드
    assert SettingsStore(p).get("max_inflight", 2) == 5


def test_corrupt_file_falls_back_to_default(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text("{ not json", encoding="utf-8")
    s = SettingsStore(p)
    assert s.get("max_inflight", 2) == 2
