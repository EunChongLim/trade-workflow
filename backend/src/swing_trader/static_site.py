"""프로덕션 단일 오리진 — 프론트 빌드 서빙 + ``/api`` 접두사 (이슈 17 A항).

## 두 모드가 같은 프론트 코드로 돌아야 한다

프론트는 REST를 ``/api/...``, WebSocket을 ``/ws/...`` **상대 경로**로 부른다.

- **개발 모드**: Vite dev 서버(:5173)가 ``/api`` 접두사를 떼고 :8000으로 프록시하고,
  ``/ws``는 그대로 프록시한다.
- **프로덕션 모드**: 백엔드(:8000) 하나가 프론트 빌드까지 서빙하므로 프록시가 없다.
  그래서 ``ApiPrefixMiddleware``가 **Vite 프록시의 rewrite와 똑같은 일**을 한다 —
  ``/api/nodes`` → ``/nodes``. 프론트는 한 줄도 달라지지 않는다.

## 정적 서빙은 왜 라우트인가 (``StaticFiles`` mount이 아니라)

``Mount`` 아래는 ``app.routes`` 순회로 열거되지 않는다. 이 저장소의 **전수 게이트
테스트**(tests/accounts/test_route_gate.py)는 "등록된 모든 라우트가 미인증에서
401"을 라우트 순회로 증명하는데, mount를 쓰면 그 순회에서 정적 경로가 통째로
사라져 "전수"가 거짓말이 된다. 그래서 평범한 ``APIRoute`` 하나로 서빙한다 —
열거되고, 게이트 예외가 테스트에 그대로 노출된다.

## 폴백 범위 — SPA 폴백이 백엔드 라우트를 절대 가로채지 않는 이유

폴백 핸들러는 catch-all(``/{spa_path:path}``)이지만 **라우터 등록 순서상 맨
마지막**이라 실재하는 백엔드 라우트가 항상 먼저 매칭된다. 그리고 인증 게이트
쪽에서는 그보다 강한 보장을 건다: 게이트의 정적 공개 예외는 **백엔드가 소유한
첫 경로 세그먼트를 런타임에 ``app.routes``에서 뽑아 제외**한다(accounts/gate.py
``backend_owned_segments``). 손으로 센 목록이 아니라 라우터의 실제 경로 공간이
근거이므로, 새 라우터가 늘어도 예외가 그쪽으로 새지 않는다.
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

# 프론트 빌드 산출물 위치. 기본은 저장소의 ``frontend/dist``를 **패키지 기준
# 절대경로**로 잡는다 — cwd 상대(`.cache/`와 달리)로 두면 백엔드를 어느
# 디렉토리에서 띄우느냐에 따라 화면이 사라진다.
FRONTEND_DIST_ENV = "SWING_TRADER_FRONTEND_DIST"
_REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DIST = _REPO_ROOT / "frontend" / "dist"

# 프론트 진입 문서. 없으면 "빌드부터 하세요" 안내를 낸다(빈 화면 금지).
INDEX_FILENAME = "index.html"

# Vite가 컨텐츠 해시를 파일명에 박는 디렉토리 — 영구 캐시 가능.
HASHED_ASSET_DIR = "assets"

BUILD_MISSING_DETAIL = (
    "프론트 빌드 산출물이 없습니다. `pnpm --dir frontend build` 후 다시 시도하거나, "
    "개발 모드(`.\\run.ps1`)로 Vite dev 서버를 사용하세요."
)

# ``/api`` 접두사 — Vite 프록시의 rewrite 규칙과 같은 문자열.
API_PREFIX = "/api"

# 접두사를 벗기기 **전의** 경로를 담는 scope 키. 벗기고 나면 흔적이 남지 않아
# "이 요청은 원래 API 호출이었다"를 폴백 핸들러에 전할 방법이 이것뿐이고,
# 404 메시지에 사용자가 실제로 친 경로를 그대로 돌려주는 데도 쓴다.
API_PREFIX_SCOPE_KEY = "swing_trader_api_original_path"


def frontend_dist() -> Path:
    """서빙할 빌드 디렉토리. ``SWING_TRADER_FRONTEND_DIST``로 덮어쓸 수 있다."""
    override = os.environ.get(FRONTEND_DIST_ENV, "").strip()
    return Path(override) if override else DEFAULT_DIST


def resolve_within(root: Path, relative: str) -> Path | None:
    """``root`` 안에 실재하는 파일이면 그 경로, 아니면 None.

    ``..``·심볼릭 링크·절대경로로 빌드 디렉토리 밖을 읽으려는 시도를 여기서
    끊는다 — 정적 서빙이 **파일 읽기 프리미티브**가 되지 않게 하는 유일한 방어선이다.
    """
    if not relative or relative.startswith("/") or "\\" in relative:
        return None
    try:
        root_resolved = root.resolve()
        candidate = (root / relative).resolve()
    except OSError:  # pragma: no cover - 경로 길이/권한 등 OS 경계
        return None
    if candidate == root_resolved or root_resolved not in candidate.parents:
        return None
    return candidate if candidate.is_file() else None


def _file_response(path: Path, *, immutable: bool) -> FileResponse:
    # 해시 파일명은 영구 캐시, index.html은 매번 재검증(배포 후 옛 셸 고정 방지).
    cache_control = (
        "public, max-age=31536000, immutable" if immutable else "no-cache"
    )
    return FileResponse(path, headers={"cache-control": cache_control})


def register_frontend_routes(app) -> None:
    """빌드된 프론트를 서빙하는 catch-all 라우트를 **맨 마지막에** 붙인다.

    ``app.state.serves_frontend = True``를 세우는 것이 중요하다 — 인증 게이트의
    정적 공개 예외는 이 플래그가 선 앱에서만 작동한다. 테스트용 소형 app이나
    라우터 격리 app에는 예외가 아예 존재하지 않는다(예외 범위를 배선 지점에
    묶어 두는 것).
    """
    router = APIRouter()

    @router.api_route(
        "/{spa_path:path}", methods=["GET", "HEAD"], include_in_schema=False
    )
    def serve_frontend(request: Request, spa_path: str = "") -> Response:
        # 없는 API 경로에 HTML을 돌려주지 않는다 (이슈 17 리뷰 N-1).
        #
        # ``/api/oops``는 접두사가 벗겨진 뒤 어느 백엔드 라우트에도 매칭되지 않아
        # 이 폴백까지 온다. 그때 SPA 셸(200 text/html)을 주면 프론트의
        # ``res.json()``이 파싱 에러로 터지고, 원인이 "오타난 엔드포인트"가 아니라
        # "서버가 이상하다"로 보인다. **데이터 경로였던 요청은 데이터 형식으로** 답한다.
        #
        # 판정 근거가 ``spa_path``가 아니라 scope 표식인 이유: 접두사는 게이트보다
        # 바깥에서 이미 벗겨져 여기 도달할 땐 ``/api``가 남아 있지 않다.
        # (``/api/api/x``처럼 겹쳐 쓴 경우만 문자열로도 남으므로 둘 다 본다.)
        bare_prefix = API_PREFIX.lstrip("/")
        original = request.scope.get(API_PREFIX_SCOPE_KEY)
        if original or spa_path == bare_prefix or spa_path.startswith(bare_prefix + "/"):
            asked = original or f"/{spa_path}"
            return JSONResponse(
                status_code=404,
                content={
                    "detail": f"그런 API 경로가 없습니다: {asked}",
                    "code": "not_found",
                },
            )
        dist = frontend_dist()
        asset = resolve_within(dist, spa_path)
        if asset is not None:
            immutable = spa_path.startswith(HASHED_ASSET_DIR + "/")
            return _file_response(asset, immutable=immutable)
        index = dist / INDEX_FILENAME
        if index.is_file():
            # SPA 폴백 — 알 수 없는 경로는 셸을 돌려준다. 백엔드 라우트는
            # 여기까지 오지 않는다(등록 순서 + 게이트의 세그먼트 제외).
            return _file_response(index, immutable=False)
        return JSONResponse(
            status_code=404,
            content={"detail": BUILD_MISSING_DETAIL, "code": "frontend_not_built"},
        )

    app.include_router(router)
    app.state.serves_frontend = True


class ApiPrefixMiddleware:
    """``/api`` 접두사를 벗겨 Vite 프록시와 같은 경로를 백엔드에 넘긴다.

    **인증 게이트보다 바깥**에 있어야 한다. 게이트는 정규화된 경로로 화이트리스트와
    소유자 전용을 판정하는데, ``/api/auth/users``처럼 접두사가 붙은 채로 들어오면
    어느 목록에도 매칭되지 않는다 — 인증은 fail-closed라 401이 나지만 **인가는
    fail-open**이 된다(이슈 13 리뷰가 root_path에서 실제로 겪은 사고와 같은 형태).
    벗기고 나서 게이트를 태우면 두 모드가 같은 판정을 받는다.

    ``root_path``(서브패스 배포)를 보존한다: ``/app/api/nodes`` → ``/app/nodes``.
    한 번만 벗긴다 — ``/api/api/x``는 ``/api/x``가 되어 그대로 401이다.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket"):
            path = scope.get("path", "")
            root = scope.get("root_path", "") or ""
            body = path[len(root):] if root and path.startswith(root) else path
            if body == API_PREFIX or body.startswith(API_PREFIX + "/"):
                rest = body[len(API_PREFIX):] or "/"
                scope = dict(scope)
                scope["path"] = root + rest
                scope[API_PREFIX_SCOPE_KEY] = body
                # raw_path는 바이트 원문 — 남겨 두면 일부 미들웨어가 옛 경로를
                # 다시 읽는다. 재작성한 경로와 어긋나지 않도록 함께 지운다.
                scope.pop("raw_path", None)
        await self.app(scope, receive, send)
