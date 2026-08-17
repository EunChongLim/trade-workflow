# swing-trader 현재 기능·UI 인벤토리

작성: 2026-08-17 · 조사 대상 커밋 `616b2e6` (master)
목적: "무엇이 있는가"를 빠짐없이 목록화 → 이후 "무엇이 없는가" 판단의 근거.
모든 근거는 `파일경로:줄번호` 로 표기. **코드 수정 없음(읽기 전용 조사)**.

---

## 0. 한 눈에 보는 구조

```
frontend(React 18 + TS + @xyflow/react 12 + lightweight-charts 5, Vite 8)
  └ 4열 CSS Grid: [노드 라이브러리 240px] [캔버스 1fr] [사이드바 360px] [AI 채팅 320px]
backend(FastAPI + pandas + APScheduler + claude-agent-sdk, uv)
  └ 라우터 7개(nodes/pipeline/settings/autotrade/workspaces/run-history/chat) + WS 3개
```

- 레이아웃 정의: `frontend/src/App.module.css:1-21` (`grid-template-areas`)
- 라우터 등록: `backend/src/swing_trader/main.py:147-153`
- 개발 서버: `package.json:6-8` (`pnpm dev` = uvicorn :8000 + vite :5173), 프록시 `frontend/vite.config.ts:15-27`

---

## 1. 프론트엔드 UI

### 1.1 화면 구조 (App.tsx)

| 영역 | grid-area | 구성 요소 | 근거 |
|---|---|---|---|
| 헤더 | `header` | 타이틀 `swing-trader`, 실행 진행률 바, 워크스페이스 드롭다운, "AI가 수정함" 배지, 🤖AI / 📡자동매매 / 📈실행이력 / ⚙설정 / ⇥정렬 버튼, 기준일 date input, 실행↔중지 버튼 | `App.tsx:910-1063` |
| 좌측 사이드 | `library` | "노드 라이브러리" 제목 + `LibraryPanel` | `App.tsx:1065-1068` |
| 중앙 | `canvas` | read-only 배너(claude/*), `PipelineCanvas`(React Flow) 또는 라이브러리 로드 실패 문구 | `App.tsx:1070-1112` |
| 우측 사이드 | `sidebar` | "파라미터"(`ParameterPanel`) + "결과"(진행률·에러 배너·`ResultPanel`) | `App.tsx:1131-1201` |
| 최우측 | `chatpanel` | `ChatPanel` (토글 가능, 기본 열림) | `App.tsx:604, 1203-1211` |
| 오버레이 | — | `SettingsModal`, `AutotradeModal`, `RunHistoryModal`, `WorkspaceToast`, (`NodeInfoModal`은 LibraryPanel 내부) | `App.tsx:889-909, 1114-1129` / `LibraryPanel.tsx:58` |

### 1.2 컴포넌트별 기능

| 컴포넌트 | 파일 | 기능 요약 |
|---|---|---|
| `LibraryPanel` | `LibraryPanel.tsx:21-61` | `GET /nodes` 로드 → 카테고리 6개(`source/filter/score/combine/output/meta`) 섹션으로 그룹핑, 카드 드래그(HTML5 DnD, MIME `application/x-swing-trader-node-type`), 카드 우상단 `?` 버튼 → `NodeInfoModal`. **검색·필터·즐겨찾기 없음.** `CATEGORY_ORDER`에 `liquidation` 누락 → **`liquidation_signal` 노드는 팔레트에 안 보임** (`LibraryPanel.tsx:19`, `types.ts:3-9`) |
| `NodeInfoModal` | `NodeInfoModal.tsx:75-177` | 노드 설명 + 카테고리 계약(입출력 invariant) + 파라미터 표(이름/타입/기본값/제약/설명). Esc 닫기 |
| `PipelineCanvas` | `PipelineCanvas.tsx:56-231` | React Flow 캔버스. 드롭으로 노드 추가, 엣지 연결(snap radius 70), `isValidConnection`으로 구조 위반 차단, Delete/Backspace 삭제, `Background`+`Controls`(줌인/줌아웃/fitView/잠금). `focusNode`/`fitView` imperative handle. **MiniMap 없음** (`PipelineCanvas.tsx:225-226`) |
| `CanvasNode` | `CanvasNode.tsx:18-58` | 노드 카드: 라벨/타입, 카테고리별 색, 좌우 Handle(source는 target 없음, output/meta는 source 없음), 상태 배지(running 스피너/done ✓/error ✗/cancelled —/skipped ⤼), 노란 경고 배지(`!` + tooltip), done 시 `N건` 통과 행 배지 |
| `ParameterPanel` | `ParameterPanel.tsx:26-131` | 선택 노드 파라미터 폼. JSON Schema 기반 자동 렌더(boolean/date/enum/int/number/array/dict/string), 필수 `*` 표시 + 미입력 강조, `group` 힌트 기반 접기 그룹(예: "백테스트 전용", "실험 전용")과 "설정됨 N / 필수 누락 N" 배지, 숫자 한글 단위 힌트(억/만), dict 행 추가·삭제 에디터, 삭제 버튼. read-only 시 `fieldset disabled` |
| `ResultPanel` | `ResultPanel.tsx:46-206` | 결과 표시. 선택 노드 있으면 그 노드 미리보기, 없으면 terminal 노드들. 📥 JSON 다운로드 버튼. `ohlcv` > `card` > `metrics` > 일반 표 우선순위 분기. 숨김 컬럼: `metrics/equity_curve/capital_curve/ohlcv/card` (**`diagnostics`는 숨김 목록에 없어 원시 JSON 문자열로 표에 노출**, `ResultPanel.tsx:13-19`) |
| `BacktestMetricsView` | `BacktestMetricsView.tsx:70-148` | 메트릭 카드 7개 + (initial_capital 설정 시) 자본 카드 5개 + Equity Curve 차트 + 자산(₩) 곡선 차트. lightweight-charts, 흰 배경 하드코딩(`:198-210`, `:258-266`) |
| `CandleChartView` | `CandleChartView.tsx:63-239` | 종목 셀렉터 + 캔들 + 거래량 히스토그램 + 이동평균선(ma_* 자동 감지) + 진입/청산 마커 |
| `StockDetailCardView` | `StockDetailCardView.tsx:1-147` | 종목 셀렉터 + 묶음(가격/기본/보조지표/수급) 카드, 등락 색상 |
| `ChatPanel` | `ChatPanel.tsx:41-481` | AI 조수 도킹 패널. 대화 다중화(드롭다운 선택/＋새 대화/🗑삭제), 캔버스별 스레드, WS `/ws/chat` 스트리밍, ⏹중단, 연결 끊김 배너+수동 재연결, 빠른 질문 2개(`ChatPanel.tsx:36-39`), 행동 카드(`workspace_written`→[열기]/[되돌리기], `issue_created`, `backtest_result_read`) |
| `RunHistoryModal` | `RunHistoryModal.tsx:61-391` | 실행 이력 · 모니터 통합 모달. 목록(시각/기준일/수익률/MDD/승률/거래 수) + 라이브 모니터 카드. 상세 탭 4개: 메트릭 / 거래(전량+CSV) / 노드 카운트(+CSV) / 플로우(당시 스펙 스냅샷 read-only ReactFlow). Esc 닫기 |
| `TradeMonitorModal` | `TradeMonitorModal.tsx:19-318` | (모달 껍데기는 위로 흡수됨) `TradesTable`·`CountsTable` 표 컴포넌트 제공. 노드 카운트는 위상정렬 level 기반 컬럼 배치 + CSV |
| `AutotradeModal` | `AutotradeModal.tsx:34-342` | 자동매매: 상태(가동중/중지됨/비활성, 마지막 처리 거래일), 활성 스펙 요약, 최근 주문 시도, 최근 체결(KIS), 모의 잔고(KIS), [현재 캔버스 활성화]/[비활성화]/[새로고침]. Esc 닫기 |
| `SettingsModal` | `SettingsModal.tsx:19-338` | 동시 in-flight 한도 K, AI 조수 모델 selectbox, AI 턴 타임아웃(초), Claude 연결(연결 확인/로그인 창/장기 토큰 발급 창/토큰 저장·삭제). Esc 닫기 |
| `WorkspaceMenu` | `WorkspaceMenu.tsx:31-154` | 헤더 드롭다운: "— 드래프트(저장 안 됨)" + `내 캔버스(user/*)` optgroup + `Claude 캔버스(claude/*)` optgroup, 💾 저장(prompt로 이름, 덮어쓰기 confirm) |
| `WorkspaceToast` | `WorkspaceToast.tsx` | 외부 워크스페이스 변경 알림 단일 슬롯 토스트([다시 로드]/[열기]) |
| `ResultErrorBoundary` | `ResultErrorBoundary.tsx:1-63` | 결과 렌더 크래시 시 캐시 비우고 배너 안내 (재크래시 루프 차단) |

### 1.3 사용자 인터랙션 전체 목록

| 분류 | 동작 | 근거 |
|---|---|---|
| 노드 추가 | 라이브러리 카드 → 캔버스 드래그&드롭 (드롭 지점 좌표로 배치) | `PipelineCanvas.tsx:137-163` |
| 노드 삭제 | 선택 후 `Delete`/`Backspace`, 또는 파라미터 패널 [삭제] 버튼 | `PipelineCanvas.tsx:218`, `ParameterPanel.tsx:52-61` |
| 노드 이동 | 드래그(readOnly면 비활성) | `PipelineCanvas.tsx:219` |
| 엣지 연결 | Handle 드래그(connectionRadius 70), 중복 엣지·자기루프·max_inputs 초과 즉시 거부 | `PipelineCanvas.tsx:215,222`, `validate.ts:43-59` |
| 노드 선택 | 클릭 → 우측 파라미터 패널 + 결과 미리보기. **단일 선택만 소비**(`params.nodes[0]`) | `PipelineCanvas.tsx:170-176` |
| 다중 선택 | React Flow 기본값에 의존(Shift+드래그 박스 선택, Ctrl/Cmd+클릭) — **명시 설정·전용 UI 없음**, 선택 결과는 첫 노드만 사용 | `PipelineCanvas.tsx:207-224` (관련 prop 미설정) |
| 자동 정렬 | 헤더 `⇥` 버튼 → confirm 1회 → grid 재배치 + fitView (**자동 아님, 명시 버튼**) | `App.tsx:376-388, 1016-1025` |
| 줌/팬/fitView | React Flow `Controls` 위젯 | `PipelineCanvas.tsx:226` |
| 실행 / 중지 | 헤더 [실행](검증 통과 시 WS 스트림) ↔ [중지](협력적 cancel) | `App.tsx:390-561, 1046-1061` |
| 미캐시 사전 경고 | 실행 직전 `POST /pipeline/cache-coverage` → 미캐시 N종목이면 confirm | `App.tsx:413-428` |
| 기준일 지정 | 헤더 date input(비우면 Live=오늘), ✕로 초기화 | `App.tsx:1026-1045` |
| 워크스페이스 | 드롭다운으로 불러오기(dirty confirm), 💾저장(이름 prompt), claude/* → [내 캔버스로 복제] | `WorkspaceMenu.tsx:58-101`, `App.tsx:608-665, 749-770` |
| 결과 내보내기 | 결과 패널 📥 JSON, 이력 거래 탭 📥 CSV, 노드 카운트 📥 CSV | `ResultPanel.tsx:132-141`, `RunHistoryModal.tsx:427-446`, `TradeMonitorModal.tsx:118-140` |
| AI 채팅 | 입력 후 Enter/전송, 빠른 질문 2개, ⏹중단, 대화 전환/생성/삭제, 행동카드 [열기]/[되돌리기] | `ChatPanel.tsx:219-339, 436-478` |
| 모달 닫기 | 배경 클릭 또는 `Esc` | `SettingsModal.tsx:32-39`, `AutotradeModal.tsx:68-75`, `NodeInfoModal.tsx:76-83`, `RunHistoryModal.tsx:100-107` |
| 실행 중 이탈 방지 | `beforeunload` 가드(실행 중에만) | `App.tsx:168-176` |

**키보드 단축키 전수** (grep `keydown|onKeyDown|ctrlKey|metaKey` 결과):
`Esc`(모달 4곳 닫기) · `Enter`(채팅 전송, Shift+Enter 제외) · `Delete`/`Backspace`(React Flow 노드 삭제) — **그 외 앱 전역 단축키 0개**. `Ctrl/Cmd` 조합 단축키 0개.

### 1.4 빈 상태 / 로딩 / 에러 UI

| 상황 | 처리 | 근거 |
|---|---|---|
| 결과 없음 | "아직 실행 결과가 없습니다. 노드를 연결하고 상단의 '실행'을 누르세요…" | `ResultPanel.tsx:55-62` |
| 통과 종목 0건 | "통과한 종목이 없습니다. 앞단 Filter 조건이 너무 엄격…어느 단계에서 0건이 되는지 확인" (진단 힌트형) | `ResultPanel.tsx:163-170` |
| 노드 미선택 | "노드를 선택하세요" / 파라미터 없는 노드 안내 | `ParameterPanel.tsx:35, 72` |
| 메타 전용 상류 skip | "이 노드는 백테스트 전용 입력입니다…(ADR 0001)" | `ResultPanel.tsx:75-82` |
| 실행 중 노드 미완 | "이 노드는 아직 실행 전/중입니다…" | `ResultPanel.tsx:85-89` |
| 라이브러리 로드 실패 | 캔버스 자리에 빨간 문구 / 패널 내 error 문구 | `App.tsx:1089-1092`, `LibraryPanel.tsx:32-34` |
| 실행 에러 | 우측 상단 dismissable `role="alert"` 배너(`<pre>` 다중 줄) + 문제 노드 자동 focus·선택 | `App.tsx:1171-1184, 507-511` |
| 렌더 크래시 | ErrorBoundary가 캐시 삭제 + 안내 배너 | `ResultErrorBoundary.tsx`, `App.tsx:565-571` |
| 로딩 | 모달들 "불러오는 중…" 텍스트, 헤더 진행률 바(노드 N/M 또는 백테스트 일자 N/M), 노드 카드 스피너, 채팅 "생각 중…" | `AutotradeModal.tsx:185`, `App.tsx:912-959`, `CanvasNode.tsx:62-63`, `ChatPanel.tsx:419-431` |
| 이력 비어있음 | "이 캔버스의 실행 기록이 없습니다…" / "체결된 거래가 없는 런…" | `RunHistoryModal.tsx:341-344, 265-268` |
| WS 끊김 | 채팅: 배너 + 자동 backoff 재연결 + [지금 재연결] | `ChatPanel.tsx:392-400` |

### 1.5 스타일링

| 항목 | 현황 | 근거 |
|---|---|---|
| 방식 | **CSS Modules 17개** (`*.module.css`), 전역 CSS·리셋·`index.css` **없음** | `frontend/src/*.module.css`, `main.tsx:1-9` (CSS import 없음) |
| 디자인 토큰 | **없음** — `:root` / CSS 변수 / `var(--…)` 사용 0건 (grep 결과 무매치). 색상 전부 하드코딩(`#0a84ff`, `#f5f5f7`, `#1a1a1a` 등) | `App.module.css:11-12,66` 등 |
| 다크모드 | **없음** — `prefers-color-scheme` 0건. 차트도 흰 배경 고정 | `BacktestMetricsView.tsx:201, 260` |
| 폰트 | system 스택 하드코딩 | `App.module.css:10` |
| 반응형 | 미디어쿼리 없음, 고정 픽셀 그리드(240/1fr/360/320) + `100vw/100vh` | `App.module.css:1-21` |
| index.html | 기본 Vite 템플릿 그대로 — `<title>frontend</title>`, `lang="en"` | `frontend/index.html:4-8` |
| 아이콘 | 이모지 텍스트(🤖 📡 📈 ⚙ ⇥ 💾 📥 ⏹ 🗑). `public/icons.svg` 존재하나 코드 참조 0건 | `App.tsx:987-1024` |

---

## 2. 백엔드 API 전체 목록

프론트는 `/api` prefix로 호출하고 Vite가 rewrite로 제거 → 백엔드는 prefix 없음 (`frontend/src/api.ts:13-14`, `frontend/vite.config.ts:17-21`).

| 메서드 | 경로 | 역할 | 근거 |
|---|---|---|---|
| GET | `/health` | 헬스체크 | `main.py:156-158` |
| GET | `/nodes` | 등록 노드 메타 + 파라미터 JSON Schema | `api/nodes.py:8-11` |
| POST | `/pipeline/run` | 파이프라인 동기 실행(+`?workspace=`로 이력 기록) | `api/pipeline.py:55-82` |
| POST | `/pipeline/cache-coverage` | 실행 전 OHLCV 캐시 미보유 종목 수 사전 점검(KIS 0콜) | `api/pipeline.py:84-136` |
| WS | `/ws/pipeline/run` | 스트리밍 실행 — started/node_progress/finished/skipped/error/cancelled/done/fatal + 협력적 cancel | `api/pipeline.py:139-…`, 이벤트 타입 `frontend/src/types.ts:118-147` |
| GET | `/settings` | 앱 설정 조회(max_inflight, chat_model, chat_turn_timeout_sec) | `api/settings.py:48-57` |
| PUT | `/settings` | 설정 저장(핫반영) | `api/settings.py:59-…` |
| GET | `/autotrade/status` | 활성/중지/마지막 처리 거래일 | `api/autotrade.py:61-67` |
| GET | `/autotrade/active-spec` | 단일 활성 자동매매 스펙 | `api/autotrade.py:27-32` |
| PUT | `/autotrade/active-spec` | 캔버스 스펙 활성화(Trade 실테스트 아니면 422) | `api/autotrade.py:79-…` |
| DELETE | `/autotrade/active-spec` | 비활성화 | `api/autotrade.py:69-77` |
| GET | `/autotrade/recent-orders` | 로컬 원장의 주문 의도(제출 상태) | `api/autotrade.py:34-40` |
| GET | `/autotrade/recent-fills` | KIS 실제 체결 | `api/autotrade.py:42-50` |
| GET | `/autotrade/paper-balance` | KIS 모의 잔고 | `api/autotrade.py:52-59` |
| GET | `/workspaces?prefix=` | 네임스페이스별 워크스페이스 목록 | `api/workspaces.py:108-115` |
| GET | `/workspaces/{ns}/{name}` | 워크스페이스 조회 | `api/workspaces.py:117-129` |
| PUT | `/workspaces/{ns}/{name}` | 저장(스냅샷 백업 동반) | `api/workspaces.py:56-90` |
| DELETE | `/workspaces/{ns}/{name}` | 삭제(204) | `api/workspaces.py:131-142` |
| GET | `/draft` | 서버 draft 미러 조회(AI가 읽는 현재 캔버스) | `api/workspaces.py:92-98` |
| PUT | `/draft` | draft 미러 push | `api/workspaces.py:100-106` |
| WS | `/ws/workspaces?prefix=` | 워크스페이스 upsert/delete 실시간 push | `api/workspaces.py:144-…` |
| GET | `/run-history?workspace=` | 캔버스 키별 실행 이력 요약(수익률/MDD/승률/거래수) | `api/run_history.py:47-55` |
| GET | `/run-history/{run_id}` | 런 상세(거래 전량·curve·노드 행수·스펙 스냅샷) | `api/run_history.py:57-66` |
| GET | `/chat/history` | 대화 히스토리 | `api/chat.py:55-67` |
| GET | `/chat/conversations` | 캔버스별 대화 목록 + 활성 대화 | `api/chat.py:69-80` |
| POST | `/chat/conversations` | 새 대화 | `api/chat.py:82-96` |
| POST | `/chat/conversations/select` | 활성 대화 전환(SDK 세션 재개) | `api/chat.py:98-111` |
| DELETE | `/chat/conversations/{id}` | 대화 삭제(아카이브) | `api/chat.py:113-137` |
| POST | `/chat/reset` | 대화 리셋 | `api/chat.py:139-154` |
| POST | `/chat/restore-snapshot` | AI 수정 되돌리기 | `api/chat.py:156-187` |
| GET | `/chat/claude-auth/status` | Claude 연결 상태 | `api/chat.py:189-191` |
| POST | `/chat/claude-auth/token` | 장기 토큰 저장 | `api/chat.py:198-206` |
| DELETE | `/chat/claude-auth/token` | 토큰 삭제 | `api/chat.py:208-216` |
| POST | `/chat/claude-auth/open-login` | 로그인/토큰발급 콘솔 창 열기 | `api/chat.py:218-227` |
| WS | `/ws/chat` | AI 턴 스트리밍(assistant_text/action/done/cancelled/error) + 중단 | `api/chat.py:229-…` |

**AI 조수가 쓰는 도구 6개**(pull 모델): `read_node_catalog`, `list_workspaces`, `read_workspace`, `write_workspace`, `read_backtest_result`, `create_dev_issue` — `backend/src/swing_trader/chat/agent.py:205,217,231,254,294,328`. 백테스트 **실행**은 도구에 없음(사용자 몫).

기타 백그라운드: APScheduler EOD cron + 기동 catch-up (`main.py:124-133`).

---

## 3. 노드 카탈로그 — 실제 등록 노드 43개

`register_all_nodes()`(`nodes/library/__init__.py:100-107`) → `list_nodes()`(`nodes/registry.py:41-52`) 실측 결과 **43개**.

### Source (4)
| id | 이름 | 역할 | 근거 |
|---|---|---|---|
| `custom_tickers_source` | 사용자 정의 종목 | ticker 리스트 직접 입력 | `sources.py:23` |
| `all_market_source` | 전체 시장 | 코스피(+옵션 코스닥) 전 종목 | `sources.py:48` |
| `watchlist_source` | 관심종목 | 엔진 주입 watchlist 방출(ADR 0008) | `sources.py:71` |
| `positions_source` | 보유 포지션 | 엔진 주입 보유 포지션 방출 | `sources.py:90` |

### Filter (20)
| id | 이름 | 역할 | 근거 |
|---|---|---|---|
| `box_breakout_filter` | 박스권 돌파 | 직전 N일 박스권 X% 돌파 | `filters.py:28` |
| `volume_surge_filter` | 거래량 급증 | 평균 대비 배수 이상 | `filters.py:75` |
| `market_trend_filter` | 시장 추세 | 지수 MA 위/아래 = 시장 와이드 게이트 | `filters.py:131` |
| `foreign_net_buy_filter` | 외국인 순매수 | N일 연속 + 최소 금액 | `filters.py:219` |
| `institution_net_buy_filter` | 기관 순매수 | 동상 | `filters.py:232` |
| `moving_average_aligned_filter` | 이평선 정배열 | 단>중>장 | `filters.py:257` |
| `moving_average_slope_filter` | 이평선 기울기 | MA 변화율 임계 초과 | `filters.py:314` |
| `sector_trend_filter` | 섹터 추세 | 업종지수 정배열+우상향(⑤) | `filters.py:385` |
| `sector_momentum_filter` | 섹터 쏠림 | 업종 상승률 상위 top_n(④) | `filters.py:461` |
| `price_vs_ma_filter` | 종가 이평선 위치 | 종가 vs MA 방향 | `filters.py:518` |
| `overheat_filter` | 과열/끝물 제외 | N일 상승률 과열 배제(A35) | `filters.py:585` |
| `n_day_high_filter` | N일 신고가 | 신고가/근접 | `filters.py:638` |
| `score_threshold_filter` | 점수 임계값 | score_* 컬럼 비교 | `filters.py:712` |
| `market_cap_range_filter` | 시가총액 범위 | 시총 min~max | `filters.py:740` |
| `market_cap_size_filter` | 시가총액 규모 | KRX 대/중/소형 분류(.mst, 0콜) | `filters.py:796` |
| `trading_value_threshold_filter` | 거래대금 임계값 | 평균 거래대금 하한 | `filters.py:839` |
| `rsi_range_filter` | RSI 범위 | RSI ∈ [min,max] | `filters.py:885` |
| `golden_cross_filter` | 골든크로스 | within_days 내 상향 돌파 | `filters.py:938` |
| `bollinger_breakout_filter` | 볼린저 밴드 돌파 | 상/하단 이탈 | `filters.py:999` |
| `listed_period_filter` | 상장기간 | 상장 경과일 하한 | `filters.py:1051` |

### Score (10)
| id | 이름 | 역할 | 근거 |
|---|---|---|---|
| `volume_score` | 거래량 점수 | 평균 대비 비율 백분위 | `scores.py:67` |
| `momentum_score` | 모멘텀 점수 | N일 수익률 백분위 | `scores.py:104` |
| `demand_score` | 수급 점수 | 외국인+기관 가중합 백분위 | `scores.py:144` |
| `total_score` | 종합 점수 | score_* 가중합 | `scores.py:211` |
| `relative_strength_score` | 상대강도 점수 | 지수 대비 수익률 스프레드 | `scores.py:266` |
| `volatility_score` | 변동성 점수 | 표준편차 부호반전(저변동 우대) | `scores.py:339` |
| `volatility_ratio_score` | 변동성 비율 점수 | 단기/장기 변동성 비 | `scores.py:399` |
| `size_weight_score` | 비중 배율(변동성 반비례) | 포지션 sizing 배율 | `scores.py:478` |
| `regime_weight_score` | 시황 구간 배율(지수 3구간) | 시장 와이드 배율 | `scores.py:569` |
| `issue_score` | 이슈 점수 (LLM) | DART 공시 → LLM 판단 `score_issue`(⑥) | `issue.py:39` |

### Combine (1)
| `set_combine` | 조합 | N입력 AND/OR/DIFFERENCE/XOR | `combines.py:32` |

### Output (6)
| id | 이름 | 역할 | 근거 |
|---|---|---|---|
| `result_list` | 결과 리스트 | passthrough 표시 | `outputs.py:20` |
| `excel_download` | 엑셀 다운로드 | xlsx 저장(서버 파일시스템) | `outputs.py:47` |
| `candle_chart` | 캔들 차트 | `ohlcv` nested 부착 | `candle_chart.py:49` |
| `stock_detail_card` | 종목 상세 카드 | `card` nested 부착 | `stock_detail_card.py:84` |
| `telegram_notify` | 텔레그램 알림 | 봇 메시지 전송 | `notify.py:51` |
| `discovery_persist` | 발굴 기록 DB | SQLite 누적 기록 | `persist.py:44` |

### Liquidation (1) / Meta (1)
| id | 이름 | 역할 | 근거 |
|---|---|---|---|
| `liquidation_signal` | 청산 신호 | 보유 중 손절/익절/시간 청산 대상 선별 | `liquidation.py:107-111` — **카테고리 `liquidation`이 프론트 `NodeCategory`·`CATEGORY_ORDER`에 없어 팔레트 미노출** |
| `trade` | Trade | 3모드 메타노드(백테스트/실테스트/실운영차단), 파라미터 17개 | `trade.py:186-187`, 파라미터 `trade.py:32-160` |

### `docs/node-catalog.md` 와의 대조

| 구분 | 내용 |
|---|---|
| 문서에만 있고 **미구현** | 섹터별 Source, 테마별 Source, CSV 다운로드 Output, 슬랙 알림 Output (`docs/node-catalog.md:32-35, 121, 129`) |
| 문서에 없고 **구현됨**(문서 미갱신) | watchlist/positions Source, 섹터 추세·섹터 쏠림·과열제외·이평선 기울기·종가 이평선 위치 Filter, 상대강도/변동성/변동성비율/비중배율/시황배율/이슈(LLM) Score, 청산 신호, Trade 3모드 |
| 문서와 **불일치** | 카탈로그는 메타 노드를 `Backtest`로 기술하나 실제로는 `trade`(mode=백테스트)로 흡수됨 (`docs/node-catalog.md:139-145` vs `trade.py:186`) |

→ **`docs/node-catalog.md`는 Phase 1 시점 명세로 사실상 stale.**

---

## 4. 백테스트 결과 지표

### 4.1 `metrics` (항상)
`total_return`, `max_drawdown`, `win_rate`, `sharpe_ratio`, `trade_count`, `avg_return`, `avg_hold_days`
— 산출 `nodes/sim_adapter.py:1140-1171` / 프론트 타입 `frontend/src/backtest-metrics.ts:1-9` / 카드 렌더 `BacktestMetricsView.tsx:82-104`

### 4.2 자본금 지표 (`initial_capital` 설정 시만)
`initial_capital`, `final_capital`, `total_pnl`, `capital_return`, `capital_max_drawdown`
— `sim_adapter.py:1076-1090` / 렌더 `BacktestMetricsView.tsx:105-139`

### 4.3 시계열
| 컬럼 | 내용 | 근거 |
|---|---|---|
| `equity_curve` | 청산일별 `{date, cumulative_return, drawdown}` (max_positions 균등분할 가정) | `sim_adapter.py:1103-1138` |
| `capital_curve` | 일별 `{date, equity, drawdown}` (원화 평가) | `sim_adapter.py:1088` |

### 4.4 `diagnostics` (진단 계측 — metrics와 분리)
| 키 | 내용 | 근거 |
|---|---|---|
| `exit_breakdown` | 청산 사유별 `{count, avg_return}` | `sim_adapter.py:1173-1187` |
| `payoff` | `win_count/loss_count/avg_win_pct/avg_loss_pct/payoff_ratio`(손익비) | `sim_adapter.py:1189-1201` |
| `quarter_breakdown` | 분기별 `{trade_count, avg_return}` | `sim_adapter.py:1203-1211` |
| `funnel` | `discover_passes_total/timing_passes_total/slot_blocked_days/watchlist_avg_size/watchlist_max_size/entry_count` | `sim_adapter.py:1220-1239` |

> **UI 렌더 없음** — `BacktestMetricsView`는 diagnostics를 그리지 않고, `ResultPanel`의 `HIDDEN_TABLE_COLUMNS`에도 없어 표 셀에 raw JSON 문자열로 노출된다(`ResultPanel.tsx:13-19, 199-206`). 실질 소비자는 AI 도구 `read_backtest_result`(`chat/agent.py:294-298`)와 `run-history` API.

### 4.5 거래 레코드 컬럼
`ticker, name, entry_date, entry_price, exit_date, exit_price, hold_days, return_pct, exit_reason` + 진입 시점 `score_*` 보존 (`sim_adapter.py:1027-1051`).
그 밖에 실행 이력 목록 요약은 `total_return/max_drawdown/win_rate/trade_count` 4개 (`api/run_history.py:20`).

### 4.6 없는 것
- **벤치마크(코스피/코스닥) 대비 비교 없음** — grep `benchmark|벤치마크|buy_and_hold` 무매치(`relative_strength_score` docstring 1건 뿐).
- CAGR·연환산 수익률·Sortino·Calmar·회전율·수수료 합계·MAE/MFE 등 미산출.

---

## 5. 테스트 / 품질 게이트

| 항목 | 명령 | 현황 | 근거 |
|---|---|---|---|
| 백엔드 테스트 | `cd backend && uv run pytest` | **892 collected / 13 deselected**(`-m integration`) | `backend/pyproject.toml:31-38`, 실측 `pytest --collect-only -q` |
| 백엔드 통합(실 KIS) | `uv run pytest -m integration` | 13건, 기본 제외 | `pyproject.toml:35-37` |
| 백엔드 린트/포맷 | `uv run ruff check .` / `ruff format .` | ruff, line-length 100, py312 | `pyproject.toml:40-42`, `README.md` 개발 절 |
| 프론트 테스트 | `pnpm test` (vitest run) | **13 파일 / 121 통과** (실측). 전부 순수 로직 단위 테스트 — `@testing-library/react` 설치돼 있으나 **컴포넌트 렌더 테스트 0건** | `frontend/package.json:8-10`, `frontend/src/*.test.ts` |
| 프론트 타입체크+빌드 | `pnpm build` (`tsc -b && vite build`) | 증분 캐시 주의(`tsc -b --force` 권장) | `frontend/package.json:7` |
| 프론트 린트 | `pnpm lint` (eslint 10 + typescript-eslint) | `frontend/eslint.config.js` |
| E2E / 브라우저 자동화 | **없음** (Playwright/Cypress 미설치). 라이브 검증은 사람 손 + `.scratch/ai-panel/*smoke*.py` 애드혹 스크립트 | `frontend/package.json`, `.scratch/ai-panel/` |
| CI | `.github/` 없음 — **CI 파이프라인 없음** | 저장소 루트 |

테스트 파일 목록: `canvas-utils / chat-models / chat / csv / download-result / draft-canvas / draft-mirror / pipeline-spec / run-detail / schema-utils / trade-monitor-state / validate / workspaces`.

---

## 6. 문서 상태 — "미구현 / TODO / 다음 작업"으로 명시된 것

| 출처 | 내용 |
|---|---|
| `README.md:15` | `<!-- TODO: 캔버스/대시보드 스크린샷 추가 -->` |
| `README.md` 로드맵 | Phase 2 진행 중 — **사용자 정의 노드 GUI 빌더**, 모의계좌 자동매매, Claude–캔버스 협업 |
| `docs/implementation-plan.md:~250` | `[ ] Phase 2 S6 (무인 E2E 실증, ready-for-human)` — KIS 모의계좌 수 영업일 무인 가동 + 백테스트 대조 리포트 |
| `docs/implementation-plan.md` 다음 분기점 | (A) 가설 7·8b OOS 재실행 (B) S6 무인 E2E (C) 적응형 layer (D) **메트릭 매트릭스 비교 UI**(가설 비교 사용성) (E) `backtest-trade-modal-empty` WIP 정리 (F) 전황 방법론 구현 |
| `docs/implementation-plan.md` 비차단 후속 | ① 안정 최대 동시 in-flight K 라이브 사정 ③ 콜드 첫 스캔 지연 |
| `docs/node-catalog.md:32,35,121,129` | 미구현 노드: 섹터별/테마별 Source, CSV 다운로드, 슬랙 알림 |
| `docs/node-catalog.md` Phase 2 | Trade 노드(구현됨), **GUI 수식 빌더(미구현)** |
| `.scratch/ai-panel-backlog/issues/01` | `feat: RSI 다이버전스 필터 노드` — Status: **needs-triage** (AI 패널이 기안) |
| `.scratch/ai-panel-backlog/issues/02` | 미캐시 백테스트 600초 타임아웃 — Status: **resolved (2026-06-12)** |

> ⚠️ `docs/implementation-plan.md`의 "현재 진행 상태"는 2026-05-25 근처에서 멈춰 있고, 이후 트랙(전황 6층 백테스트 진단, AI 패널 슬라이스1, 캔버스 스코프화 등)이 반영돼 있지 않다 — **문서가 코드보다 뒤처져 있음**.

부수 발견: `frontend/public/canvas-presets/swing-momentum-backtest.json` 파일이 있으나 **코드에서 참조 0건**(grep 무매치) = 죽은 샘플 자산.

---

## 7. 핵심 질문 답변

| # | 질문 | 답 | 근거 |
|---|---|---|---|
| 1 | 캔버스 undo/redo 가능? | **불가능.** `undo`/`redo` 식별자 0건. 히스토리 스택 없음. 되돌리기는 AI 수정분 스냅샷 복원(`/chat/restore-snapshot`)뿐 | grep 무매치, `ChatPanel.tsx:317-339` |
| 2 | 노드 팔레트 검색/필터? | **없음.** 카테고리 6섹션 고정 나열만 | `LibraryPanel.tsx:19,40-57` |
| 3 | 미니맵? | **없음** (`Background`+`Controls`만) | `PipelineCanvas.tsx:225-226` |
| 3 | 자동정렬? | **있음(수동 버튼)** — 헤더 `⇥`, confirm 후 grid 재배치+fitView. 엣지 교차 최소화 없는 단순 grid | `App.tsx:376-388, 1016-1025` |
| 3 | 멀티선택? | **React Flow 기본값 수준만** (Shift 박스 선택/Ctrl+클릭 → 이동·삭제는 됨). 앱은 첫 노드만 소비, 다중 선택 전용 UI·일괄 조작 없음 | `PipelineCanvas.tsx:170-176, 207-224` |
| 3 | 복사/붙여넣기? | **없음.** clipboard·duplicate 코드 0건 | grep 무매치 |
| 4 | 다크모드? | **없음.** CSS 변수·`prefers-color-scheme` 0건, 차트 배경 흰색 하드코딩 | `frontend/src/*.module.css`, `BacktestMetricsView.tsx:201,260` |
| 5 | 키보드 단축키? | **최소한만** — `Esc`(모달 4개), `Enter`(채팅 전송), `Delete`/`Backspace`(노드 삭제). 전역/커스텀 단축키 0개 | `SettingsModal.tsx:34`, `AutotradeModal.tsx:71`, `NodeInfoModal.tsx:79`, `RunHistoryModal.tsx:102`, `ChatPanel.tsx:464`, `PipelineCanvas.tsx:218` |
| 6 | 벤치마크(코스피) 대비 비교? | **없음.** 메트릭·차트·이력 어디에도 지수 대비 비교 없음(개별 종목의 상대강도 Score만 존재) | `sim_adapter.py:1140-1171`, grep `benchmark` 무매치 |
| 7 | 에쿼티 커브 차트? | **있음.** 누적수익률 라인 + drawdown area(별도 pane), initial_capital 설정 시 원화 자산곡선 차트 추가 | `BacktestMetricsView.tsx:140-146, 191-304` |
| 8 | 파라미터 최적화(그리드 서치) UI? | **없음.** 백엔드·프론트 모두 sweep/grid search 코드 0건. 여러 설정 비교는 워크스페이스를 따로 만들어 수동 실행 | grep 무매치, `docs/implementation-plan.md` "메트릭 매트릭스 비교 UI"가 미착수 항목으로 남아 있음 |
| 9 | 온보딩/튜토리얼/샘플 워크스페이스? | **없음.** 첫 실행 시 빈 캔버스 + 한 줄 안내 문구뿐. `public/canvas-presets/swing-momentum-backtest.json`은 참조되지 않는 죽은 파일. `.cache/workspaces/claude/`는 개발 중 시드용(런타임 캐시, 배포물 아님) | `ResultPanel.tsx:55-62`, grep `canvas-presets` 무매치 |
| 10 | 노드 실행 진행률·에러가 캔버스에 시각적으로 표시? | **표시됨.** 노드 카드에 상태 테두리+배지(running 스피너/✓/✗/—/⤼), done 시 `N건` 통과 수, 편집 중 구조 위반 노란 `!` 배지. 헤더에 전체 진행률 바(노드 N/M 또는 백테스트 일자 N/M), 우측에 노드별 종목 단위 진행 바. 에러 발생 노드는 자동 focus+선택. **단, 노드별 개별 진행률 바는 캔버스가 아니라 사이드바에 1개만** | `CanvasNode.tsx:38-55`, `App.tsx:912-959, 1145-1170, 507-511` |
| 11 | 결과 테이블 정렬/컬럼 선택/필터? | **전부 없음.** `ResultTable`은 첫 행 키 순서 그대로 렌더, 정렬·필터·페이지네이션·컬럼 토글 없음(고정 숨김 목록만 존재). 이력 거래 표·노드 카운트 표도 동일(정렬 불가, CSV 내보내기만 제공) | `ResultPanel.tsx:162-197`, `RunHistoryModal.tsx:414-475`, `TradeMonitorModal.tsx:76-183` |

---

## 8. 조사 중 발견한 부수 사실 (판단 근거로 유용)

1. **`liquidation` 카테고리 노드가 UI에서 접근 불가** — 백엔드에 등록·동작하지만 `frontend/src/types.ts:3-9`의 `NodeCategory`와 `LibraryPanel.tsx:19`의 `CATEGORY_ORDER`에 없어 팔레트에 렌더되지 않는다. 워크스페이스 JSON으로 로드하면 캔버스에는 뜬다.
2. **`diagnostics`가 UI 사각지대** — 산출·저장·AI 도구 노출은 되는데 사람이 보는 화면에는 raw JSON으로만 흘러나온다(§4.4).
3. **결과는 sessionStorage 캐시**, `ohlcv`는 용량 때문에 제외 → 새로고침 시 캔들 차트는 재실행 필요 (`App.tsx:58-105`).
4. **드래프트 캔버스는 localStorage 자동저장**(400ms 디바운스) + 서버 draft 미러 push(AI가 읽는 통로) (`App.tsx:287-306`, `draft-canvas.ts`, `draft-mirror.ts`).
5. **모니터 슬롯은 IndexedDB**에 캔버스 키별 저장, 소유권 가드로 교차 오염 방지 (`idb.ts`, `trade-monitor-state.ts`, `App.tsx:204-263`).
6. **실행 중에는 캔버스 전환/저장/복제/AI 반영이 모두 차단**되고 alert로 안내 (`App.tsx:610-616, 648-654, 751-757, 867-872`).
7. **CORS는 `http://localhost:5173` 고정**, 단일 사용자 로컬 앱 전제 (`main.py:140-145`).
8. 프론트 테스트는 전부 순수 함수 단위 — **UI 회귀를 잡는 자동 테스트가 없다**(§5).
