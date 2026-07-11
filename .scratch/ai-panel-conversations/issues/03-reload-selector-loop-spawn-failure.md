# [AI 패널] "⚠️ Failed to start Claude Code: " — uvicorn --reload(Windows)에서 CLI 스폰 불가

Status: done
Category: bug

## Parent

사용자 스모크 보고 (2026-07-11): 재기동 후 AI 패널 턴에서 "⚠️ Failed to start Claude Code" 표시.

## 진단 (실측 재현으로 확정)

- 실패 메시지 전문: `Failed to start Claude Code: ` — **예외 내용이 빈 문자열** =
  `str(NotImplementedError())`.
- 원인 체인: README dev 명령 `uvicorn --reload`(Windows) → uvicorn `use_subprocess=True`
  (`config.py:363` — reload/workers>1) → **SelectorEventLoop** 선택(`loops/asyncio.py`)
  → asyncio 서브프로세스 미지원 → Agent SDK `anyio.open_process`가 NotImplementedError
  → `subprocess_cli.py:514` generic wrap.
- 재현 매트릭스 (격리 인스턴스, 동일 코드): `--reload` 없음=스폰 성공(인증 단계 도달) /
  `--reload`=위 에러. 사용자 :8000(--reload)에서 동일 에러 실측.

## 수리

`chat/agent.py` — **SDK 턴 전용 서브프로세스 가능 이벤트 루프 스레드** (`chat-sdk-loop`,
daemon, lazy 기동; win32=ProactorEventLoop 강제). `_run_turn`은 emit 콜백을 받아 전용
루프에서 실행되고, 이벤트는 `call_soon_threadsafe`로 메인 루프 queue에 배달.
취소/타임아웃은 `wrap_future` 취소 → `run_coroutine_threadsafe` 태스크 전파로 기존
배관 유지. 전 플랫폼 단일 경로 — 서버 루프 종류에 무의존.

회귀 가드: `test_sdk_runs_on_dedicated_subprocess_loop` (fake 클라가 chat-sdk-loop
스레드에서 기동함을 핀).

검증: `--reload` 격리 인스턴스에서 수리 후 스폰 성공(인증 단계 도달), 사용자
:8000은 --reload 자동 반영으로 즉시 스폰 성공 확인. 게이트 pytest 872·ruff 그린.

## 함께 드러난 별개 이슈 — CLI OAuth 만료 (사용자 액션 필요)

스폰 수리 후 401 `Invalid authentication credentials` — 백엔드 무관하게
`claude -p`가 머신 전역에서 401 (`~/.claude/.credentials.json` 마지막 갱신 6/28,
리프레시 실패 추정). **사용자가 터미널에서 `claude` 실행 후 `/login`으로 재로그인
필요.** 재로그인만 하면 AI 패널은 즉시 동작 (백엔드 재시작 불요 — --reload 반영 완료).
