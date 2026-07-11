# 02 — 프론트: 실행 이력 × Trade Monitor 통합 모달

Status: resolved — 게이트 그린, 라이브 수용 대기 (2026-07-11 루프2 이터레이션 2)

## 작업 항목

- [x] RunHistoryModal 통합: 목록(라이브 카드+이력 테이블) / 라이브 뷰(거래·노드카운트 탭) /
      과거 런 뷰(메트릭·거래 전량·노드카운트·**플로우** 탭)
- [x] 플로우 탭: spec_nodes+spec_edges → `pipelineSpecToCanvas` 재사용 → read-only ReactFlow
      미니 캔버스 (CanvasNode 동일 비주얼) + "실행 시점 스펙 — 현재 캔버스와 다를 수 있음" 주석
- [x] TradeMonitorModal.tsx → 표 컴포넌트 모듈(TradesTable·CountsTable export, 모달 껍데기 제거)
- [x] CountsTable 시그니처 일반화: entries 직접 + 토폴로지 주입 — 라이브=현재 캔버스,
      과거 런=스펙 스냅샷 합성 (캔버스가 바뀌어도 그 런의 구조로 표시)
- [x] 과거 거래 테이블: 동적 컬럼(tradeTableColumns, 중첩 구조 제외 — TDD) + CSV
- [x] App: 헤더 📈 단일 버튼("실행 이력 · 모니터"), 🕘 제거, 상태 1개로 통합

## Decision log

- **파일명 TradeMonitorModal.tsx 유지** (표 모듈로 역할 변경): rename churn 회피, 헤더 주석으로 명시
- **trade-monitor-state.ts 완전 무변경**: 라이브 슬롯·소유권 가드·IndexedDB 영속은 캔버스
  스코프화 검증 자산 — 통합은 표면(모달)만
- **flattenPartialTrades는 run-detail.ts로**: react-refresh/only-export-components 규칙
  (컴포넌트 파일은 컴포넌트만 export)
- **라이브 카운트 탭 '첫 Trade만' 가정 유지** (Phase 2 단일 활성 스펙) — 호출부로 이동만
- **과거 런 노드 카운트 empty state**: 기능 추가 이전 런은 "기록 없음" 안내 (오해 방지)

## Comments

- 2026-07-11 라이브 수용 피드백: 라이브 모니터 OK / 이력 상세의 거래·노드 카운트 빈 화면.
  JSONL 검사로 진단 — 거래 빈 것은 정상(해당 런 trade_count=0), **노드 카운트 빈 것은 버그**:
  거래 0건 런은 trade 결과 행이 없어 행-lift(metrics·curve·daily counts)가 전부 유실
  (`_build_trades_df`의 `not trades` 조기 반환). 수정: WS 핸들러가 node_progress 이벤트에서
  일별 카운트를 누적해 `record(daily_node_counts=...)` 폴백으로 전달 — 행에 있으면 행이 우선.
  POST 경로(진행 이벤트 없음)의 0건 런은 여전히 미커버(외부/개발용이라 수용).
  메트릭 탭 0건 안내 문구 추가("funnel로 원인 확인").
