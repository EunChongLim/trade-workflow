# Handoff — 협력적 취소(중지) 개선 진입 (미착수)

**작성일**: 2026-05-16
**다음 세션 작업**: "중지" 버튼이 대량 종목 fetch 중 안 먹는 문제 개선 — **아직 코드 미착수**. 디자인 묶음 질문부터 다시.

## 다음 세션 첫 행동

새 작업 단위 — `AskUserQuestion` 묶음(아래 3개) 확인 후 `/tdd`로 구현 (정착 패턴).
이번 세션에서 묶음 질문을 띄우려다 AskUserQuestion 도구가 반복 실패해 사용자가
중단함. **코드는 한 줄도 안 바뀜** (작업 트리 clean, 미착수).

### 문제 (정확한 원인)

전체시장→거래량급증처럼 수천 종목 OHLCV를 받는 동안 "중지"를 눌러도 30초+
반영 안 됨. 필터/스코어 노드는 `context.data_source.get_ohlcv(all_tickers,…)`를
단일 호출하고, 그 안 `PyKrxDataSource.get_ohlcv`/`get_investor_net_buy`
(`backend/src/swing_trader/data_sources/pykrx.py`)의 `for i, ticker in
enumerate(tickers, 1):` 종목 루프에 cancel 체크가 없어 루프가 끝날 때까지
블로킹. 백테스트 메타 노드와 candle_chart/stock_detail_card 노드는 자체
`context.check_cancelled`가 있지만 **일반 노드가 부르는 ds 종목 루프엔 없음**.

**중요**: 직전 커밋 `642294b`에서 그 동일 루프에 이미 `report_progress(i,
total)`를 매 종목 호출하도록 넣어둠 → 같은 자리에 cancel 체크 추가 비용이
매우 낮음 (새 호출부 불필요).

### 코드 사실관계 (이미 확인함)

- `nodes/progress.py`: 스레드-로컬 `_ProgressSink`. `tick()`은 emit을 시간
  스로틀(0.4s, 첫/끝 항상). `report_progress(done,total)`가 sink.tick 호출.
  현재 stdlib만 import. `PipelineCancelledError`는 `nodes/errors.py`(leaf,
  순환 없음)에서 import 가능.
- `Pipeline._execute_node`(`nodes/pipeline.py`)가 노드 실행 워커 스레드에
  `set_sink(nid, emit)` 바인딩(prev 복원). 이 메서드는 `context`(=
  `ExecutionContext`, `cancel_event` 보유)를 인자로 가짐 → set_sink에
  cancel_event 같이 넘기기 쉬움.
- `PipelineCancelledError` 전파 경로 정상: _execute_node `except
  PipelineCancelledError` → emit `{"type":"cancelled","node_id"}` + 재raise
  → (단일노드 인라인) 그대로 / (동시 레벨) futures errors 수집 후 대표
  재raise → `api/pipeline.py` run_in_thread가 cancelled 이벤트로 매핑 →
  프론트 이미 cancelled 처리. **즉 ds 루프에서 PipelineCancelledError만
  raise하면 끝단까지 cancelled로 정상 흐름.**
- PyKrx는 종목별로 `self._ohlcv_cache[key]=…` 즉시 캐시 → 중간 raise해도
  부분 fetch분은 캐시에 남아 다음 실행 재사용(프롬프트 합의: 무방).

## 묶음 질문 3개 + 권장 답 (다음 세션이 그대로 물으면 됨)

**Q1 — cancel 채널 메커니즘?**
- (A, 권장) 기존 progress sink 확장: `_ProgressSink`에 `cancel_event` 실고
  `tick()` 맨 앞에서 (스로틀 무관, 매 호출) set이면 `PipelineCancelledError`
  raise. `report_progress`가 이미 매 종목 호출되므로 **새 호출부 0**.
  `set_sink(nid, emit, cancel_event=context.cancel_event)`.
- (B) 별도 `raise_if_cancelled()` 스레드-로컬 헬퍼를 루프가 추가로 호출.
- (C) DataSource 시그니처에 cancel_event 추가 — 인터페이스 침습, 비권장.

**Q2 — cancel 체크 빈도?**
- (A, 권장) 매 종목 (`event.is_set()`는 극히 저렴, 가장 반응 빠름).
- (B) 매 N종목(예 25) — 미세 최적화, 반응 지연.

**Q3 — 자체 `context.check_cancelled` 가진 기존 노드(candle_chart,
stock_detail_card, backtest)는?**
- (A, 권장) 그대로 둠 — 이미 동작·테스트 green, 최소 변경.
- (B) 새 채널로 통일 — 일관되나 스코프 확대·회귀 위험.

## 구현 스케치 (TDD, 권장안 A/A/A 가정)

1. `progress.py`: `from .errors import PipelineCancelledError`. `_ProgressSink`
   에 `cancel_event` 인자 추가, `tick()` 첫 줄 `if self._cancel_event and
   self._cancel_event.is_set(): raise PipelineCancelledError(...)` (스로틀
   분기보다 위). `set_sink(..., cancel_event=None, **kw)`.
2. `pipeline._execute_node`: `set_sink(nid, emit,
   cancel_event=context.cancel_event)` (현재 `set_sink(nid, emit)`).
3. 테스트(신규):
   - `test_progress.py`: sink에 set된 cancel_event면 `report_progress`/
     `tick`이 `PipelineCancelledError` raise (스로틀과 무관 매번).
   - `test_pykrx.py`: 종목 루프 중 cancel_event set → 부분 진행 후
     `PipelineCancelledError`(또는 DataSourceError로 안 감싸이는지 확인 —
     pykrx는 `except Exception → DataSourceError`로 감쌀 위험! **주의**:
     get_ohlcv의 `try/except Exception`이 PipelineCancelledError까지
     DataSourceError로 감싸면 cancelled 흐름이 깨짐 → report_progress를
     try 밖(루프 상단, fetch 전)에서 호출하거나 except에서
     PipelineCancelledError는 재raise하도록 설계할 것).
   - `test_pipeline.py`: 동시 레벨/단일 노드에서 ds 루프 cancel → run이
     `PipelineCancelledError`, cancelled 이벤트 발행, 기존 cancel 테스트 회귀 X.
4. 프론트 변경 거의 없음(cancelled 이미 처리). 라이브 gstack: 전체시장→
   거래량급증 실행 중 중지 수 초 내 반영 확인.
5. 백엔드 pytest/ruff(현재 **353 통과**) 유지, 프론트 `cd frontend && npx
   tsc -b --force`/eslint(변경 파일).

**핵심 함정**: `PyKrxDataSource.get_ohlcv`의 `except Exception as e: raise
DataSourceError(...)`가 종목 fetch를 감쌈. cancel 체크를 fetch try 블록
**바깥**(루프 상단, `report_progress` 자리)에서 하면 PipelineCancelledError가
DataSourceError로 안 감싸여 안전. 현재 `report_progress`는 get_ohlcv에선
캐시 처리 후(try 밖), get_investor_net_buy에선 루프 상단(try 밖)이라 위치
양호 — 그 자리에서 raise되게 하면 됨.

## 이번 세션 전체 요약 (전부 커밋 완료, master, 미push)

```
642294b feat(progress): per-ticker node progress (몇/몇 종목)      ← 직전
2b4a4e7 feat(pipeline): mid-run node results + level concurrency
b2d48dc feat(backtest): capital model — ₩ P&L/cost/daily MTM
1d5a585 feat(backtest): date-picker + Korean param descriptions
a034e6c fix(backtest): equity_curve per-date agg + error boundary
0355d4d fix(api): date-safe JSON on pipeline WebSocket
545094b feat(library): node info modal (?)
149e8c0 feat(nodes): TelegramNotify — Phase 1 완성
```
- **Phase 1 완성**(작업 단위 3·4·5 + 노드 모달) → 직접 gstack UI 테스트로
  버그 2개(WS date 직렬화 / equity chart 크래시+에러바운더리) 발견·수정 →
  백테스트 실전화(날짜픽커·한글 desc·**자본금 모델**) → 워크플로우 실행
  개선(**실행 중 노드 결과 보기** + **레벨 병렬 실행** + 캐시 잠금) →
  **종목 단위 진행 표시**(642294b).
- 백엔드 **353 테스트 통과**, ruff·tsc green. eslint 잔여 1건은 기존 부채
  (`BacktestMetricsView.tsx` react-refresh, 무관·추적 게이트 아님).
- 모든 변경: 설계 합의(묶음 질문/grill-me) → TDD → 실 KRX 라이브 검증.

## 환경/상태 메모

- 작업 트리 clean (미추적 `.claude/`만). 브랜치 master, **원격/푸시 없음**(전부 로컬).
- dev 서버 가동 중이었음: 백엔드 uvicorn :8000(코드 바뀌면 재시작 필요 —
  `--reload` 아님), 프론트 Vite :5174(HMR). 새 세션에선 떠 있는지 확인 후
  필요시 재기동: `cd backend && .venv/Scripts/python.exe -m uvicorn
  swing_trader.main:app --port 8000 --host 127.0.0.1` / `cd frontend &&
  npm run dev`.
- gstack 라이브 검증 시 KRX 회원 인증은 `backend/.env`(KRX_ID/KRX_PW)로
  이미 동작. 전체시장 cold fetch는 매우 느림(스로틀) — 중지 검증 시
  적당히 sample 후 reload로 정리.
- tsc 게이트는 `npx tsc -b --force`로 검증(증분 캐시 stale 주의 — reference 메모리).

## 분리된 후속 (이미 spawn_task 칩으로도 띄움)

- 본 작업 = 그 칩의 내용. 칩 프롬프트와 이 문서가 동일 스펙.
- eslint 부채(`hasBacktestMetrics`/`hasStockDetailCard` 등 판별 함수 별
  파일 분리) — 무관, 별도.
- Phase 2(Trade/KIS 실거래) — 별도 계획 필요, 본 작업과 무관.
