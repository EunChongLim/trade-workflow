"""KisDataSource.reload_client_from_env — KIS 자격증명 핫리로드 (이슈 07 후속).

설정 모달에서 KIS_DATA_* 키를 바꾸면 재시작 없이 새 키가 쓰여야 한다.
클라이언트를 **제자리 교체**하는 이유: CachedDataSource·사용자 스토어·스케줄러가
전부 같은 KisDataSource 인스턴스를 감싸고 있어, 인스턴스째 갈아치우면 이미
만들어진 참조들이 옛 키에 남는다. 내부 클라이언트만 바꾸면 전 경로가 다음
호출부터 새 키를 쓴다(진행 중이던 옛 요청은 옛 클라이언트로 완주).
"""

from __future__ import annotations

import pytest

from swing_trader.data_sources.errors import DataSourceError
from swing_trader.data_sources.kis.source import KisDataSource


def _set_env(monkeypatch, *, key: str, secret: str, env: str | None = None) -> None:
    monkeypatch.setenv("KIS_DATA_APP_KEY", key)
    monkeypatch.setenv("KIS_DATA_APP_SECRET", secret)
    if env is None:
        monkeypatch.delenv("KIS_DATA_ENV", raising=False)
    else:
        monkeypatch.setenv("KIS_DATA_ENV", env)


def test_reload_swaps_client_in_place_with_new_credentials(tmp_path, monkeypatch):
    _set_env(monkeypatch, key="OLDKEY", secret="OLDSECRET")
    ds = KisDataSource.from_env(tmp_path)
    old_client = ds.client

    _set_env(monkeypatch, key="NEWKEY", secret="NEWSECRET")
    ds.reload_client_from_env()

    # 자격증명 seam 검증 — _app_key는 매 요청 헤더에 실리는 재료다.
    assert ds.client is not old_client
    assert ds.client._app_key == "NEWKEY"
    assert old_client._app_key == "OLDKEY"  # 진행 중이던 옛 요청은 무손상 완주


def test_reload_honours_domain_switch(tmp_path, monkeypatch):
    _set_env(monkeypatch, key="K", secret="S")
    ds = KisDataSource.from_env(tmp_path)
    assert "openapivts" not in ds.client._base_url  # live 기본

    _set_env(monkeypatch, key="K", secret="S", env="mock")
    ds.reload_client_from_env()
    assert "openapivts" in ds.client._base_url


def test_reload_with_missing_keys_raises_and_keeps_old_client(tmp_path, monkeypatch):
    _set_env(monkeypatch, key="K", secret="S")
    ds = KisDataSource.from_env(tmp_path)
    old_client = ds.client

    monkeypatch.delenv("KIS_DATA_APP_KEY")
    monkeypatch.delenv("KIS_DATA_APP_SECRET")
    with pytest.raises(DataSourceError):
        ds.reload_client_from_env()
    assert ds.client is old_client  # 실패 시 마지막 유효 자격증명 유지
