# 03 — 실행 이력 승격: 이력 = 사용자 1급 객체

Status: resolved — 게이트 그린, 라이브 수용 대기 (2026-07-10 루프 이터레이션 3). ⚠️라이브 검증은 '백엔드 재시작 후 과거 런 재열람' 경로에서 (JSONL 스키마 seam)

중재 7번 영역 채택안. 현행 RunHistory는 AI만 읽는 구조(read_backtest_result 단독 소비)라
"판단 근거는 사용자가 직접 눈으로" 원칙과 충돌 — 'LLM 컨텍스트 보호'라는 소비자 사정이
저장 스키마에 박힌 것(50건 절단·curve strip)이 뿌리 문제. 절단을 read-time 투영으로 이동.

## 작업 항목

- [x] `run_history.py` RunRecord에 스펙 스냅샷(노드별 type·파라미터) 추가 — `record()` 시 직렬화.
      구 스키마 JSONL 라인은 `.get` 기본값 관용 (기동 실패 금지, 테스트 필수)
- [x] 저장 스키마 확장: 거래 50건 절단 해제(전량), equity_curve·capital_curve 보존.
      ohlcv·중간 node_results는 계속 제외. LLM용 절단·strip은 `chat/tools.py` `read_backtest_result`
      응답 조립부로 이동 — **응답 크기 상한 회귀 테스트 동반 이동** (ADR 0010 컨텍스트 보호 회귀 방지)
- [x] `GET /run-history?workspace=` + `GET /run-history/{run_id}` 엔드포인트 (목록 반환 메서드 신규 — `latest_for`는 단건이라 부족)
- [x] 프론트 최소 이력 UI (RunHistoryModal, 헤더 🕘): 현재 캔버스 키의 런 목록(시각·수익률·MDD·거래수 요약 행), 클릭 시
      BacktestMetricsView 재사용 + '과거 런 열람 중' 배지. App.tsx runResult 슬롯 구조 유지(라이브/열람 모드 구분만)
- [x] ring maxlen 50→30 (main.py 배선) — 레코드 비대화(거래 전량+curve) 대응

## 제약 (중재 판정)

- 2런 나란히 비교 뷰는 이 이슈 스코프 밖 (백로그 — 이슈 05에서 기안만)
- JSONL 스키마 seam 변경 → 라이브 검증은 "재시작 후 과거 런 재열람" 정확한 경로에서
  (cache 무효화 교훈: fake 테스트는 seam을 못 잡음)

## Decision log

- **과거 런 열람 = 모달 내 렌더**: RunHistoryModal이 BacktestMetricsView를 직접 재사용 —
  App runResult 슬롯(라이브 실행) 완전 무변경. 이슈가 허용한 '슬롯 구조 유지'보다 더 비침습
- **목록/상세 2단 API**: 목록은 메트릭 요약 4종만(가벼움), 전량(거래·curve·스펙 스냅샷)은
  run_id 단건 GET — 이력 30건×거래 전량을 목록에서 나르지 않음
- **read-time 투영에 `trades_truncated` 필드 추가**: AI가 절단 사실을 알고
  "전체는 이력 UI에서" 안내 가능
- **api.ts fetch 래퍼 vitest 미작성**: 기존 관례(api.ts 래퍼 무테스트, 백엔드 계약 테스트가 커버)
- **모달 fetch 패턴 = WorkspaceMenu cancelled-가드**: react-hooks/set-state-in-effect 린트 준수,
  로딩 플래그 없음(빈 상태 문구가 커버)

## Comments
