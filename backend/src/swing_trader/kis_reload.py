"""KIS 자격증명 핫리로드 — env-keys 변경을 살아있는 클라이언트에 반영 (이슈 07 후속).

Naver/DART/Telegram 어댑터는 호출 시점에 os.environ을 읽어 EnvKeyStore의 핫
반영이 그대로 통하지만, KIS는 lifespan 기동 시 ``from_env()`` 1회 조립이
자격증명을 캡처한다. env-keys PUT/DELETE가 **성공한 뒤** 바뀐 키 이름으로
``maybe_reload_kis``를 부르면, KIS 키일 때만 해당 클라이언트를 현재
os.environ으로 재조립한다 — 재시작 불필요.

- 데이터(KIS_DATA_*): ``KisDataSource.reload_client_from_env``로 내부 클라이언트
  **제자리 교체**(CachedDataSource·사용자 스토어·스케줄러가 같은 인스턴스를
  감싸므로 전 경로에 즉시 전파) + 공유 참조 ``app.state.kis_client`` 갱신 +
  설정의 max_inflight 재적용. 재조립 실패(키 삭제·.env 폴백 부재)는 마지막
  유효 클라이언트 유지 + 경고 로그 — 기동과 달리 여기서 앱을 죽일 수 없고,
  재시작하면 기동 시점의 명확한 에러가 대신 말한다.
- 거래(KIS_TRADE_*): 전 소비자(스케줄러 틱·라우터 Depends)가 호출 시점에
  ``app.state.trade_client``를 읽으므로 통째 재조립. 미설정이면 None —
  기동과 같은 의미(사용 시 명확한 안내 에러).
- 토큰 캐시는 발급한 app_key에 묶여 있어(``_token.py``) 키가 바뀌면 자연
  재발급되고, 같은 키로 되돌리면 재사용된다(1일 1회 발급 원칙 유지).
- 진행 중(in-flight) 요청은 옛 클라이언트로 완주한다 — 참조 교체는 새 호출부터.
"""

from __future__ import annotations

import logging

from .data_sources.errors import DataSourceError
from .settings import DEFAULT_MAX_INFLIGHT

logger = logging.getLogger("swing_trader.kis_reload")

KIS_DATA_KEYS = frozenset(
    {"KIS_DATA_APP_KEY", "KIS_DATA_APP_SECRET", "KIS_DATA_ENV"}
)
KIS_TRADE_KEYS = frozenset(
    {"KIS_TRADE_APP_KEY", "KIS_TRADE_APP_SECRET", "KIS_TRADE_ACCOUNT"}
)


def maybe_reload_kis(app, name: str) -> None:
    """env-keys 변경 1건(name) 반영 — KIS 키가 아니면 no-op.

    lifespan이 돌지 않은 조립(TestClient 다수)에서는 KIS state 자체가 없으므로
    조용히 무시한다 — 그 앱엔 갱신할 클라이언트도 없다.
    """
    if name in KIS_DATA_KEYS:
        _reload_data(app)
    elif name in KIS_TRADE_KEYS:
        _reload_trade(app)


def _reload_data(app) -> None:
    base = getattr(app.state, "kis_data_source", None)
    if base is None:
        return
    try:
        base.reload_client_from_env()
    except DataSourceError:
        logger.warning(
            "KIS 데이터 자격증명 재조립 실패 — 마지막 유효 자격증명으로 계속 "
            "동작한다(재시작 시에는 기동이 명확한 에러로 거부)",
            exc_info=True,
        )
        return
    # 공유 클라이언트 참조 갱신 — max_inflight PUT의 라이브 적용 대상이 옛
    # 클라이언트에 남으면 이후 설정 변경이 허공에 적용된다.
    app.state.kis_client = base.client
    settings = getattr(app.state, "settings", None)
    limit = (
        settings.get("max_inflight", DEFAULT_MAX_INFLIGHT)
        if settings is not None
        else DEFAULT_MAX_INFLIGHT
    )
    base.client.set_limit(limit)
    logger.info("KIS 데이터 클라이언트 재조립 완료 — 새 자격증명 즉시 적용")


def _reload_trade(app) -> None:
    cache_dir = getattr(app.state, "cache_dir", None)
    if cache_dir is None:
        return
    from .data_sources.kis._trade_client import KisTradeClient

    try:
        app.state.trade_client = KisTradeClient.from_env(cache_dir)
        logger.info("KIS 모의 주문 클라이언트 재조립 완료 — 새 자격증명 즉시 적용")
    except DataSourceError:
        # 기동(lifespan)과 같은 의미의 선택적 부재 — 사용 시 명확한 안내 에러.
        app.state.trade_client = None
        logger.warning(
            "KIS 거래 자격증명 미완비 — 모의 주문 클라이언트 비활성화(None)",
            exc_info=True,
        )
