"""FastAPI Depends 함수들 — 테스트에서 app.dependency_overrides로 mock."""

from fastapi import HTTPException, Request

from .data_sources import DataSource
from .settings import SettingsStore
from .workspaces import WorkspaceBroker, WorkspaceStore


def get_data_source(request: Request) -> DataSource:
    """앱 lifespan이 ``app.state.data_source``에 세팅한 단일 인스턴스를 반환."""
    return request.app.state.data_source


def get_settings(request: Request) -> SettingsStore:
    """**전역** 설정 저장소 — 공유 자원 정책 + 거래 평면 (이슈 14 C항).

    여기 남는 키: ``max_inflight``(KIS 동시 in-flight 캡 — 멤버가 바꾸면 남의
    실행에 영향을 준다), 자동매매 활성 스펙/중지 플래그(소유자 전용, 이슈 15).
    개인 취향 키는 ``get_user_settings``로 갈렸다.
    """
    return request.app.state.settings


def get_user_settings(request: Request) -> SettingsStore:
    """**개인** 설정 저장소 — 자기 실행에만 영향을 주는 키 (chat_model 등)."""
    return get_user_stores(request).settings


def get_kis_client(request: Request):
    """lifespan이 ``app.state.kis_client``에 세팅한 공유 KisClient를 반환.

    설정 PUT이 동시 in-flight 캡을 라이브 적용할 대상 (ADR 0004 "추가").
    """
    return request.app.state.kis_client


def get_trade_client(request: Request):
    """lifespan이 세팅한 모의 주문 클라이언트(또는 None). Phase 2
    TradeNode 실테스트가 ExecutionContext로 받는다 (ADR 0005/0006).
    KIS_TRADE_* 미설정이면 None — 실테스트 시 명확한 안내 에러.
    """
    return getattr(request.app.state, "trade_client", None)


def get_ledger(request: Request):
    """lifespan이 세팅한 로컬 원장(PaperLedger). Phase 2 TradeNode
    실테스트 멱등·자가치유가 ExecutionContext로 받는다 (ADR 0005 개정
    S3). trade_client와 대칭 — 로컬 SQLite라 항상 가용.
    """
    return getattr(request.app.state, "ledger", None)


def get_disclosure_source(request: Request):
    """lifespan이 세팅한 DART 공시 소스(또는 None). ⑥ IssueScoreNode가
    ExecutionContext로 받는다 (ADR 0009). DART_API_KEY 없으면 호출 시 에러.
    """
    return getattr(request.app.state, "disclosure_source", None)


def get_issue_judge(request: Request):
    """lifespan이 세팅한 LLM 판단 어댑터(또는 None). ⑥ IssueScoreNode가
    ExecutionContext로 받는다 (ADR 0009). claude -p OAuth 재사용 — 키 불요.
    """
    return getattr(request.app.state, "issue_judge", None)


def get_news_source(request: Request):
    """lifespan이 세팅한 Naver 뉴스 어댑터(또는 None). 6b NewsScoreNode가
    ExecutionContext로 받는다. NAVER_* 키 없으면 호출 시 에러.
    """
    return getattr(request.app.state, "news_source", None)


def get_news_judge(request: Request):
    """lifespan이 세팅한 뉴스 LLM 판단 어댑터(또는 None). claude -p OAuth — 키 불요."""
    return getattr(request.app.state, "news_judge", None)


def get_workspaces(request: Request) -> WorkspaceStore:
    """**현재 사용자의** 워크스페이스 저장소 ([ADR 0007], 이슈 14 A항).

    이슈 14 전에는 ``app.state.workspaces`` 전역 1벌이었다. 이제 경로만
    ``.cache/users/<user_id>/workspaces``로 갈린다 — 생성자는 그대로다.
    """
    return get_user_stores(request).workspaces


def get_run_history(request: Request):
    """현재 사용자의 RunHistory. AI 패널 read_backtest_result의 데이터원."""
    return get_user_stores(request).run_history


def get_active_runs(request: Request):
    """현재 사용자의 ActiveRunRegistry (Task C1).

    run_backtest가 배경 스레드로 넘긴 백테스트의 진행·종료 상태 — GET
    ``/runs/active``가 읽고, POST ``/runs/active/cancel``이 취소 신호를 보낸다.
    채팅 ⏹는 배경 스레드에 닿지 못하므로(턴 밖이라 asyncio 취소가 안 먹는다)
    이 레지스트리를 거치는 REST가 취소의 유일한 경로다.
    """
    return get_user_stores(request).active_runs


def get_broker(request: Request) -> WorkspaceBroker:
    """현재 사용자의 워크스페이스 pub/sub broker ([ADR 0007] 결정 5번).

    broker가 사용자별이라 ``/ws/workspaces`` 구독자는 **자기 upsert만** 받는다.
    """
    return get_user_stores(request).broker


def get_chat_manager(request: Request):
    """현재 사용자의 ChatSessionManager (ADR 0010) — 대화·SDK 세션·턴 락 전부 개인.

    어댑터 조립 실패(SDK 미설치 등)면 None — 라우트에서 503 처리.
    """
    return get_user_stores(request).chat_manager


def get_snapshots(request: Request):
    """현재 사용자의 WorkspaceSnapshotStore — AI 쓰기 백업·되돌리기."""
    return get_user_stores(request).snapshots


def get_claude_auth(request: Request):
    """lifespan이 세팅한 ClaudeAuthService — 앱 내 Claude 연결 (이슈 04)."""
    return getattr(request.app.state, "claude_auth", None)


# ── 인증 (이슈 13) ──
# 강제는 앱 레벨 게이트(accounts/gate.py)가 한다. 여기 있는 건 "게이트가 이미
# 통과시킨 요청에서 사용자를 꺼내 쓰는" 읽기 창구다 — 이슈 14·15가 이 위에 올라간다.


def get_accounts(request: Request):
    """모듈 import 시점에 조립된 ``app.state.accounts`` (AccountService).

    lifespan이 아니라 import 시점에 만드는 이유는 main.py 주석 참조 —
    lifespan 없이 TestClient를 쓰는 기존 테스트에서도 게이트가 살아 있어야 한다.
    """
    return request.app.state.accounts


def get_current_user(request: Request):
    """게이트가 ``scope``에 심어 둔 현재 사용자(PublicUser).

    게이트를 통과한 라우트에서만 호출된다 — 없으면 배선 사고이므로 401.
    """
    from .accounts.gate import SCOPE_USER_KEY

    user = request.scope.get(SCOPE_USER_KEY)
    if user is None:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")
    return user


def require_owner(request: Request):
    """소유자 전용 라우트용. 게이트의 경로 규칙과 이중 — 라우트가 옮겨져도 남는다."""
    user = get_current_user(request)
    if user.role != "owner":
        raise HTTPException(status_code=403, detail="소유자 계정만 사용할 수 있는 기능입니다.")
    return user


def current_user_of(websocket) -> object | None:
    """WS 핸들러에서 현재 사용자를 꺼낸다(게이트가 이미 미인증을 끊는다)."""
    from .accounts.gate import SCOPE_USER_KEY

    return websocket.scope.get(SCOPE_USER_KEY)


# ── 사용자별 저장소 해석 (이슈 14 A항) ──
# 요청 → 사용자 → 그 사용자의 저장소 묶음. **모든 분석 평면 DI가 이 한 층을
# 거친다** — 라우트 시그니처는 그대로 두고 해석만 여기서 갈리게 하는 것이 요점.


def get_user_store_registry(request: Request):
    """import 시점에 조립된 ``app.state.user_stores`` (UserStoreRegistry)."""
    registry = getattr(request.app.state, "user_stores", None)
    if registry is None:  # pragma: no cover - 배선 사고 방어
        raise HTTPException(status_code=503, detail="사용자 저장소가 배선되지 않았습니다.")
    return registry


def get_user_stores(request: Request):
    """현재 사용자의 저장소 묶음(UserStores). 인증이 없으면 401."""
    user = get_current_user(request)
    return get_user_store_registry(request).for_user(
        user.id, is_owner=user.role == "owner"
    )


def user_stores_of(websocket):
    """WS 판(``/ws/chat``·``/ws/workspaces``·``/ws/pipeline/run``)의 같은 해석.

    HTTP와 같은 레지스트리를 타므로 **같은 인스턴스**가 나온다 — 락이 갈리지 않는다.
    게이트가 미인증을 이미 끊으므로 여기 도달하면 사용자는 반드시 있다.
    """
    user = current_user_of(websocket)
    registry = getattr(websocket.app.state, "user_stores", None)
    if user is None or registry is None:
        return None
    return registry.for_user(user.id, is_owner=getattr(user, "role", None) == "owner")
