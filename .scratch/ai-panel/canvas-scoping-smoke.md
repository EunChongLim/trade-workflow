# 캔버스 스코프화 라이브 수용 검증 (스펙 2026-06-12 §7)

- 일시: 2026-06-12 05:35 KST (서버 기록상 2026-06-11 20:35 UTC)
- 대상: feat/canvas-scoping 백엔드 (uvicorn :8000, Task 1~15 반영 코드)
- 도구: `.scratch/ai-panel/canvas_scoping_smoke.py` (재실행 가능 — backend에서
  `uv run python ../.scratch/ai-panel/canvas_scoping_smoke.py`)
- 원본 이벤트: `.scratch/ai-panel/canvas_scoping_smoke_raw.json`
- 결과: **5/5 PASS** (1회차 통과, 수정 불요)

| # | 시나리오 | 결과 |
|---|---|---|
| ① | 런 바인딩+해석 | PASS |
| ② | 스레드 독립 | PASS |
| ③ | fallback 안내 | PASS |
| ④ | 턴 중단 | PASS |
| ⑤ | 미캐시 경고 API | PASS |

## ① 런 바인딩 + 해석 — PASS

`POST /pipeline/run?workspace=user/smoke-gc` (기존 user/smoke-gc spec, 005930·000660·373220
3종목 GC 전황식, reference_time 2024-03-29 주입) → 200, trade rows 12.
`run_history.jsonl` tail에 `workspace=user/smoke-gc, run_id=20260611T203512802587` 기록 확인.

이어 `/ws/chat` (context.workspace=user/smoke-gc) "방금 백테스트 결과 해석해줘":

- (a) **backtest_result_read 액션의 workspace = user/smoke-gc** ✅ — 방금 런과 동일 run_id:

  ```json
  {"kind":"backtest_result_read","workspace":"user/smoke-gc","at":"2026-06-11T20:35:12.802587+00:00","run_id":"20260611T203512802587"}
  ```

- (b) **해석문이 출처(캔버스+시각)를 첫 줄에 명시** ✅:

  > **[user/smoke-gc | 2026-06-11 20:35 실행]** … 자본 수익률 +0.62% / MDD −2.67% /
  > 승률 41.7% (5승 7패) / 손익비 1.52 / 거래 12건 …

## ② 스레드 독립 — PASS

`GET /chat/history?workspace=user/smoke-gc` (2건 — ①의 해석 턴) vs
`?workspace=draft` (4건 — ④의 중단 턴 partial + 인사 턴) — 상호 오염 없음:

- smoke-gc 스레드에 ①의 "방금 백테스트 결과 해석해줘" 있음 / draft의 "한 줄로만 인사해줘" 없음
- draft 스레드는 그 반대 — cross_contamination_absent=True
- 디스크도 키별 분리: `.cache/chat/{draft, user__smoke-gc, user__nonexistent-canvas, archive(legacy)}/`

## ③ fallback (기록 없는 캔버스) — PASS

context.workspace=user/nonexistent-canvas로 "백테스트 결과 알려줘":

- **backtest_result_read 액션 미발행** ✅ (read_actions=[])
- 응답이 "이 캔버스 기록 없음 + 전역 최신 안내" ✅:

  > **user/nonexistent-canvas**에 백테스트 기록이 없어요.
  > 가장 최근 백테스트는 다른 캔버스에 있어요:
  > - **캔버스**: `user/smoke-gc`
  > - **실행 시각**: 2026-06-11 20:35 (UTC)
  >
  > 이 결과를 대신 보여드릴까요?

## ④ 턴 중단 — PASS

draft에서 긴 작업(카탈로그 전체 상세 설명) 시작, 첫 이벤트(assistant_text
"먼저 카탈로그를 불러올게요!") 수신 직후 `{"type":"cancel"}` 송신:

- 이벤트 시퀀스: `assistant_text → cancelled` — cancel 송신 ~5초 내 `cancelled` 수신 ✅
- 다음 턴 "안녕! 한 줄로만 인사해줘." → 정상 `done` ("안녕하세요! 오늘 어떤 전략 작업을…") ✅

## ⑤ 미캐시 경고 API — PASS

`POST /pipeline/cache-coverage` — custom_tickers ["999999"], trade 백테스트 2020-01-01~2020-12-31:

```json
{"checkable":true,"total":1,"missing":1}
```

(프론트 confirm 모달은 vitest 코드 검증 완료 — API 레벨만 라이브 확인.)

## 관찰 (비차단)

- `read_backtest_result`의 `at`이 UTC isoformat이라 AI 해석문 표기도 UTC
  ("2026-06-11 20:35" — 로컬 KST로는 06-12 05:35). ③에선 AI가 "(UTC)"를 명시해
  정직하나, ① 헤드라인은 무표기 — 사용자가 "어제 실행?"으로 오인할 수 있는
  잔여 UX 종이긁힘. 후속 후보: 페이로드에 로컬 시각 병기.
