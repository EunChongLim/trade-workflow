# 프론트엔드 전 화면 전수 테스트

- 일시: 2026-08-19
- 브랜치: `feat/product-level-upgrade`
- 방식: **격리 인스턴스 실조작** (gstack 헤드리스 Chromium, 전용 프로필)
- 스크린샷: `.scratch/feature-audit/shots/ft-*.png` (43장)

## 격리 구성 — 실데이터 무접촉 증명

| 항목 | 값 |
|---|---|
| 백엔드 | `127.0.0.1:8100` (사용자 운영 인스턴스 `:8000`은 무접촉) |
| 저장소 뿌리 | `SWING_TRADER_CACHE_DIR=<scratch>/qa/.cache` (전용) |
| 시장 데이터 | 저장소 `.cache`에서 **읽기 복사**만 (`ohlcv_v2`·`index_ohlcv_v2`·`investor_v3`·`dart`·`issue_judge`·마스터 3종) |
| 프론트 | 저장소 `frontend/` **사본**을 스크래치에 두고 `:5273`에서 기동 (프록시 → `:8100`). 저장소 소스 미수정 |
| 브라우저 | gstack browse 전용 서버 (`HOME`·`BROWSE_STATE_FILE`·`BROWSE_PORT=39271` 격리, 크로미움 프로필 신규) |
| 계정 | 격리 인스턴스에 `qaowner`(소유자)·`qamember`(멤버) 신규 생성 |
| 거래 자격 | `KIS_TRADE_APP_KEY/SECRET/ACCOUNT` = 빈 값 주입 → `trade_client=None`. **주문 경로 물리적 차단** |
| 텔레그램 | `TELEGRAM_BOT_TOKEN` = 빈 값 → 실제 발송 불가 |
| 스케줄러 | `SWING_TRADER_SCHEDULER` 미설정 (기본 off) |

**무접촉 검증(전/후 파일 목록 9,920행 diff)**: 유일한 차이는 `backend/.cache/logs/swing-trader.log` 크기 증가 1건이며, 이는 **사용자가 띄워 둔 `:8000` 백엔드가 스스로 쓴 것**이다(내 인스턴스 로그는 `<scratch>/qa/.cache/logs/swing-trader.log`에 별도로 쌓였음을 확인). `backend/.cache/users/`는 여전히 `test` 하나뿐이고, 내 계정 2개는 스크래치 캐시에만 존재한다.

> ⚠️ 세션 중 **공용 gstack browse 서버가 다른 세션과 충돌**해 브라우저가 타 인스턴스(`:5199`)로 납치되는 사고가 1회 있었다(파괴적 조작은 없었음, 설정 모달 열람까지). 즉시 전용 browse 서버로 전환했고 이후 결과는 전부 격리 환경에서 얻은 것이다.

## 제약으로 미수행한 항목

| 항목 | 사유 |
|---|---|
| 자동매매 **활성화 확정** | 실주문 위임 — 확인 대화상자 취소 경로까지만 |
| `mode=실테스트` **실행** | 실주문 — UI 연동(빨간 버튼·배너)까지만 확인, 실행 안 함 |
| KIS 잔고/체결 **실호출** | 금지. 자격 미주입 상태의 `KIS 모의 미연결` 경로만 확인 |
| 텔레그램 **실제 발송** | 봇 토큰 없음 → 실패 경로만 확인 |
| `설정 › 콘솔 창에서 실행` / `로그인 콘솔 창` | 사용자 데스크톱에 콘솔 창을 띄우는 부작용 |
| AI 조수 **정상 대화** | Claude 자격 만료 상태 (401 안내 UI까지만) |

---

# 1. 컴포넌트별 결과

| # | 컴포넌트 | 결과 | 근거 |
|---|---|---|---|
| 1 | `App` (레이아웃·헤더·단축키·실행 오케스트레이션) | **PASS** | ft-02, ft-14 |
| 2 | `PipelineCanvas` | **PASS** | ft-03~05 |
| 3 | `CanvasNode` | **PASS** | ft-15, ft-37 |
| 4 | `LibraryPanel` | **PASS** | ft-02 |
| 5 | `NodeSearchPopover` | **PASS** | ft-03 |
| 6 | `ParameterPanel` | **FAIL(다크)** | ft-38 — 아래 F-1 |
| 7 | `ResultPanel` | **PASS** | ft-15 |
| 8 | `BacktestMetricsView` | **PASS** | ft-15, ft-16 |
| 9 | `MonthlyReturnsTable` | **PASS** | ft-15 |
| 10 | `DiagnosticsView` (4블록) | **PASS** | ft-15 |
| 11 | `CandleChartView` | **PASS** (경미 F-8) | ft-28 |
| 12 | `StockDetailCardView` | **PASS** | ft-29 |
| 13 | `RunHistoryModal` | **FAIL(접근성)** | ft-17~20 — F-2 |
| 14 | `RunCompareView` | **PASS** | ft-21 |
| 15 | `TradeMonitorModal` (TradesTable·CountsTable) | **PASS** | ft-18 |
| 16 | `AutotradeModal` | **PASS**(활성화 확정 제외) | ft-24, ft-34 |
| 17 | `SettingsModal` | **FAIL(접근성·백엔드 다운)** | ft-08, ft-11, ft-12 — F-3, F-5 |
| 18 | `NodeInfoModal` | **FAIL(단축키 누출·트랩)** | ft-22 — F-4 |
| 19 | `ShortcutsModal` | **PASS** (기준 구현) | ft-06 |
| 20 | `UsersModal` | **PASS** | ft-23 |
| 21 | `WorkspaceMenu` | **PASS** (경미 F-9) | — |
| 22 | `WorkspaceToast` | **PASS** | ft-32 |
| 23 | `ChatPanel` | **PASS**(401 경로) | ft-25 |
| 24 | `AuthGate` | **PASS** (경미 F-7) | ft-01, ft-10, ft-27, ft-36 |
| 25 | `UserMenu` | **PASS** | ft-26 |
| 26 | `AppErrorBoundary` | **PASS** (경미 F-10) | ft-33 |
| 27 | `ResultErrorBoundary` | **PASS** | ft-39 |
| 28 | `SortableTh` | **PASS** | ft-18 |

**28/28 확인.**

---

# 2. A. 화면별 정상 경로

### AuthGate
| 조작 | 결과 | 근거 |
|---|---|---|
| 부트스트랩 화면(최초) | PASS | ft-01 |
| 비밀번호 확인 불일치 | PASS — `비밀번호 확인이 일치하지 않습니다.` | |
| 사용자명 규약 위반(`ab`) | PASS — `사용자명은 영문/숫자로 시작하는 3~32자의 [A-Za-z0-9_-] 조합이어야 합니다.` | |
| 비밀번호 8자 미만 | PASS — `비밀번호는 최소 8자 이상이어야 합니다.` | |
| 소유자 생성 → 즉시 로그인 | PASS | |
| 재방문 시 로그인 화면(부트스트랩 아님) | PASS | ft-10 |
| 잘못된 비밀번호 | PASS — `사용자명 또는 비밀번호가 올바르지 않습니다.` | |
| 세션 만료 → 오버레이 + **캔버스 보존** | PASS — 노드 3개 유지, 재로그인 후 그대로 | ft-27 |
| 명시 로그아웃 → 스코프 스토리지 정리 | PASS — `localStorage` 키가 `panelLayout` 하나만 남음 | |

### SettingsModal
| 조작 | 결과 |
|---|---|
| 테마 3택(라이트/다크/시스템) | PASS — `data-theme` 속성 `light`/`dark`/제거, `localStorage.swing-trader.theme` 저장, 즉시 반영 |
| 동시 in-flight(K) 입력 + 저장 | PASS — 재열람 시 `5` 유지 |
| 알림 chat_id 입력 + 저장 | PASS |
| **미저장 편집 감지** | PASS — `✏️ 입력란을 고쳤지만 아직 저장하지 않았습니다 — [테스트 전송]은 저장된 값으로 나갑니다.` |
| 텔레그램 [테스트 전송] (토큰 없음) | PASS — `❌ 전송 실패 (→ 123456789) — 봇 토큰이 없습니다 …` (실제 발송 0건) |
| AI 모델 select / 턴 타임아웃 | PASS — `claude-opus-4-8`·`300` 저장 |
| Claude [연결 확인] | PASS — `🔍 미검증 — 로그인됨 …` |
| Claude [호출 테스트] | **PASS(중요)** — `❌ 호출 실패 — 자격 증명 만료·무효 — 재로그인 또는 장기 토큰 저장 필요 · 호출 실패 ✗`. `logged_in=true`인데도 ✅로 찍지 않는 회귀 방지 동작 확인 (ft-12) |
| [복사] (클립보드 불가 환경) | PASS — `복사에 실패했어요 — 위 명령어를 직접 선택해 복사하세요` |
| 장기 토큰 저장/삭제 (더미) | PASS — 저장·삭제 문구 정상, 격리 캐시에만 기록 |
| Esc / 배경 클릭 / [저장] 후 자동 닫힘 | PASS |

### AutotradeModal (소유자 전용)
| 조작 | 결과 |
|---|---|
| 모달 열기 | PASS — `role=dialog` + `aria-modal` + `aria-label="자동매매"` |
| **열기만으로 KIS 미호출** | **PASS(중요)** — 네트워크 3건 전부 `/autotrade/status·active-spec·recent-orders`. KIS 엔드포인트 0건 |
| [새로고침] | PASS — 같은 3건만, KIS 0건 |
| [KIS 조회] ×2 (자격 미주입) | PASS — `KIS 모의 미연결 (KIS_TRADE_* 미설정)`, 버튼 라벨 `다시 조회`로 전환 |
| [자동매매 중지] 비활성 | PASS — `disabled`, title `활성 스펙이 없습니다 — 끌 것이 없습니다.` |
| [현재 캔버스 활성화] → confirm | PASS — 대상 계좌·노드 수·다음 실행 시각·되돌리기 없음 고지 전부 표시 |
| confirm **취소** | PASS — 네트워크 PUT 0건, 상태 무변화(`활성 스펙 없음` 유지) |

### UsersModal (소유자 전용)
| 조작 | 결과 |
|---|---|
| 빈 값 제출 | PASS — `사용자명과 비밀번호를 모두 입력해 주세요.` |
| 멤버 생성 | PASS — `멤버 'qamember'을(를) 만들었습니다 …`, 비밀번호 필드 초기화 |
| 비활성화 / 활성화 | PASS — 상태 열 `비활성`↔`활성`, 안내 문구 정상 |
| 삭제(confirm) | PASS — 되돌리기 없음·남는 것 고지 후 삭제 |
| 소유자 행 | PASS — 버튼 없이 `소유자 계정 — 비활성화·삭제 불가` |
| **포커스 트랩 + 포커스 복원** | PASS — Tab 8회에도 모달 내부, 닫으면 `👥` 버튼으로 복귀 |

### RunHistoryModal / RunCompareView / TradeMonitorModal
| 조작 | 결과 |
|---|---|
| 목록 · 라이브 스트림 카드 · 과거 런 상세 · A/B 비교 4모드 | PASS |
| 거래 표 3상태 정렬(▲/▼/원래) | PASS — `#` 열이 체결 순서를 유지 |
| 노드 카운트 표 | PASS |
| CSV 다운로드 (카운트) | PASS — `trade-monitor-counts-YYYYMMDD-HHmmss.csv`, 헤더/값 일치 |
| CSV 다운로드 (과거 런 거래) | PASS — `run-<runId>-trades-….csv` |
| 플로우 탭(스펙 스냅샷) | PASS — 노드 3·엣지 2 + `이 런이 실행된 시점의 스펙 스냅샷` 고지 |
| A/B 비교 (지표 15행 · 자본곡선 오버레이 · 진단 나란히 · 종목 diff · 스펙 diff) | PASS |
| **스펙 diff 정확성** | PASS — `Trade.Take Profit Pct: 0.08 → 0.05` 단일 변경 정확 검출 |
| 취소된 런은 이력에 남지 않음 | PASS — 취소 후에도 2건 유지 |

### ChatPanel
| 조작 | 결과 |
|---|---|
| 패널 토글 | PASS |
| 대화 생성(＋)/선택/삭제(confirm) | PASS |
| 메시지 전송 → **401 복구 카드** | PASS — `role=alert`, `Claude 연결이 만료됐습니다 … 장기 토큰을 저장하면 재발을 막습니다.` |
| 카드 sticky 유지(6초 후 재확인) | PASS — 사라지지 않음 |
| [연결 복구] → 설정 Claude 섹션 자동 스크롤 | PASS — 섹션 제목 뷰포트 내(top=406) |
| 캔버스 전환 시 헤더 `💬 user/qa-ws-1` 반영 | PASS |

---

# 3. B. 상호작용 전수

### 캔버스
| 조작 | 결과 | 비고 |
|---|---|---|
| 빈 곳 더블클릭 → 검색 팝오버 | PASS | ft-03 |
| 팝오버 검색·빈 결과(`검색 결과 없음`)·Esc 닫기 | PASS | |
| 라이브러리 카드 드래그 → 캔버스 드롭 | PASS | `box_breakout_filter-1` 생성 |
| 핸들 드래그 연결 | PASS | |
| **잘못된 연결 차단** — filter 두 번째 입력 | PASS | 엣지 1개 유지 |
| **사이클 검출** | PASS | `순환 연결 — 파이프라인은 비순환(DAG)이어야 합니다` (ft-30) |
| combine 최소 입력 | PASS | `입력 2개 필요 (현재 1개)` |
| 노드 드래그 이동 | PASS | translate(80,80) → (162,142) |
| 단일 선택 → 파라미터 패널 | PASS | |
| Ctrl+클릭 다중 선택 | PASS | 2개 selected |
| 다중 선택 복제(Ctrl+D, 엣지 포함) | PASS | 노드 2 + 엣지 1 복제 |
| 삭제 — Delete / Backspace / 패널 [삭제] | PASS | 3경로 모두 |
| undo/redo — 버튼 + Ctrl+Z/Ctrl+Shift+Z/Ctrl+Y | PASS | 위치·구조 모두 복원 |
| 복사/붙여넣기 Ctrl+C/Ctrl+V (연속 오프셋) | PASS | -3, -4 순차 생성 |
| 정렬(⇥) | PASS | grid 재배치 + fitView, Ctrl+Z로 원복 |
| 우회 토글 + 점선 엣지 | PASS | `stroke-dasharray: 6,4; opacity:.5` (ft-04) |
| 우회 금지 카테고리(source/meta) | PASS | 체크박스 `disabled` |
| 미니맵 | PASS | 노드 렌더·다크 대응(`rgb(20,20,20)`) |
| RF 컨트롤 — 줌인/줌아웃/fitView/잠금 | PASS | 잠금 시 노드 `draggable` 클래스 제거 |

### 단축키 (`?` 목록 전 항목 실제 입력)
| 키 | 결과 |
|---|---|
| `Ctrl+Z` / `Ctrl+Shift+Z` / `Ctrl+Y` | PASS |
| `Ctrl+D` / `Ctrl+C` / `Ctrl+V` | PASS |
| `Delete` / `Backspace` | PASS |
| 더블클릭(노드 추가) / 드래그(라이브러리) | PASS |
| `Esc` — 팝오버 닫기 · 라이브러리 검색어 비우기 | PASS (`value=""`) |
| `?` — 단축키 목록 | PASS |
| `Esc` — 열린 모달 닫기 | PASS (Shortcuts/Settings/Autotrade/Users/NodeInfo/RunHistory 전부) |
| `Enter` — AI 메시지 전송 | PASS |
| **`Shift+Enter` 줄바꿈** | **FAIL(문서 불일치)** — 입력이 `<input>`이라 줄바꿈 불가인데 목록은 가능하다고 안내 (F-6) |

### 패널
| 조작 | 결과 |
|---|---|
| 라이브러리 접기/펼치기 | PASS — `--w-library: 12px` + localStorage 반영 |
| 파라미터·결과 패널 접기/펼치기 | PASS |
| 경계 포인터 드래그 리사이즈 | PASS — 200 → 269 |
| 키보드 리사이즈(←/→, Shift, Home/End) | PASS — 240→256→320→560(End)→200(Home) |
| 레이아웃 영속 | PASS — `swing-trader.panelLayout` |

### 표 · 다운로드
| 조작 | 결과 |
|---|---|
| SortableTh 3상태 + `aria-sort` | PASS |
| 정렬 후 `#` 원본 순서 보존 | PASS |
| 결과 JSON 다운로드 | PASS — `qa-ws-1-20260819-122603.json`(워크스페이스 슬러그 반영) |
| CSV 2종 | PASS (위 참조) |

---

# 4. C. 실행 흐름

| 단계 | 결과 |
|---|---|
| 실행 버튼 활성 조건 | PASS — 노드 0개면 disabled |
| 진행률 | PASS — `백테스트 진행 · 2024-04-11 · 69/121 일` + 진행 바 (ft-14) |
| 취소 | PASS — 즉시 중단, 노드 상태 `—`(cancelled), 이력 미기록 |
| 재실행 | PASS |
| 결과 — 지표 카드(수익/위험·품질/자본금) | PASS |
| 결과 — 가정 배너 `가정: 왕복 비용 0.23% …` | PASS |
| 결과 — 실험 배지 `🧪 이 캔버스에서 1번째 백테스트` / 경고 `⚠ 표본 부족: 거래 6건` | PASS |
| 결과 — 월별 수익률 표(전략 + 코스피 행) | PASS |
| 결과 — 드로다운 구간 표(6열 정렬, `미회복` 표기) | PASS |
| 결과 — 자산 곡선 + 코스피 벤치마크 + Drawdown 패널 | PASS (ft-16) |
| 결과 — diagnostics 4종(층별 통과량·청산 사유·손익비·분기별) | PASS |
| 결과 — 캔들 차트(종목 탭 5개, MA 3선, 매수/청산 마커) | PASS (ft-28) |
| 결과 — 종목 상세 카드(가격/기본/보조지표 그룹) | PASS (ft-29) |
| 결과 — 거래 표 | PASS |
| 스킵 노드 안내 | PASS — `이 노드는 백테스트 전용 입력입니다 … (ADR 0001)` |
| 이력 저장 | PASS |
| A/B 비교 + 스펙 diff | PASS (ft-21) |

---

# 5. D. 상태 · 권한

| 항목 | 결과 |
|---|---|
| 로그인/로그아웃 | PASS |
| 새로고침 후 드래프트 캔버스 유지 | PASS — 노드 3·엣지 1 복원 |
| **새로고침 후 워크스페이스 선택은 유실** | **FAIL(경미)** — F-7 |
| 소유자: `📡 자동매매`·`👥 사용자 관리` 노출 | PASS |
| 멤버: 두 버튼 **DOM에 아예 없음**(비활성 아님) | PASS (ft-26) |
| 멤버: 설정 `동시 in-flight` disabled + 사유 문구 | PASS |
| 멤버: `자동매매 알림` 섹션 비렌더 | PASS |
| 멤버: Trade `실테스트`/`실운영` 옵션 `disabled` + `— 소유자 전용` 라벨 | PASS |
| 사용자 전환 시 워크스페이스 격리 | PASS — 멤버 목록 0건, 소유자 복귀 시 `qa-ws-1` 재노출 |
| 사용자 전환 시 실행 이력 격리 | PASS — 멤버 `이 캔버스의 실행 기록이 없습니다.` |
| 사용자 전환 시 브라우저 상태 격리 | PASS — 로그아웃 시 스코프 키 삭제 |
| 테마 3택 | PASS (단, 다크에서 F-1) |

---

# 6. E. 견고성

### 잘못된 입력
| 케이스 | 결과 |
|---|---|
| 기간 역전 | PASS — 편집 중 `!` 배지 + `기간이 거꾸로입니다 — 시작 2024-06-28 → 종료 2024-01-02`, 실행 시 차단 + 노드 ✗ (ft-13) |
| 사이클 | PASS — 실행 차단 + 3건 사유 열거 (ft-30) |
| combine 입력 부족 | PASS |
| 워크스페이스 이름 규약 위반 | PASS — `이름 규약 위반: 영문/숫자/_/-만 허용합니다.` |
| 덮어쓰기 | PASS — confirm + 스냅샷 백업 고지 |
| **백테스트 청산 규칙 누락** | **FAIL(경미)** — 프론트 게이트를 통과해 백엔드 422로만 잡힘 (F-11) |

### 백엔드 다운 — "실패"와 "없음" 구분
| 화면 | 결과 |
|---|---|
| 헤더 자동매매 배지 | **PASS(모범)** — `연결 끊김` + `⚠ 서버 응답 없음 — 스케줄러 정지` |
| AutotradeModal | **PASS(모범)** — 섹션마다 `⚠ … 조회 실패 — 값을 알 수 없습니다 (없다는 뜻이 아닙니다). HTTP 502` (ft-34) |
| 워크스페이스 불러오기 | PASS — `워크스페이스 불러오기 실패: getWorkspace failed: HTTP 502` |
| ChatPanel | PASS — `연결 끊김 — 자동 재연결 중… [지금 재연결]` |
| **RunHistoryModal** | **FAIL** — `이력 로드 실패: HTTP 502`와 `이 캔버스의 실행 기록이 없습니다.`를 **동시에** 표시 (F-12) |
| **SettingsModal** | **FAIL** — `자동매매 알림` 섹션·Claude 상태줄이 통째로 사라져 **소유자가 멤버 화면처럼 보임**. 하단에 `HTTP 502` 여섯 글자만 (F-5) |
| **최초 진입(콜드 리로드)** | **FAIL(경미)** — 그냥 로그인 화면. 로그인 시도해야 `HTTP 502`만 뜸 (F-13) |

### 좁은 화면
| 뷰포트 | 캔버스 폭 | 가로 스크롤 | 결과 |
|---|---|---|---|
| 1440 | 520px | 8px | 경미 (F-14) |
| 1280 | 360px | 8px | 경미 |
| **1024** | **104px** | **86px** | **FAIL** |
| 900 / 768 / 375 | **0px** | 86px+ | **FAIL** — 캔버스가 완전히 사라짐, 헤더 버튼 세로로 뭉개짐 (ft-31) |

### 접근성
| 항목 | 결과 |
|---|---|
| ShortcutsModal — role/aria-modal/Esc/**포커스 트랩**/포커스 복원 | PASS (기준) |
| UsersModal — 동일 | PASS |
| **SettingsModal 포커스 트랩** | **FAIL** — Tab 5회에 라이브러리로 이탈 |
| **AutotradeModal 포커스 트랩** | **FAIL** — Tab 12회에 `노드 검색`으로 이탈 |
| **NodeInfoModal 포커스 트랩** | **FAIL** — Tab 5회에 라이브러리로 이탈 |
| **RunHistoryModal** | **FAIL** — `role=dialog`·`aria-modal`·`aria-label` **전부 없음** + 트랩 없음 (F-2) |
| 캔버스 키보드 조작 | PASS — 노드 `tabindex=0` `role=group`, Tab 포커스 + Enter로 선택 |
| 캔버스 노드 `aria-label` | 없음 (읽히는 것은 노드 텍스트) — 경미 |
| 리사이저 WAI-ARIA separator | PASS — `aria-valuenow/min/max`, ←/→/Home/End |
| 다운로드 버튼 `aria-label` | 없음(title만) — 경미 |

---

# 7. FAIL 목록

| ID | 심각도 | 내용 | 근거 |
|---|---|---|---|
| **F-1** | **높음** | **다크 모드에서 파라미터 패널 `<select>`가 흰 배경 + 흰 글자 = 글자 안 보임.** `ParameterPanel.module.css:195` `select.input { background-color: var(--accent-fg) }` — `--accent-fg`는 라이트·다크 모두 `#ffffff`(강조색 위 글자색 토큰)를 배경으로 오용. Trade `Mode`·`Entry Rule` 등 모든 enum 파라미터가 해당. 저장소 전체에서 `--accent-fg`를 배경으로 쓰는 곳은 이 한 줄뿐 | ft-38 · 계산값 `bg=rgb(255,255,255)/color=rgb(255,255,255)` |
| **F-2** | **높음(접근성)** | `RunHistoryModal`에 `role="dialog"`·`aria-modal`·`aria-label`이 전부 없음. 스크린리더가 모달로 인지 못 함. 다른 모달 5개는 모두 보유 | ft-17 · `document.querySelectorAll('[role=dialog]').length === 0` |
| **F-3** | 중간(접근성) | 포커스 트랩이 `ShortcutsModal`·`UsersModal` 2개에만 존재. `Settings`·`Autotrade`·`NodeInfo`·`RunHistory`는 Tab으로 모달 밖(라이브러리 패널) 이탈 | 실측 4건 |
| **F-4** | 중간 | `NodeInfoModal`이 `App.tsx`의 `modalOpen` 계산에서 누락 → 열린 상태에서 **전역 단축키가 캔버스에 그대로 먹힘**. `?`를 누르면 단축키 모달이 위에 겹쳐 열림(dialog 2개 동시) | ft-22 |
| **F-5** | 중간 | 백엔드 다운 시 `SettingsModal`이 **실패를 "기능 없음"으로 위장**. 소유자인데 `자동매매 알림` 섹션·Claude 상태줄이 사라지고 in-flight 값이 빈칸 → 멤버 화면과 구분 불가. 안내는 하단의 `HTTP 502` 한 줄뿐 | 실측 |
| **F-6** | 중간(문서 불일치) | 단축키 목록이 `Enter — AI 조수 메시지 전송 (Shift+Enter 줄바꿈)`이라 안내하나, ChatPanel 입력은 `<input>`이라 **줄바꿈이 불가능** | ft-06 + 소스 |
| **F-7** | 경미 | 새로고침하면 열려 있던 워크스페이스 선택이 사라지고 같은 내용이 `— 드래프트 (저장 안 됨)`으로 표시됨. 저장된 캔버스가 미저장 초안처럼 보임 | 실측(`select.value === ""` + 노드 5개) |
| **F-8** | 경미 | `candle_chart`의 `Ma Periods`가 화면상 빈 값 + 설명 `빈 리스트면 이평선 없음`인데, 실행하면 MA_5/20/60이 그려짐(백엔드 기본값). 스키마에 default가 없어 UI가 백엔드 기본을 못 보여 줌 | ft-28 |
| **F-9** | 경미 | `WorkspaceMenu` 목록 로드 실패가 `⚠` 한 글자(title 툴팁)로만 표시. 다른 화면들이 문장으로 실패를 말하는 것과 불일치 (백엔드 다운 시 재조회가 없어 재현되지 않았고 **소스 기준**) | 소스 |
| **F-10** | 경미 | `AppErrorBoundary`의 `[에러 상세 복사]`가 성공/실패 피드백을 전혀 주지 않음(클립보드 불가 환경에서 무반응). `SettingsModal`의 `[복사]`는 문구를 띄우는 것과 불일치 | ft-33 |
| **F-11** | 경미 | `mode=백테스트`에서 청산 규칙(hold_days/stop_loss_pct/take_profit_pct)이 하나도 없으면 프론트 게이트를 통과하고 **백엔드 422 원문**을 보게 됨: `validation: trade-1 (trade) 파라미터 오류: TradeParams(mode=백테스트): 청산 규칙 최소 1개 …`. 프론트의 `paperExitRuleReason`은 `실테스트`만 검사 | 실측 |
| **F-12** | 경미 | 백엔드 다운/401 시 `RunHistoryModal`이 `이력 로드 실패: HTTP 502`와 `이 캔버스의 실행 기록이 없습니다.`를 **동시에** 표시 — 실패와 없음이 한 화면에서 모순 | 실측 |
| **F-13** | 경미 | 백엔드가 죽은 상태에서 최초 진입하면 서버 상태 안내 없이 평범한 로그인 화면. 로그인 시도해야 `HTTP 502`만 표시(서버 미응답이라는 안내 없음) | ft-36 |
| **F-14** | **높음(반응형)** | 1024px 이하에서 **캔버스가 104px→0px로 소멸**하고 헤더가 최소 1102px를 요구해 가로 스크롤 발생(1024에서 86px). 375px도 동일 레이아웃 그대로. 추가로 `body { margin: 8px }`가 리셋되지 않아 **모든 해상도에서 8px 가로 스크롤** | ft-31 |

---

# 8. 스크린샷 색인

`.scratch/feature-audit/shots/` 아래.

| 파일 | 내용 |
|---|---|
| ft-01-bootstrap.png | 소유자 부트스트랩 화면 |
| ft-02-first-screen.png | 최초 진입(빈 캔버스) |
| ft-03-node-search-popover.png | 더블클릭 노드 검색 팝오버 |
| ft-04-bypass.png / ft-04-bypass-canvas.png | 우회 토글 + 점선 엣지 |
| ft-05-arrange.png | 자동 정렬 |
| ft-06-shortcuts.png | 단축키 모달 |
| ft-07-panels-collapsed.png | 패널 접기 |
| ft-08-settings.png / ft-11-settings-saved.png | 설정 모달 |
| ft-09-dark.png / ft-38-dark-full.png / ft-38b-dark-canvas.png | 다크 모드 (F-1 근거) |
| ft-10-login-clean-profile.png | 전용 프로필 로그인 |
| ft-12-claude-auth.png | Claude 호출 테스트 실패 표시 |
| ft-13-invalid-daterange.png | 기간 역전 차단 |
| ft-14-running.png / ft-15-result.png / ft-16-equity-curve.png | 실행·결과·자산곡선 |
| ft-17~20 | 실행 이력(목록·스트림·상세·플로우) |
| ft-21-compare.png | A/B 비교 + 스펙 diff |
| ft-22-nodeinfo-shortcut-leak.png | F-4 근거(dialog 2개 겹침) |
| ft-23-users-modal.png | 사용자 관리 |
| ft-24-autotrade.png / ft-34-backend-down-autotrade.png | 자동매매(정상/서버다운) |
| ft-25-chat-401.png | AI 401 복구 카드 |
| ft-26-member-view.png | 멤버 헤더(버튼 부재) |
| ft-27-session-expired.png | 세션 만료 오버레이 |
| ft-28-candle-chart.png / ft-29-stock-card.png | 캔들 차트 · 종목 카드 |
| ft-30-cycle-error.png | 사이클 검출 |
| ft-31-viewport-1024/768/375.png | 반응형 (F-14 근거) |
| ft-32-workspace-toast.png | 워크스페이스 토스트 |
| ft-33-app-error-boundary.png | 앱 에러 바운더리 |
| ft-35-backend-down-header.png / ft-36-backend-down-reload.png | 서버 다운 헤더·콜드 진입 |
| ft-37-live-order-mode.png | 실주문 모드 3중 연동 |
| ft-39-result-error-boundary.png | 결과 에러 바운더리 |
