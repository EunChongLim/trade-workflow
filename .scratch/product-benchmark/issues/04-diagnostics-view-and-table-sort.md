# 04 — diagnostics 전용 뷰 + 결과/이력 표 정렬

Status: ready-for-agent
크기: M · 라운드 2 · 선행: 없음 · **백엔드 변경 0건 (계산은 이미 다 되어 있다)**

## 문제

두 심의위원이 독립적으로 같은 결론을 냈다: **재고를 안 팔면서 신규 발주를 하고 있다.**

- `_compute_diagnostics` / `_summarize_funnel`(`sim_adapter.py:1173-1236`)이
  청산사유 분포·손익비·퍼널·분기별 집계를 **이미 전부 산출**한다.
- 그런데 `frontend/src/ResultPanel.tsx:13-19`의 `HIDDEN_TABLE_COLUMNS`에 `diagnostics`가 없어서
  **표 셀에 원시 JSON 문자열로 그대로 흘러나온다**(`ResultPanel.tsx:199-206`).
  실행이 끝나면 사용자가 반드시 도착하는 화면인데, 거기서 가장 먼저 눈에 띄는 게 깨진 JSON 덩어리다.
- "손절:익절 98:65 → 66:70"이 손절폭 진단의 결정적 증거였는데, 그 숫자를 보려면
  지금은 CSV를 받아 손으로 파싱하거나 AI 패널에 물어봐야 한다.
- 표 정렬이 **어디에도 없다**(`ResultPanel.tsx:162-197`, `RunHistoryModal.tsx:414-475`,
  `TradeMonitorModal.tsx:76-183`). 100종목 결과를 점수순으로 보려면 엑셀을 열어야 한다.

## 할 일

### A. `diagnostics` 원시 JSON 누출 차단

`HIDDEN_TABLE_COLUMNS`에 `diagnostics` 추가. (`daily_node_counts` 등 다른 nested 컬럼이
같은 문제를 갖고 있는지도 확인해 함께 처리)

### B. `DiagnosticsView` 신규 컴포넌트

`frontend/src/DiagnosticsView.tsx` + `.module.css`. `ResultPanel`이 결과에 `diagnostics`가
있으면 표 위에 마운트한다. 4블록, 각 `<details>` 접기(기본 펼침).

1. **퍼널** — `funnel`의 `discover_passes_total → watchlist_avg/max → timing_passes_total → entry_count`를
   좌→우 4단 가로 막대. **각 단계 전환율(%) 병기.** `slot_blocked_days`가 있으면
   "슬롯 부족으로 진입 못한 날 N일"을 별도 경고 줄로.
2. **청산 사유 분포** — `exit_breakdown`을 사유별 행(건수 막대 + 평균수익률).
   양수 파랑 / 음수 빨강(한국 관행: 상승 빨강이 아니라 **이 저장소의 기존 색 관례를 따를 것** —
   `StockDetailCardView`가 쓰는 방향을 확인해 일치시켜라).
   손절:익절 건수 비율을 헤더에 한 줄 요약.
3. **손익비 카드** — `payoff`의 `avg_win_pct` / `avg_loss_pct` / `payoff_ratio` + 승·패 건수.
4. **분기별 표** — `quarter_breakdown`을 분기 / 거래수 / 평균수익률 3열.

**신규 계산 금지.** 렌더만 한다. 필드가 없으면 그 블록을 조용히 생략하라(빈 화면 대신).

`diagnostics` 파싱·정규화는 `frontend/src/diagnostics.ts` 순수 함수로 분리하고 vitest로 고정.
(백엔드 스키마가 부분적으로만 존재하는 케이스 — 거래 0건, funnel 없음 — 를 반드시 커버)

### C. 표 정렬 훅

`frontend/src/table-sort.ts` — 순수 함수 + 훅. 3상태 토글(오름 → 내림 → 원래 순서).
숫자/문자/날짜 자동 판별, `null`/`undefined`/`NaN`은 **항상 뒤로**(정렬 방향 무관).

적용처 3곳:
- `ResultPanel` 결과 표
- `RunHistoryModal`의 거래 표·노드 카운트 표
- `TradeMonitorModal`의 표

헤더 셀 클릭 가능 + 현재 정렬 컬럼에 `▲`/`▼` 표시 + `aria-sort` 속성.

## 범위 밖 (하지 말 것)

- 새 지표 계산 (이슈 01·06 담당)
- 컬럼 표시/숨김 토글·컬럼 프리셋·페이지네이션·표 필터링
- 벤치마크·월별 히트맵 (이슈 01·06)

## 건드릴 파일

`frontend/src/ResultPanel.tsx`, 신규 `DiagnosticsView.tsx`/`.module.css`,
신규 `diagnostics.ts`, 신규 `table-sort.ts`, `RunHistoryModal.tsx`, `TradeMonitorModal.tsx`

**손대지 말 것**: `BacktestMetricsView.tsx`, `backtest-metrics.ts`, `backend/` 전체
(라운드 2의 다른 작업이 점유)
</content>
