# 01 — 백엔드: 일별 노드 카운트 결과 승격 + spec_edges

Status: resolved — 게이트 그린 (2026-07-11 루프2 이터레이션 1, 커밋 60ef900)

## 작업 항목

- [x] sim_adapter: `_daily_counts_log` per-run 누적(report 지점 병행) → `_build_trades_df`
      `daily_counts` 파라미터 → trade 행 `daily_node_counts` 컬럼 (equity_curve 패턴).
      이벤트(라이브)와 결과(재열람)에 같은 payload — POST·WS 양 경로 커버
- [x] run_history: summary에 `daily_node_counts` lift + 행 strip, `spec_edges` 저장
      (target_port 등 dump 부가 필드 보존), 구 스키마 라인 `.get` 관용
- [x] 상세 API에 `spec_edges`·(summary 경유) `daily_node_counts` 노출
- [x] LLM 투영(_project_summary_for_llm)에서 daily_node_counts strip

## Decision log

- **이벤트→결과 승격 방식 = 병행 누적** (WS 핸들러 수집 아님): POST 경로도 커버되고
  record() 시그니처 무변경. 이벤트는 전송, 결과는 저장 — 관심사 분리 유지
- **spec_edges는 dump 그대로** (target_port 포함): 도메인 정보 보존, 프론트 렌더는
  source/target만 소비

## Comments
