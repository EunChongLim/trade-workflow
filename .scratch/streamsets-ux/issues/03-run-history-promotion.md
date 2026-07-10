# 03 — 실행 이력 승격: 이력 = 사용자 1급 객체

Status: ready-for-agent

중재 7번 영역 채택안. 현행 RunHistory는 AI만 읽는 구조(read_backtest_result 단독 소비)라
"판단 근거는 사용자가 직접 눈으로" 원칙과 충돌 — 'LLM 컨텍스트 보호'라는 소비자 사정이
저장 스키마에 박힌 것(50건 절단·curve strip)이 뿌리 문제. 절단을 read-time 투영으로 이동.

## 작업 항목

- [ ] `run_history.py` RunRecord에 스펙 스냅샷(노드별 type·파라미터) 추가 — `record()` 시 직렬화.
      구 스키마 JSONL 라인은 `.get` 기본값 관용 (기동 실패 금지, 테스트 필수)
- [ ] 저장 스키마 확장: 거래 50건 절단 해제(전량), equity_curve·capital_curve 보존.
      ohlcv·중간 node_results는 계속 제외. LLM용 절단·strip은 `chat/tools.py` `read_backtest_result`
      응답 조립부로 이동 — **응답 크기 상한 회귀 테스트 동반 이동** (ADR 0010 컨텍스트 보호 회귀 방지)
- [ ] `GET /api/run-history?workspace=` 엔드포인트 (목록 반환 메서드 신규 — `latest_for`는 단건이라 부족)
- [ ] 프론트 최소 이력 UI: 현재 캔버스 키의 런 목록(시각·수익률·MDD·거래수 요약 행), 클릭 시
      BacktestMetricsView 재사용 + '과거 런 열람 중' 배지. App.tsx runResult 슬롯 구조 유지(라이브/열람 모드 구분만)
- [ ] ring maxlen 하향(50→30) 검토 — 레코드 비대화(거래 전량+curve) 대응

## 제약 (중재 판정)

- 2런 나란히 비교 뷰는 이 이슈 스코프 밖 (백로그 — 이슈 05에서 기안만)
- JSONL 스키마 seam 변경 → 라이브 검증은 "재시작 후 과거 런 재열람" 정확한 경로에서
  (cache 무효화 교훈: fake 테스트는 seam을 못 잡음)

## Decision log

(루프가 채운다)

## Comments
