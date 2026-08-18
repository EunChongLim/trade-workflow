"""FastAPI Depends 함수들 — 테스트에서 app.dependency_overrides로 mock."""

from fastapi import HTTPException, Request

from .data_sources import DataSource
from .settings import SettingsStore
from .workspaces import WorkspaceBroker, WorkspaceStore


def get_data_source(request: Request) -> DataSource:
    """앱 lifespan이 ``app.state.data_source``에 세팅한 단일 인스턴스를 반환."""
    return request.app.state.data_source


def get_settings(request: Request) -> SettingsStore:
    """lifespan이 ``app.state.settings``에 세팅한 단일 저장소를 반환."""
    return request.app.state.settings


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


def get_workspaces(request: Request) -> WorkspaceStore:
    """lifespan이 세팅한 ``app.state.workspaces`` 단일 저장소를 반환.

    Claude–Canvas 협업 워크스페이스 API ([ADR 0007]) 의존성.
    """
    return request.app.state.workspaces


def get_run_history(request: Request):
    """lifespan이 세팅한 RunHistory. AI 패널 read_backtest_result의 데이터원."""
    return getattr(request.app.state, "run_history", None)


def get_broker(request: Request) -> WorkspaceBroker:
    """lifespan이 세팅한 ``app.state.broker`` 워크스페이스 pub/sub broker.

    `/ws/workspaces` push 채널 의존성 ([ADR 0007] 결정 5번).
    """
    return request.app.state.broker


def get_chat_manager(request: Request):
    """lifespan이 세팅한 ChatSessionManager (ADR 0010). AI 패널 채팅 단일 세션.

    실어댑터 미구성(Task 10 이전)이면 None — 라우트에서 503 처리.
    """
    return getattr(request.app.state, "chat_manager", None)


def get_snapshots(request: Request):
    """lifespan이 세팅한 WorkspaceSnapshotStore — AI 쓰기 백업·되돌리기."""
    return getattr(request.app.state, "snapshots", None)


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
