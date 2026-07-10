# 실행 이력 × Trade Monitor 통합 (자율 루프 헌장 2)

**✅ 2026-07-11 완료** — 이슈 01~03 resolved (커밋 60ef900·2bbe8be + 문서).
게이트: pytest 850·ruff·vitest 96·tsc·eslint 그린. **라이브 수용 대기** — 백엔드 재시작 후
📈 모달에서 (1) 백테스트 1회 → 이력 목록·상세 4탭(특히 플로우·노드 카운트) (2) 재실행 후
이전 런 재열람 (3) 라이브 카드 스트림 확인.

사용자 요구(2026-07-11): ① 이력 상세의 스펙 스냅샷이 텍스트 나열이라 이해 어려움 —
**노드 플로우로 시각화**. ② Trade Monitor의 거래·노드 카운트가 재실행 시 덮어쓰여짐 —
**런별로 이력에서 재열람** 가능하게. ③ 결론: **Trade Monitor와 실행 이력을 한 모달로 통합**.

정책은 헌장 1(.scratch/streamsets-ux/PRD.md)과 동일: 보수적 기본값+결정 로그 / TDD /
게이트(pytest·ruff·vitest·tsc -b --force·eslint) / master 직접 커밋 / 라이브 수용은 사용자 몫.

## 설계 골격 (조사 완료)

- **daily_node_counts는 현재 이벤트 전용**(progress sink → WS): PipelineResult에 없어
  과거 런 재열람 불가. → equity_curve 패턴(sim_adapter df 컬럼)으로 **결과에 승격**:
  report 지점(sim_adapter `_discover_to_watchlist` 등)에서 인스턴스 로그로 병행 누적 →
  trade 노드 df 컬럼 부착 → run_history가 curves처럼 summary로 lift. POST·WS 양 경로 커버
- **스펙 스냅샷에 edges 부재**: RunRecord.spec_nodes만 저장 → `spec_edges` 필드 추가
  (구 라인 `.get` 관용) → 플로우 렌더는 기존 `pipelineSpecToCanvas` 재사용(read-only 미니 캔버스)
- **라이브 뷰는 기존 메커니즘 유지**: partialTrades/dailyNodeCounts state +
  trade-monitor-state.ts IndexedDB 슬롯·소유권 가드 **무변경**(캔버스 스코프화 회귀 핀 보존).
  통합 모달에서 "진행 중/최신 라이브" 항목으로 노출

## 이슈

- 01 백엔드 영속: daily_node_counts 결과 승격 + spec_edges + 상세 API + LLM 투영 strip 확장
- 02 프론트 통합 모달: 이력 목록+라이브 항목, 상세 탭(메트릭/거래/노드카운트/플로우),
  헤더 버튼 통합, TradeMonitorModal 흡수
- 03 문서·정리: ADR 0010 개정 한 줄, CONTEXT 용어, 이슈 상태 마감
