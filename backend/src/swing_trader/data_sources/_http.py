"""KRX HTTP 기본 타임아웃 주입.

pykrx/FinanceDataReader는 ``requests`` 호출에 ``timeout``을 넘기지 않는다.
KRX 서버가 느리거나 응답을 안 주면 그 한 종목 fetch가 **영구 블로킹**되어
워커 스레드가 멈추고, 협력적 취소(종목 간 ``report_progress`` 경계 체크)도
그 시간만큼 안 먹는다("OHLCV 28/712에서 멈춤 + 중지 무반응"의 근본 원인).

``requests.sessions.Session.request``에 기본 ``timeout``을 1회(idempotent)
주입한다. pykrx의 미인증 경로는 매 호출 새 ``requests.Session()``을 만들고
인증 경로는 KRXSession을 쓰므로, 특정 세션 주입(set_session)으로는 양 경로를
못 덮는다 — 클래스 메서드 패치가 유일하게 둘 다 덮는다. 호출부가 명시한
``timeout``은 그대로 보존한다.
"""

from __future__ import annotations

import requests

_MARKER = "_krx_default_timeout"


def install_default_timeout(seconds: float = 10.0) -> None:
    """``requests.Session.request``에 기본 ``timeout``을 주입 (idempotent).

    이미 설치돼 있으면 무시 — 최초 호출 값이 유지되고 이중 wrap을 막는다.
    DataSource 생성자에서 호출하므로 여러 번 불려도 안전하다.
    """
    if getattr(requests.sessions.Session.request, _MARKER, None) is not None:
        return

    original = requests.sessions.Session.request

    def request(self, method, url, **kwargs):  # type: ignore[no-untyped-def]
        kwargs.setdefault("timeout", seconds)
        return original(self, method, url, **kwargs)

    setattr(request, _MARKER, seconds)
    requests.sessions.Session.request = request  # type: ignore[assignment]
