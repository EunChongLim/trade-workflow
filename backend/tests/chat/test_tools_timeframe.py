"""AI 패널 쓰기 도구의 timeframe 정직 가드 (ADR 0013).

write_workspace가 두 층을 강제한다:
  1. 미지원 timeframe 스펙은 거부 — 에러 텍스트에 다음 행동(create_dev_issue)이
     담긴다 (에러 텍스트 = AI self-heal 입력).
  2. 초단타류 라벨 + 일봉 스펙은 저장은 되지만 warnings로 사실을 되돌려 준다 —
     AI가 사용자에게 "이건 일봉으로 돈다"를 전달할 근거.
"""

from __future__ import annotations

import pytest


def _spec_dict(timeframe: str | None = None) -> dict:
    payload: dict = {
        "nodes": [
            {
                "id": "src",
                "type": "custom_tickers_source",
                "params": {"tickers": ["005930"]},
            }
        ],
        "edges": [],
    }
    if timeframe is not None:
        payload["timeframe"] = timeframe
    return payload


def test_write_workspace_rejects_unsupported_timeframe(svc):
    # 15m은 S5에서 개방 — 아직 안 열린 5m으로 가드 자체를 검증한다.
    with pytest.raises(ValueError) as e:
        svc.write_workspace("ai", "scalp-1", _spec_dict(timeframe="5m"))
    msg = str(e.value)
    assert "5m" in msg
    assert "create_dev_issue" in msg  # self-heal 다음 행동


def test_write_workspace_accepts_15m_after_s5(svc):
    # S5 개방의 관측면 — 15m 스펙(관심종목 소스만)은 이제 저장된다.
    result = svc.write_workspace("ai", "intraday-1", _spec_dict(timeframe="15m"))
    assert result["ok"] is True


def test_write_workspace_warns_on_intraday_label_over_daily_spec(svc):
    result = svc.write_workspace(
        "ai", "exp-1", _spec_dict(), label="초단타 눌림 실험"
    )
    assert result["ok"] is True  # 저장 자체는 된다 — 라벨은 강제 불가
    assert any("일봉" in w for w in result["warnings"])
    # 행동 이벤트에도 실린다 — 행동 카드가 경고를 표시할 근거.
    action = svc._test_actions[-1]
    assert action["warnings"] == result["warnings"]


def test_write_workspace_warns_on_intraday_workspace_name(svc):
    # name은 [a-zA-Z0-9_-]라 한국어 키워드가 못 들어간다 — 영문 키워드로 검사.
    result = svc.write_workspace("ai", "scalping-v1", _spec_dict())
    assert any("일봉" in w for w in result["warnings"])


def test_write_workspace_plain_label_has_no_warnings_key(svc):
    # 경고 없는 저장은 이 기능 도입 전과 payload가 같아야 한다 (잡음 방지).
    result = svc.write_workspace("ai", "exp-2", _spec_dict(), label="전황식 눌림")
    assert "warnings" not in result
    assert "warnings" not in svc._test_actions[-1]
