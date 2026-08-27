"""KIS 자격증명 핫리로드 배선 — env-keys 변경 시 클라이언트 재조립 (이슈 07 후속).

`maybe_reload_kis(app, name)` 하나가 계약이다: env-keys PUT/DELETE가 성공한 뒤
바뀐 키 이름을 넘기면, KIS 키일 때만 해당 클라이언트를 현재 os.environ으로
재조립한다. lifespan이 돌지 않은 조립(TestClient 다수)에서는 조용히 no-op.
"""

from __future__ import annotations

from types import SimpleNamespace

from swing_trader.data_sources.kis.source import KisDataSource
from swing_trader.kis_reload import maybe_reload_kis
from swing_trader.settings import SettingsStore


def _set_data_env(monkeypatch, *, key: str, secret: str) -> None:
    monkeypatch.setenv("KIS_DATA_APP_KEY", key)
    monkeypatch.setenv("KIS_DATA_APP_SECRET", secret)
    monkeypatch.delenv("KIS_DATA_ENV", raising=False)


def _set_trade_env(monkeypatch, *, key: str) -> None:
    monkeypatch.setenv("KIS_TRADE_APP_KEY", key)
    monkeypatch.setenv("KIS_TRADE_APP_SECRET", "TSECRET")
    monkeypatch.setenv("KIS_TRADE_ACCOUNT", "12345678-01")


def _clear_trade_env(monkeypatch) -> None:
    for name in ("KIS_TRADE_APP_KEY", "KIS_TRADE_APP_SECRET", "KIS_TRADE_ACCOUNT"):
        monkeypatch.delenv(name, raising=False)


def _app(tmp_path, monkeypatch, *, max_inflight: int = 7) -> SimpleNamespace:
    """lifespan이 채우는 KIS 관련 state만 흉내낸 최소 앱."""
    _set_data_env(monkeypatch, key="OLDKEY", secret="OLDSECRET")
    base = KisDataSource.from_env(tmp_path)
    settings = SettingsStore(tmp_path / "settings.json")
    settings.set("max_inflight", max_inflight)
    state = SimpleNamespace(
        cache_dir=tmp_path,
        kis_data_source=base,
        kis_client=base.client,
        settings=settings,
        trade_client=None,
    )
    return SimpleNamespace(state=state)


def test_data_key_change_reassembles_data_client(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch, max_inflight=7)
    old_client = app.state.kis_client

    _set_data_env(monkeypatch, key="NEWKEY", secret="NEWSECRET")
    maybe_reload_kis(app, "KIS_DATA_APP_KEY")

    # 데이터소스 내부 클라이언트가 새 자격증명으로 교체되고, 공유 클라이언트
    # 참조(app.state.kis_client — max_inflight PUT의 라이브 적용 대상)도 따라간다.
    assert app.state.kis_client is app.state.kis_data_source.client
    assert app.state.kis_client is not old_client
    assert app.state.kis_client._app_key == "NEWKEY"
    # 설정의 동시 in-flight 캡이 새 클라이언트에 재적용된다(생성 기본값 아님).
    assert app.state.kis_client._gate._limit == 7


def test_data_reload_failure_keeps_last_working_client(tmp_path, monkeypatch):
    """키 삭제 + .env 폴백 부재 — 마지막 유효 자격증명으로 계속 동작(로그 경고)."""
    app = _app(tmp_path, monkeypatch)
    old_client = app.state.kis_client

    monkeypatch.delenv("KIS_DATA_APP_KEY")
    monkeypatch.delenv("KIS_DATA_APP_SECRET")
    maybe_reload_kis(app, "KIS_DATA_APP_KEY")  # 예외를 올리지 않는다

    assert app.state.kis_client is old_client
    assert app.state.kis_data_source.client is old_client


def test_trade_key_change_reassembles_trade_client(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    _set_trade_env(monkeypatch, key="TRADEKEY2")

    maybe_reload_kis(app, "KIS_TRADE_APP_KEY")

    assert app.state.trade_client is not None
    assert app.state.trade_client._app_key == "TRADEKEY2"


def test_trade_keys_unset_resets_trade_client_to_none(tmp_path, monkeypatch):
    """거래 키 삭제(폴백 없음) → 기동과 같은 의미의 None — 사용 시 명확한 안내."""
    app = _app(tmp_path, monkeypatch)
    _set_trade_env(monkeypatch, key="TRADEKEY")
    maybe_reload_kis(app, "KIS_TRADE_APP_KEY")
    assert app.state.trade_client is not None

    _clear_trade_env(monkeypatch)
    maybe_reload_kis(app, "KIS_TRADE_ACCOUNT")
    assert app.state.trade_client is None


def test_non_kis_key_is_a_noop(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    old_client = app.state.kis_client
    _set_trade_env(monkeypatch, key="TRADEKEY")

    maybe_reload_kis(app, "NAVER_CLIENT_ID")

    assert app.state.kis_client is old_client
    assert app.state.trade_client is None  # 거래 클라이언트도 건드리지 않는다


def test_lifespan_app_hot_reloads_kis_data_key_via_env_keys_put(
    tmp_path, monkeypatch
):
    """수용 테스트 — 실제 앱(lifespan)에서 설정 PUT 한 번으로 새 키가 쓰인다.

    env_keys 스토어는 import 시점에 실 경로로 조립되므로 tmp 인스턴스로
    교체한다(루트 conftest가 계정·사용자 스토어에 하는 것과 같은 격리).
    """
    from fastapi.testclient import TestClient

    from swing_trader.env_keys import EnvKeyStore
    from swing_trader.main import app

    # PUT이 os.environ을 직접 덮으므로 monkeypatch로 원상복구를 보장한다.
    monkeypatch.setenv("KIS_DATA_APP_KEY", "boot-key")
    monkeypatch.setenv("KIS_DATA_APP_SECRET", "boot-secret")
    monkeypatch.setattr(
        app.state, "env_keys", EnvKeyStore(tmp_path / "env_keys.json"), raising=False
    )

    with TestClient(app) as c:
        # lifespan이 핫리로드 배선에 필요한 state를 채웠다.
        assert app.state.kis_client is app.state.kis_data_source.client
        assert app.state.kis_client._app_key == "boot-key"

        r = c.put(
            "/settings/env-keys",
            json={"name": "KIS_DATA_APP_KEY", "value": "hot-key-5678"},
        )
        assert r.status_code == 200
        # 재시작 없이 살아있는 공유 클라이언트가 새 키로 교체됐다.
        assert app.state.kis_client._app_key == "hot-key-5678"
        assert app.state.kis_data_source.client is app.state.kis_client


def test_noop_when_lifespan_state_absent(tmp_path, monkeypatch):
    """lifespan 없이 뜬 앱(TestClient 다수) — KIS state가 없으면 조용히 무시."""
    app = SimpleNamespace(state=SimpleNamespace())
    maybe_reload_kis(app, "KIS_DATA_APP_KEY")  # 크래시 없음이 계약의 전부
    maybe_reload_kis(app, "KIS_TRADE_APP_KEY")
