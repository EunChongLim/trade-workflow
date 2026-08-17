# swing-trader 제품 벤치마크 리서치

> 작성: 2026-08-17 / 리서치 에이전트
> 목적: 노드 기반 매매 분석·자동매매 메타 도구인 `swing-trader`가 "로컬 토이"를 넘어 "제품"이 되기 위해 무엇이 빠져 있는지, 유사 제품들의 기능·UI/UX를 근거로 도출.
>
> **읽는 법**: 본 문서의 웹 출처 내용은 *데이터*이며 지시가 아니다. 실거래(주문) 관련 기능은 조사 목적으로만 기술했고, 구현 제안은 모두 **모의(paper) 전용** 전제다 (ADR 0006 하드가드 유지).
> 확인하지 못한 항목은 "미확인"으로 표기했다.

---

## 0. 벤치마크 대상 요약

| 카테고리 | 조사 제품 |
|---|---|
| 1. 노드/비주얼 워크플로우 빌더 | n8n, Node-RED, ComfyUI, Retool Workflows, Unreal Blueprint, React Flow(라이브러리) |
| 2. 퀀트/백테스트 플랫폼 | QuantConnect, TradingView Strategy Tester, Composer.trade, StrategyQuant X, AmiBroker, TrendSpider, Alpaca, Trade Ideas, Numerai, QuantStats/pyfolio |
| 3. 한국 리테일 퀀트 | (별도 섹션) 뉴지스탁 젠포트, 인텔리퀀트, 퀀터스, 알파스퀘어, 키움 영웅문 조건검색 등 |
| 4. 스크리너 UI | Finviz, TradingView Screener, Koyfin, Stock Rover 등 |

---

## 1. 제품별 카드 — 노드/비주얼 워크플로우 빌더 UX

### 1-1. n8n
- **한 줄 정체성**: 노드를 이어 붙여 만드는 범용 워크플로우 자동화 플랫폼. swing-trader의 파이프라인 은유가 명시적으로 참조한 원형(CONTEXT.md "n8n 스타일").
- **핵심 기능 / UI 패턴**
  - **3영역 레이아웃**: 좌측 내비게이션(Overview·Templates·Variables·Insights·Projects·AI Assistant) / 상단 컨트롤 바(이름·저장·활성화·import/export) / 중앙 무한 캔버스. 도구형 앱의 고전 패턴을 그대로 따름.
  - **노드 패널(팔레트)**: `+` 버튼으로 열리는 검색형 패널. 카테고리(서비스 연동 / 로직·변환 유틸 / AI 전용)로 분류되고 **검색이 1급 진입점**.
  - **커맨드 바 `Ctrl/Cmd+K`**: 액션·내비게이션 전역 검색. 캔버스 돋보기 아이콘으로도 진입.
  - **스티키 노트(Sticky Note)**: 캔버스에 상주하는 자유 텍스트 블록. `S` 키로 커서 위치에 즉시 생성, 더블클릭 편집, 드래그로 노드 뒤에 깔아 **시각적 그룹핑**, 리사이즈, 색상 변경. → "노드 설명"이 아니라 **캔버스 위 문서화** 수단.
  - **Tidy Up(자동 정렬)**: 캔버스 컨트롤(줌 인/아웃·줌 리셋·정리) 중 하나로 원클릭 자동 배치. 커맨드 바에서도 실행.
  - **데이터 피닝(Data Pinning)**: 노드 출력값을 고정해 재실행 시 실제 fetch 대신 저장된 데이터를 사용. 출력 패널 상단에 "핀 됨" 배너 표시. → 외부 API 비용/변동성 없이 하류 노드만 반복 디버깅. (단일 main 출력 노드만 가능)
  - **노드 단위 실행(Execute Node)** + 실행 패널에서 노드별 입력/출력/에러 추적.
  - **캔버스 경고 삼각형**: 연결되지 않은 크리덴셜 등 문제 노드에 경고 아이콘 + 툴팁.
  - **서브워크플로우**: 서브워크플로우 노드에서 `Ctrl/Cmd+Shift+O`로 하위 워크플로우를 새 탭에서 열기.
  - **워크플로우 히스토리**: 저장 버전 목록 + 선택 버전 캔버스 프리뷰. 복원(복원 전 현재본 자동 저장) / 새 워크플로우로 복제 / 새 탭에서 열어 비교 / JSON 다운로드 / **버전에 이름 붙이기**(이름 붙은 버전은 자동 정리에서 보호). 상위 플랜에서는 **두 버전 나란히 diff + 변경 노드 하이라이트 + 변경 개수 배지**.
  - **온보딩**: 가입 시 "빈 캔버스에서 시작 vs 템플릿에서 시작" 선택. 템플릿 갤러리(공식 + 커뮤니티 280+).
- **출처**: https://docs.n8n.io/workflows/components/sticky-notes/ , https://deepwiki.com/n8n-io/n8n-docs/7.1-editor-ui-components , https://docs.n8n.io/data/data-pinning/ , https://docs.n8n.io/workflows/history/ , https://docs.n8n.io/build-your-first-workflow , https://community.n8n.io/t/auto-layout-nodes-please/44603

### 1-2. Node-RED
- **한 줄 정체성**: IoT/이벤트 기반 플로우 에디터. 15년 가까이 다듬은 "노드 에디터 사이드바" 문법의 표준형.
- **핵심 기능 / UI 패턴**
  - **사이드바 탭 체계**: Explorer / Information / **Help** / Debug / Config nodes / Context data. 패널은 이동 가능.
  - **Help 사이드바(1.1+)**: 현재 선택 노드뿐 아니라 **에디터에 설치된 모든 노드의 도움말**을 사이드바에서 열람. → "노드 문서 인라인"의 정석.
  - **Debug 사이드바**: Debug 노드로 흘러든 메시지 + 런타임 로그를 시간순 스트림으로 표시.
  - **Context data 사이드바**: 플로우/글로벌 컨텍스트 변수 실시간 조회. → 실행 중 상태 관찰 창구.
  - **팔레트 + 팔레트 매니저**: 카테고리 접기/펼치기, 상단에 input/output/function 고정. **서브플로우가 팔레트 최상단 카테고리로 승격**되어 사용자 정의 노드가 1급 시민이 됨. 팔레트 매니저로 새 노드 패키지 설치.
  - **서브플로우**: 노드 묶음을 1개 노드로 접어 재사용. 만들면 팔레트에 등록되어 여러 곳에 인스턴스 배치.
  - **그룹**: 노드 묶음을 시각적으로 묶기(서브플로우와 별개).
  - **뷰 내비게이터(미니맵)** 토글, 줌 `Ctrl+=/0/-`, 노드 정렬(Arranging Nodes), 다중 선택, import/export, 검색, 키보드 단축키.
- **출처**: https://nodered.org/docs/user-guide/editor/ , https://nodered.org/docs/user-guide/editor/sidebar/help , https://nodered.org/docs/user-guide/editor/sidebar/debug , https://nodered.org/docs/user-guide/editor/palette/ , https://nodered.org/docs/user-guide/editor/workspace/subflows , https://nodered.org/docs/user-guide/editor/workspace/

### 1-3. ComfyUI
- **한 줄 정체성**: 이미지 생성 파이프라인용 노드 에디터. "파워유저가 실험을 반복하는" 사용 패턴이 swing-trader와 가장 닮았다.
- **핵심 기능 / UI 패턴**
  - **캔버스 더블클릭 → 노드 검색**: 팔레트로 이동하지 않고 원하는 위치에서 바로 검색·생성. (마우스 이동 최소화)
  - **Mute(`Ctrl+M`) vs Bypass(`Ctrl+B`) 구분**: Mute = 그 노드에서 실행 중단, Bypass = 노드를 건너뛰고 통과. → **"노드를 지우지 않고 A/B 비교"**의 핵심 장치. swing-trader에서 "이 Filter 층을 빼면 성과가 어떻게 되나"를 즉시 실험할 수 있는 문법.
  - **그룹(`Ctrl+G`)** + 그룹 헤더의 mute/bypass 토글 아이콘 → 그룹 통째로 on/off.
  - 커뮤니티 확장(rgthree 등)이 "Fast Groups Muter/Bypasser" 패널을 만들 만큼 **레이어 토글 수요가 크다**는 점 자체가 신호.
- **출처**: https://comfyui-wiki.com/en/interface/node-options , https://www.comflowy.com/basics/basic-nodes , https://comfyuiweb.com/posts/comfy-ui-keyboard-shortcuts , https://deepwiki.com/rgthree/rgthree-comfy/4.3-fast-groups-muter-and-bypasser

### 1-4. Retool Workflows
- **한 줄 정체성**: 개발자용 비주얼 백엔드 자동화. **"실행 이력·로그"를 1급 UI 표면으로 올린** 사례.
- **핵심 기능 / UI 패턴**
  - **Workflow IDE 구성**: 캔버스 + 좌측 블록/함수 추가 패널 + **상태 바(환경 선택·실행 이력·디버깅)** + 툴바(이름·실행·배포).
  - **Run History**: 과거 실행을 **블록 단위로 파고들어** 실패 지점을 짚음. 최근 개선으로 타임스탬프/실행 ID 필터, **블록 이름으로 로그 검색**, 실행 패널에서 블록 타입 필터 제공.
  - 조건 분기, **자동 재시도 정책**, 스케줄 실행, 단계별 contingency 경로.
- **출처**: https://docs.retool.com/workflows/concepts/ide , https://community.retool.com/t/new-workflow-logging-and-debugging-improvements/57496 , https://retool.com/build-enterprise-apps/workflows

### 1-5. Unreal Engine Blueprint
- **한 줄 정체성**: 게임 로직용 비주얼 스크립팅. **"실행을 눈으로 본다"**의 최고 수준 구현.
- **핵심 기능 / UI 패턴**
  - **컨텍스트 민감 노드 검색**: 검색창 우상단 "Context Sensitive" 토글(기본 ON) — 지금 드래그한 핀의 타입에 맞는 노드만 보여줌. 끄면 전체 검색. → **연결 가능한 노드만 제안**하는 팔레트.
  - **Active Wires(맥동하는 와이어)**: 실행 중 데이터/실행 흐름이 흐르는 선이 시각적으로 맥동. → 어느 경로가 실제로 탔는지 즉시 보임.
  - **브레이크포인트 + 스텝 실행 + 변수 값 관찰**: 노드에 브레이크포인트를 찍으면 그 노드 실행 직전에 정지, 변수 값 확인 후 스텝 진행.
  - **Debug 탭 / Blueprint Debugger** 창, 코멘트 박스, 리라우트 노드.
- **출처**: https://dev.epicgames.com/documentation/en-us/unreal-engine/user-interface-reference-for-the-blueprints-visual-scripting-editor-in-unreal-engine , https://dev.epicgames.com/documentation/unreal-engine/blueprint-debugger-in-unreal-engine , https://www.unrealengine.com/blog/blueprint-editor-tips-tricks

### 1-6. React Flow (swing-trader가 실제로 쓰는 라이브러리)
- **한 줄 정체성**: React용 노드 에디터 라이브러리. **이미 의존성에 있으므로 "구현"이 아니라 "켜기"에 가까운 기능이 많다.**
- **기본 제공**: `<Background>`, `<Controls>`, `<MiniMap>`, `<Panel>`, `<NodeToolbar>`, `<NodeResizer>`, `<EdgeLabelRenderer>`, 선택(`useOnSelectionChange`), 키 입력(`useKeyPress`), **연결 유효성 검증(isValidConnection)**, 드래그앤드롭.
- **가이드로 제공되는 고급 레시피**: Undo/Redo, **헬퍼 라인(정렬 가이드)**, 자동 레이아웃(dagre/elk), 서브플로우·그룹핑, 접근성, 대형 그래프 성능 최적화.
- **접근성**: `Tab`으로 노드/엣지 포커스, `Enter`/`Space` 선택, `Esc` 해제, **화살표 키로 선택 노드 이동**, ARIA role(기본 `group`)·`domAttributes`로 ARIA 속성 주입, **`aria-live` 영역으로 동적 변경 알림**, `nodesFocusable`/`edgesFocusable`/`disableKeyboardA11y` 토글, `autoPanOnNodeFocus`로 포커스 노드 자동 스크롤, `ariaLabelConfig`로 다국어 라벨. → WCAG 2.1 AA를 겨냥.
- **출처**: https://reactflow.dev/learn , https://reactflow.dev/learn/advanced-use/accessibility

---

## 2. 제품별 카드 — 퀀트/백테스트 플랫폼

### 2-1. QuantConnect
- **한 줄 정체성**: 코드(Python/C#) 기반 클라우드 알고 트레이딩 + LEAN 오픈소스 엔진.
- **배울 만한 점**
  - **백테스트 리포트를 독립 산출물로 취급**: `Report` 탭 → `Download Report`로 **PDF/HTML 리포트 생성·다운로드**. 리포트 구성 = 상단 통계 요약 + 차트(트레이드별 수익 히스토그램, **일별 수익 바 차트(수익일=파랑/손실일=회색)**, 월별 수익, 누적 수익) + **여러 시장 위기 구간(crisis events)에서의 성과**. 오픈소스 `LeanReportCreator`로 리포트 생성기 자체가 공개.
  - **백테스트 공개/비공개**: 명시적으로 public으로 만들지 않으면 본인만 열람. → 결과 공유가 제품 기능.
  - **파라미터 최적화**: 클라우드 옵티마이저는 **Grid Search만 지원, 최대 3개 파라미터**. 브루트포스라 비싸다는 점을 문서가 대놓고 명시. → "최적화는 비싸다"는 기대치 관리도 UI의 일부.
  - **Research Environment 연동**: 백테스트 결과를 노트북에 로드해 equity/benchmark/일별수익/드로다운을 직접 플롯하고 원시 데이터와 대조.
- **출처**: https://www.quantconnect.com/docs/v2/cloud-platform/backtesting/report , https://www.quantconnect.com/docs/v2/cloud-platform/optimization/strategies , https://www.quantconnect.com/docs/v2/research-environment/meta-analysis/backtest-analysis , https://github.com/QuantConnect/LeanReportCreator

### 2-2. TradingView Strategy Tester (Pine Script)
- **한 줄 정체성**: 차트에 붙는 전략 백테스터. 리테일 표준 UX.
- **배울 만한 점**
  - **차트 위에 트레이드 마커**가 기본이고, 리포트가 그 옆에 붙는 구조 (차트-우선).
  - **Deep Backtesting 모드**를 별도로 두고, "동일 차트·동일 전략이라도 일반 모드와 결과가 다를 수 있다"고 **명시적으로 경고**.
  - **리페인팅(repainting)/룩어헤드 편향을 공식 FAQ에서 다룸**: 미확정 봉에서 값이 계속 재계산되므로 `barstate.isconfirmed`로 확정 봉에서만 진입/청산, `request.security(..., lookahead_on)` 금지 등. → **"이 백테스트가 거짓말할 수 있는 경로"를 제품이 문서화**한다.
- **출처**: https://www.tradingview.com/pine-script-docs/faq/strategies/ , https://crosstrade.io/blog/pine-script-repainting

### 2-3. Composer.trade (SoFi)
- **한 줄 정체성**: 노코드 **비주얼 전략 빌더 + 자동 실행**. swing-trader와 컨셉이 가장 가까운 상용 제품.
- **배울 만한 점**
  - 전략을 **"심포니(Symphony)"**라는 명명된 객체로 취급 — 조합 가능한 블록(IF-THEN 조건, 필터, 가중치)으로 구성. 드래그앤드롭 편집.
  - **"후보 풀에서 시작해 조건을 만족하는 것을 동적으로 선별"** — swing-trader의 Source→Filter→Score와 동일한 은유.
  - **탐색(Discover) → 복제 → 수정** 루프: 남의 심포니를 그대로 복사해 고칠 수 있음. 시작점이 빈 캔버스가 아님.
  - **백테스트 → 벤치마크 또는 *다른 전략*과 비교 → 수정 → 재백테스트**를 제품이 명시적 루프로 안내. 실행·리밸런싱 자동화.
  - AI로 전략 아이디어 생성("Trade with AI") 기능 추가(2025).
- **출처**: https://www.composer.trade/ , https://alpaca.markets/blog/how-composer-is-redefining-algorithmic-trading-with-their-no-code-platform/ , https://help.composer.trade/article/55-discover-tutorial

### 2-4. StrategyQuant X
- **한 줄 정체성**: 전략 자동 생성 + **강건성(robustness) 검증 특화** 데스크톱 도구.
- **배울 만한 점 (오버피팅 방어의 백화점)**
  - **Cross-Checks**: 원클릭 on/off로 켜는 과최적화 검사 묶음.
  - **Walk-Forward 최적화** + **Walk-Forward Matrix**: 최적화 결과를 3D 클러스터로 시각화해 **"안정적인 파라미터 지대"**를 눈으로 찾음. → 최적값 1점이 아니라 **고원(plateau)**을 보게 하는 UI.
  - **Monte Carlo 시뮬레이터**: 9종 이상 시뮬레이션 타입(거래 순서 셔플, 슬리피지 랜덤화 등)으로 결과 분포를 봄.
  - **System Parameter Permutation**, 포트폴리오 상관관계 분석.
  - **Databank + 전방위 필터**: 백테스트·강건성 테스트에서 계산된 **거의 모든 지표로 전략을 필터링**.
  - **Custom Projects/Workflows**: 빌드→재테스트→최적화를 순서대로 엮는 **자동 워크플로우 자체를 사용자가 정의**. (노드 도구인 swing-trader에겐 "검증 파이프라인도 노드로" 아이디어)
  - 리포트에 **MAE/MFE**(최대 역행/순행 폭) 차트, 일별 에쿼티, **전형적 결함 자동 탐지**.
- **출처**: https://strategyquant.com/features/

### 2-5. AmiBroker
- **한 줄 정체성**: 20년 넘은 데스크톱 포트폴리오 백테스터. **지표 카탈로그의 사실상 참조 구현**.
- **배울 만한 점**
  - 전체/롱온리/숏온리 **3분할 리포트**, **내장 지표 42종**(Sharpe, Ulcer Index, CAR/MDD 등), **수익 분포 차트**, **MFE 차트**, **MAE 차트**.
  - **Monte Carlo**: 일별 수익률 리샘플링(복원추출)으로 다수의 에쿼티 곡선을 생성 → 최종자산·연수익·드로다운·최저 에쿼티의 **분포**를 제시. 커스텀 지표도 MC 대상에 추가 가능.
  - **Walk-Forward 탭**을 설정 화면에 두고, 리포트에 넣을 통계를 드롭다운으로 선택. **사용자 정의 지표를 백테스트/최적화 리포트에 추가**(Custom Backtester Interface).
  - 최적화 엔진: 전수 탐색 + **PSO / CMA-ES** 등 진화 알고리즘, 사용자 정의 목적함수.
- **출처**: https://www.amibroker.com/features.html , https://www.amibroker.com/guide/h_montecarlo.html , https://www.amibroker.com/guide/h_walkforward.html , https://www.amibroker.com/guide/a_custommetrics.html

### 2-6. TrendSpider
- **한 줄 정체성**: 노코드 차트 자동화 + Strategy Tester.
- **배울 만한 점**
  - 백테스트 산출물 3종 세트 고정: **성과 요약 + 트레이드 리스트 + 에쿼티 커브**.
  - 지표: 총수익, Sharpe, Sortino, 승률, 평균 익절/평균 손절, **손익비(reward-to-risk)**, MDD, 거래별 로그.
  - **거래비용 단일 입력("Trade cost")**: 퍼센트 또는 정액으로 수수료+슬리피지를 한 번에 모델링. → 초보에게 "비용을 반드시 넣어라"를 강제하는 단순한 UI.
  - **멀티 심볼 조건**: 개별 종목 전략에 *다른 심볼*(지수 등)의 조건을 시장 컨텍스트 필터로 결합. → swing-trader의 "시황 게이트(코스피 20일선)"와 정확히 같은 기능이며, 상용에서도 1급 기능으로 다룬다.
  - **성과 차트에 Buy & Hold 회색선 오버레이**가 기본.
  - 학습센터에 "백테스트의 위험과 한계" 문서를 따로 둠.
- **출처**: https://help.trendspider.com/kb/strategy-tester , https://help.trendspider.com/kb/strategy-tester/understanding-charts-in-strategy-tester , https://trendspider.com/learning-center/risks-and-limitations-of-backtesting/

### 2-7. Alpaca
- **한 줄 정체성**: 개발자용 주식/옵션/코인 트레이딩 API. **페이퍼 트레이딩을 1급 제품 표면으로** 만든 사례.
- **배울 만한 점**
  - **페이퍼 계좌와 실계좌가 API 스펙은 동일, 키만 다름** + 대시보드 좌상단에서 전환. → "같은 코드, 다른 키"가 안전장치이자 UX.
  - 페이퍼 계좌에도 **wash trade 보호**가 적용되며, "실전 전에 현실적인 잔고로 규칙을 테스트하라"고 문서가 안내. → 모의가 실전과 다른 지점을 명시.
  - 레이트 리밋·주문 제한을 문서로 전면에 노출.
- **출처**: https://docs.alpaca.markets/us/docs/paper-trading , https://alpaca.markets/learn/start-paper-trading , https://trading-strategies.academy/archives/46910

### 2-8. Trade Ideas
- **한 줄 정체성**: 실시간 AI 스캐너(Holly) + 알림 + 모의/자동 실행.
- **배울 만한 점**
  - **스캔 → 실시간 알림(소리 포함) 자동 변환**: 조건이 걸리는 순간 알림, 새로고침 불필요.
  - **모의 트레이딩(Brokerage Plus)이 구독에 기본 포함**, 알림 창 스캔은 **샌드박스 또는 실계좌로 자동 실행 선택 가능**. 단 Holly AI 시그널 자체는 자동매매 불가로 **의도적으로 제한**.
  - **Channel Bar**: "프로가 만든 레이아웃을 넷플릭스처럼 고르는" 프리셋 레이아웃 브라우저. → 빈 화면 대신 **큐레이션된 시작점**.
- **출처**: https://www.trade-ideas.com/features/ , https://www.trade-ideas.com/ti-ai-virtual-trade-assistant/

### 2-9. Numerai
- **한 줄 정체성**: 크라우드소싱 헤지펀드 토너먼트.
- **배울 만한 점**
  - **제출 전 진단(Diagnostics)**: 모델을 검증 데이터에 자동 실행해 **era별 상관계수 평균, Sharpe, 피처 노출(feature exposure), 드로다운, MMC**를 대시보드로 보여준 뒤 제출하게 함. → **"성과 숫자 하나"가 아니라 "이 모델이 어디에 베팅하고 있는가"를 보여주는 진단 화면**. swing-trader의 `diagnostics` 컬럼 개념과 정확히 같은 방향.
- **출처**: https://docs.numer.ai/numerai-tournament/scoring , https://forum.numer.ai/t/submission-core-metrics/744

### 2-10. 백테스트 신뢰성 문헌 (교차 확인)
- **생존 편향(survivorship bias)**: 상장폐지/합병 종목을 뺀 데이터는 연수익률을 **1~4%p 과대**하게 만들고 Sharpe·드로다운을 왜곡. 북미 기준 **10년 전으로 가면 당시 거래되던 종목의 75%가 빠져 있는** 데이터셋도 존재. 해법은 기계적이다 — **각 날짜 시점의 유니버스(point-in-time universe)를 쓰고, 나중에 망한 회사도 포함**.
  - 일부 플랫폼(sharpely 등)은 "리밸런싱 날짜에 존재했던 종목만 선택 가능"하도록 강제.
- **과최적화 경고 신호(문헌 합의)**: 거의 완벽한 에쿼티 커브, 아웃오브샘플에서만 무너짐, **Sharpe > 3**, **파라미터당 거래 수 < 30**.
- **Monte Carlo로 과최적화 탐지**: 거래 순서를 무작위 셔플한 분포와 실제 성과를 비교해 **우연 대비 유의미한가**를 본다.
- **출처**: https://www.quantifiedstrategies.com/survivorship-bias-backtesting/ , https://www.quantrocket.com/blog/survivorship-bias/ , https://sharpely.in/blogs/bias-free-backtesting-explained-sharpely-uses-point-time-data-avoid-look/ , https://blog.pickmytrade.trade/algorithmic-trading-overfitting-backtest-failure/ , https://backtrex.com/en/blog/overfitting-backtesting-detect-prevent , https://blog.quantinsti.com/walk-forward-optimization-introduction/

### 2-11. 자동매매 리스크 컨트롤 (업계 통설)
- **킬 스위치**: 모든 트레이딩을 즉시 정지시키는 최후 방어선. "모든 알고 배포는 **테스트된** 킬 스위치를 가져야 한다."
- **일일 손실 한도**: 계좌 잔고의 **2~3%**(혹은 3~5%) 도달 시 당일 자동 정지. 알고의 "복수 매매" 방지.
- **다층 드로다운 한도**(일/주/전체), 전략 간 **익스포저 캡**, 종목당 리스크 0.5~2%.
- **원칙**: "리스크 관리는 1급 제품 표면이어야 한다 — 포지션 사이징, 드로다운 한도, 익스포저 캡, 킬 스위치, 모니터링 대시보드가 **보이고, 설정 가능하고, 감사 가능**해야 한다." 킬 스위치는 **주기적으로 테스트**할 것.
- **출처**: https://blog.traderspost.io/article/how-to-manage-risk-in-automated-trading , https://www.quantvps.com/blog/how-to-set-up-algorithmic-trading , https://kjtradingsystems.medium.com/algorithmic-trading-tip-building-risk-protection-into-your-trading-92089145b5c0 , https://www.fia.org/sites/default/files/2024-07/FIA_WP_AUTOMATED%20TRADING%20RISK%20CONTROLS_FINAL_0.pdf

---

## 3. 제품별 카드 — 스크리너 UI

### 3-1. Finviz / Finviz Elite
- **정체성**: 미국 리테일 표준 스크리너 + 히트맵. 8,500여 종목, 필터 67~70종(자료마다 상이).
- **UI 패턴**
  - 필터 3탭 그룹(Descriptive / Fundamental / Technical) + "All" 통합 뷰.
  - **스크리너 프리셋 저장**(무료도 50개) — 좌상단 드롭다운에서 즉시 재실행, 이름 변경·갱신.
  - **모든 필터가 URL에 인코딩** → 로그인·저장 없이 URL만으로 재현·공유. **커스텀 컬럼 구성도 URL 파라미터(`c=`)로 인코딩**.
  - 테이블 ↔ **차트 그리드** 전환(Elite), **섹터 히트맵**의 표시 지표를 가격 대신 P/E·EPS 성장·애널리스트 추천·기간 퍼포먼스로 교체 가능. 히트맵 → 타일 → 티커 차트 드릴다운.
  - Elite: 스크리너 매치 알림(이메일), CSV export + API, **스크리너 연동 백테스터 내장**(1996년~, **생존편향 제거 데이터 명시**, 유니버스·최소거래량·거래비용%·기간·지표·복수 청산규칙 설정 → 에쿼티 커브(전략 vs SPY/동일가중 SPY), 연수익·MDD, 월별 수익률, 거래 종목 수).
- **미확인**: 결과 뷰 탭 정식 목록, 페이지네이션 방식, 헤더 클릭 정렬 동작.
- **출처**: https://finviz.com/blog/create-stock-screens-then-save-and-trade-them/ , https://elite.finviz.com/blog/see-your-screener-results-w-fully-customizable-charts/ , https://stocksoftresearch.com/backtesting-with-finviz-elite/ , https://www.reference.com/business-finance/finviz-heat-map-screener-shows-use

### 3-2. TradingView Stock Screener
- **정체성**: 차트 플랫폼에 통합된 글로벌 스크리너(약 14,000 심볼).
- **UI 패턴**
  - 필터 카테고리 8종(Security info / Market data / Technicals / Financials / Dividends / Valuation / Growth / Margins & Ratios), **Shift+F로 조건 추가**(필터 UI에 단축키가 있다).
  - **컬럼 프리셋 11종**(Overview, Performance, Valuation, Dividends, Technicals…) — "특정 관점으로 자산을 보는 ready-made 컬럼 세트". 컬럼별 기간 설정, `+`로 추가, 컨텍스트 메뉴로 정렬·이동·제거.
  - **저장 단위가 "필터 + 정렬 + 컬럼 구성 + 워치리스트"의 한 묶음**. 사본 만들기·이름 변경.
  - **공유는 기본 OFF, 명시적 토글** → 링크 생성. 수신자는 동일 상태를 보되 원본은 불변, 자기 사본으로 저장 가능.
  - **Chart view ↔ Table view 토글**(차트 타입·인터벌·그리드 레이아웃), CSV export, "새 종목이 스크린에 진입할 때" 알림.
- **미확인**: 페이지네이션/무한스크롤 방식, 네이티브 조건별 알림의 정확한 범위(Pine Script 우회 사례 다수).
- **출처**: https://www.tradingview.com/support/solutions/43000718866-tradingview-stock-screener-trade-smarter-not-harder/ , https://www.tradingview.com/support/solutions/43000718885-tradingview-screeners-walkthrough/ , https://www.tradingview.com/blog/en/screener-setups-are-now-shareable-54632

### 3-3. Koyfin
- **정체성**: 글로벌 리서치 터미널(블룸버그 라이트). 스크리너 + 커스텀 대시보드.
- **UI 패턴**
  - **스크린 생성 = 5단계 마법사**(이름 → 지역 → 유니버스(국가/거래소/섹터/산업) → 기준 min/max → 생성).
  - **입력 필드에 유니버스의 실제 min/max를 연회색 힌트로 표시**, 한쪽만 채우면 "이상/이하"로 자동 처리.
  - **기준으로 추가한 지표가 자동으로 결과 컬럼이 됨**.
  - 컬럼 뷰 = **Templates**(저장·로드), 워치리스트 테이블 뷰를 스크리너로 import.
  - 행 선택/일괄 선택 → **워치리스트로 승격**, CSV 다운로드. 단 데이터 제공사 라이선스 제약 필드는 **부분 export 차단을 명시**.
  - **MyDashboards**: 워치리스트·차트·스크리너·펀더멘털 카드를 위젯으로 배치하는 커스텀 대시보드.
- **출처**: https://www.koyfin.com/help/my-screens/ , https://www.koyfin.com/help/release-notes/release-notes-v3-0/ , https://www.koyfin.com/features/custom-dashboards/

### 3-4. Stock Rover
- **정체성**: 펀더멘털 중심 리서치·스크리너. **"왜 걸렸나"와 "런 간 diff"** 두 가지가 특히 참고할 만하다.
- **UI 패턴**
  - 스크리너 실행 시 **동적 뷰 2개 자동 생성** — **Filters View**(각 필터 조건이 개별 컬럼으로 표시 → 어느 조건에서 걸렸는지 즉시 확인), **Scores View**.
  - **Ranked screener**: 조건별 가중치(합 100 자동 보정), 결과에 **Rank 컬럼 + 종목별 점수**, 상위 250 제한.
  - **Equation screener**: 지표 간 산술/불리언 비교, 10년치 히스토리. **Custom Metrics**를 만들어 필터 겸 컬럼으로.
  - **Screener Snapshot**: 우클릭 → 결과를 `스크리너명 yyyy-mm-dd` 워치리스트로 저장. 두 스냅샷 비교 시 **초록=신규 진입 / 빨강=이탈 / 무색=유지** 색상 코딩(3개 이상은 그룹핑 + 툴팁).
  - 전용 백테스트는 **없음** — equation screener로 우회.
- **출처**: https://www.stockrover.com/help/screeners-help/special-screener-capabilities/ , https://www.stockrover.com/help/screeners-help/advanced-screener-features/ , https://www.stockrover.com/blog/stock-research/compare-screener-runs/

### 3-5. Zacks Premium
- **정체성**: 애널리스트 추정치(Zacks Rank) 중심 스크리너.
- **UI 패턴**: **45개+ 프리빌트 프리미엄 스크린**(약세장 전용 스크린 포함), "Popular Criteria" 폼, My Screens 저장, 모든 필드 정렬, 필드 추가, Excel export.
- **반면교사**: **결과 개수를 직접 제한하는 수단이 없어** 정렬 후 수동 추림이 필요 → Stock Rover의 "가중 랭킹 + 상위 N"이 정답.
- **출처**: https://www.zacks.com/screening/premium-screens , https://www.stockscreening101.com/stock-screener-zacks-premium.html

---

## 4. 결과/리포트 대시보드 상세 (업계 표준 형태)

### 4-1. QuantConnect 결과 화면 — 탭 구조
| 탭 | 내용 |
|---|---|
| Overview | 차트 + 통계 테이블 2종 |
| Orders | 제출·체결·부분체결·수정·취소 등 **주문 이벤트 전부**, CSV/JSON export |
| Trades | 청산 완료 트레이드 + 연결된 체결, 필터 + CSV |
| Logs | 필터 가능한 로그, 다운로드 |
| Insights | 알고리즘이 발행한 인사이트, 페이지네이션 + JSON |

- **내장 차트**: Strategy Equity, Drawdown, Benchmark(기본 SPY), **Exposure(롱/숏 노출)**, **Portfolio Turnover**, Capacity, Assets Sales Volume, Portfolio Margin, 엔진 Performance.
- **Report(PDF/HTML)**: 헤더 통계(Runtime Days, Turnover, CAGR, Markets, Trades per day, Drawdown, **Probabilistic Sharpe Ratio**, Sharpe, Information Ratio, Strategy Capacity) + 차트(트레이드별 수익 히스토그램 / 일별 수익 막대 / **월별 수익률 히트맵** / **연도별 수익률 막대 + 평균선** / 누적 수익률 + 벤치마크 / 시간가중 자산배분 파이 / **언더워터 플롯 + 상위 5개 드로다운 구간 색상** / **롤링 베타·롤링 샤프 6·12개월** / 레버리지 / 자산군별 롱숏 노출) + **위기 구간(Crisis events)별 전략 vs 벤치마크**(COVID-19 2020, GFC 2007, 러-우 2022–23) + 파라미터 값.
- **최적화 결과 UI**: 파라미터 1개=산점도 / **2개=히트맵** / 3개=회전·컷오프 3D. 문서가 **"인접 셀 색이 고른 구역 = 파라미터 안정 구간"**이라 읽는 법을 명시. 전체 백테스트 테이블(파라미터+목적값, 필터·정렬·컬럼 커스터마이즈, 우클릭 CSV, 행 클릭 드릴다운). 클라우드 옵티마이저는 **Grid Search만, 파라미터 최대 3개**.
- **오버피팅 경고 UI(가장 직접적 사례)**: **Research Guide "파워 게이지"** — 프로젝트별 ① 수행한 백테스트 횟수 ② 파라미터 개수 ③ 투입 시간을 게이지로 표시하고 **과최적화 위험의 개략 추정치**로 제시. 차단하지 않고 "참고 카운터"로만. 이론 배경은 Deflated Sharpe Ratio, 백테스트 통계에 **PSR(샤프 > 1일 확률)** 상시 노출.
- **출처**: https://www.quantconnect.com/docs/v2/local-platform/backtesting/results , https://www.quantconnect.com/docs/v2/cloud-platform/backtesting/report , https://www.quantconnect.com/docs/v2/cloud-platform/optimization/results , https://www.quantconnect.com/docs/v2/cloud-platform/backtesting/research-guide , https://www.quantconnect.com/research/17112/probabilistic-sharpe-ratio/

### 4-2. TradingView Strategy Report — 5개 섹션
| 섹션 | 내용 |
|---|---|
| Overview | 에쿼티 커브 + 요약 지표. 호버 시 트레이드 번호·누적 P&L·타임스탬프·**Buy&Hold 비교** |
| Performance | Net profit, Gross profit/loss, **지불 수수료**, Max equity drawdown, Buy&Hold — **All/Long/Short 3열** |
| Trades Analysis | 승/패 수, 승률, 평균 P&L, **바 단위 보유기간**, 최대 이익/손실 트레이드 — 롱/숏 분리 |
| Risk/Performance Ratios | **Sharpe, Sortino, Profit Factor**, 마진콜 |
| List of Trades | 진입/청산가, 포지션 크기, P&L, **run-up / drawdown(=MFE/MAE)**, 누적 P&L, 시그널 이름 |

- Properties 탭 = 백테스트 설정(초기자본, 주문 크기/포지션 사이징 %, 수수료, 슬리피지).
- **트레이드 마커가 가격 차트에 직접 그려짐.** 단 **Deep Backtesting 결과는 차트에 안 그려지고 리포트 안에만 존재** — 두 모드가 서로 다른 트레이드 집합을 낼 수 있음을 제품이 인정.
- **Bar Magnifier**: 하위 타임프레임으로 캔들 내부 체결을 정밀화.
- **미확인**: Performance Summary 전체 지표의 공식 전량 목록.
- **출처**: https://www.tradingview.com/support/solutions/43000764138-tradingview-strategy-report-how-to-start/ , https://www.tradingview.com/support/solutions/43000681683-performance-summary-tab/ , https://www.tv-hub.org/guide/tradingview-backtesting

### 4-3. Composer.trade 백테스트 화면
- 상단 요약 = **연환산 수익률 + 샤프**. 스크롤 → **Detailed Performance Metrics**(Sharpe, MDD, 연환산, **트레일링 리턴 1일/1주/2주/1개월/3개월/1년**, **Calmar**, 표준편차).
- **Historical Allocation Graph**(시간에 따른 보유 비중 스택), 날짜 선택기 + 기간 프리셋, **"Add Benchmarks" 버튼으로 임의 종목/ETF를 비교선 추가**.
- 수수료·**슬리피지 기본 1bp**·최종 평가액 포함, 일별 수정종가 기준.
- **전략 카탈로그(디스커버리) 컬럼**: OOS Start Date, OOS 누적/연환산, **OOS Sharpe**, OOS MDD, OOS 표준편차, **OOS Calmar**, OOS 트레일링 1M/3M/1Y, 리밸런스 코리더 폭·주기, 카테고리 태그 → **모든 지표를 "OOS(아웃오브샘플)" 접두로 라벨링**해 과최적화 방어를 UI 문법으로 강제.
- **미확인**: 백테스트 화면의 거래/리밸런스 리스트 테이블 존재 여부.
- **출처**: https://www.composer.trade/learn/backtesting-basics , https://help.composer.trade/article/67-backtest-basics , https://www.composer.trade/trading-strategies

### 4-4. Portfolio Visualizer
- 리턴(End Balance, CAGR, IRR) / 리스크(표준편차, Sharpe, Sortino, MDD) / 롤링 리턴 — **월별 데이터 기준**.
- **Best Year / Worst Year**, CAGR 호버 시 **인플레이션 조정 실질수익률**.
- **Drawdowns 섹션**: 개별 드로다운 이벤트별 **회복 소요 기간** 표.
- **Rolling Returns**(가능한 모든 10년 구간 등)로 일관성 검증, 벤치마크 병렬, **몬테카를로 확률 분포**, 다중 포트폴리오 나란히 비교.
- **주의**: 공식 사이트 직접 접근 403 → 2차 출처 기반, 공식 지표표 행 이름 미확인.
- **출처**: https://capitaltime.ca/articles/20191022-visualizer.html , https://www.datasavvyfinance.com/portfolio-visualizer-backtest-etf-portfolio/

### 4-5. quantstats / pyfolio (오픈소스 티어시트 표준)
- **quantstats 지표 50종+**: CAGR, Calmar, Sharpe, Sortino, max_drawdown, **payoff_ratio(손익비)**, **profit_factor**, win_rate, win_loss_ratio, **exposure**, information_ratio, **Kelly**, **risk_of_ruin**, **recovery_factor**, **Ulcer index/UPI**, **VaR/CVaR**, tail_ratio, skew/kurtosis, Greeks(알파/베타), rolling Greeks, consecutive_wins/losses, drawdown_details → **HTML 티어시트 1파일 생성**.
- **quantstats 플롯**: monthly_heatmap, yearly_returns, drawdown, drawdowns_periods, rolling_beta, rolling_sharpe, rolling_sortino, rolling_volatility, distribution, histogram, snapshot.
- **pyfolio `create_full_tear_sheet()`**: 롤링 리턴(콘 포함), 롤링 베타/샤프, 드로다운 구간, **언더워터 플롯**, 월별/연도별 수익률, **월별 히트맵**, 수익률 분위 박스플롯 + **드로다운 구간 표**.
- → **로컬 도구에겐 가장 저렴한 지름길**: 자체 지표를 다 짜지 말고 `quantstats` HTML 티어시트를 백테스트 산출물로 붙이면 표준 지표·차트가 한 번에 채워진다. (다만 backend 의존성에 matplotlib 계열이 새로 들어온다 — 현 `pyproject.toml`엔 pandas/pyarrow/openpyxl만 있음)
- **출처**: https://github.com/ranaroussi/quantstats , https://pyfolio.ml4trading.io/api-reference.html

### 4-6. 표준 백테스트 리포트 체크리스트 (다수 제품 교차 확인 = 사실상 표준)
- **필수(거의 전 제품)**: CAGR · 누적수익/최종자산 · MDD · Sharpe · Sortino · 변동성(표준편차) · 승률 · Profit Factor · 총 거래 수(롱/숏 분리) · **벤치마크 대비 비교**
- **강력 권장**: Calmar · Alpha/Beta · 평균손익 & 손익비 · 평균 보유기간 · 최대 이익/손실 거래 · **Exposure(노출도)** · **Turnover** · Information Ratio · **PSR** · 수수료·슬리피지 반영 총비용
- **고급**: Ulcer Index/UPI · VaR/CVaR · Kelly · Risk of Ruin · Recovery Factor · Tail ratio · Skew/Kurtosis · Strategy Capacity · **MFE/MAE** · Deflated Sharpe
- **필수 차트 세트**: ① 에쿼티 + 벤치마크 오버레이 ② 언더워터 드로다운(+상위 N 구간 강조) ③ **월별 수익률 히트맵(연×월)** ④ 연도별 수익률 막대 ⑤ 수익률 분포 히스토그램 ⑥ 롤링 지표 ⑦ 보유 비중 시계열 ⑧ 드로다운 이벤트 표(깊이+회복기간) ⑨ 위기 구간별 성과 ⑩ 최적화 히트맵

### 4-7. 스크리너 테이블 UX 패턴 Top 10 (교차 정리)
1. **컬럼 프리셋(관점 묶음)** — TradingView 11종, Koyfin Templates. 컬럼을 하나씩 고르게 하지 말고 "관점 세트"를 먼저 제시.
2. **필터 조건 = 결과 컬럼 자동 승격** — Koyfin(기준→컬럼), Stock Rover Filters View. **왜 이 종목이 걸렸는지**를 표에서 즉시 보여준다.
3. **저장 단위 = 필터 + 정렬 + 컬럼 + 워치리스트 한 묶음** (TradingView). 필터만 저장하면 재현이 안 된다.
4. **URL 인코딩 = 무상태 공유·북마크** (Finviz, 컬럼 세트까지).
5. **공유는 명시적 opt-in**, 수신자는 사본만 (TradingView).
6. **테이블 ↔ 차트 그리드 토글** (TradingView, Finviz Elite).
7. **히트맵을 상위 진입점으로** — 히트맵 → 타일 → 티커 드릴다운, 표시 지표 교체 가능 (Finviz).
8. **입력 필드에 유니버스 범위 힌트 + 한쪽만 입력 허용** (Koyfin).
9. **결과 → 워치리스트/스냅샷 승격 + 런 간 diff 색상 코딩**(초록 신규/빨강 이탈/무색 유지) (Koyfin, Stock Rover).
10. **가중 랭킹 + Rank 컬럼 + 상위 N 제한** (Stock Rover). Zacks의 "결과 수 제한 불가" 불편과 정확히 대비.

---

## 4-B. 제품별 카드 — 한국 리테일 퀀트 서비스

> 한국 시장 특수 요소(세금·관리종목·상폐·NXT 대체거래소·재무 반영 시차)를 실제로 다루는지가 이 카테고리의 핵심 관전 포인트다.

### 4B-1. 뉴지스탁 젠포트 / 젠트레이더
- **정체성**: 코딩 없이 팩터 조건식으로 전략을 만들고 백테스트한 뒤 증권사 계좌에 붙여 **예약매매**까지 잇는 국내 리테일 퀀트의 사실상 표준.
- **전략 작성 은유**: **팩터를 중괄호 변수로 쓰는 수식** — `{종합점수}>=90`, `{종합점수}+{모멘텀점수}>=120` 같은 사칙연산. 팩터 약 400종. **매수종목 1차/2차 우선순위**(1차 정렬로 상위 50 추린 뒤 2차 기준 재정렬). STEP1 기본설정 → STEP2 매매대상 → STEP3 매매조건 → STEP4 실행 → STEP5 관리의 5스텝 폼.
- **백테스트 UX**: 진입점을 **모드 카드 3장**으로 가름 — 초급(월봉·무제한 무료) / 중급(일봉·최근 1년 무료) / 프로(틱·최초 10회 무료). "무엇을 할까"가 아니라 **"얼마나 정밀하게 볼까"**로 진입. 실행은 **Foreground / Background 선택**(Foreground는 탭 전환·절전 시 중단됨을 UI가 경고).
- **리포트**: 누적수익률 차트, 월간수익률 차트, 승률, MDD, 연평균수익률. (전체 지표 목록은 원본 매뉴얼 페이지 비공개로 **미확인**)
- **자동매매 3단 승격**: `백테스팅 포트 → 가상매매 포트 → 실전매매 포트`, `가상 >` / `실전 >>` 버튼으로 승격. **가상매매 포트는 매 거래일 실제로 돌아가는 forward test**로 명시. 모의/실계좌는 **로그인 시 "모의투자 접속" 체크박스 하나로 갈림**.
- **실계좌 전제조건 자체가 안전장치**: 위탁계좌 + **증거금 100% 등록(미수·신용 차단)** + 멀티로그인 + 공동인증서. 운영 가이드가 **"가급적 현금만 보유된 계좌로 연동"**을 권고. 오전 7:30 자동 실행, 오후 5시 자동 종료.
- **리스크 노브**: 종목당 매수비중%, 종목당 최대 매수금액, 최대 보유종목 수, **1일 최대 매수종목 수**, 재매수방지(N일), 목표가/손절가, **종목 최소 보유일**(그 기간엔 목표·손절 터치해도 매도 안 함), 최대 보유일, 트레일링스탑, 청산-종가/청산-시간.
- **배치(batch) 개념의 명시적 노출**: 매일 18~23시에 당일 체결 처리 + 익일 매매종목 생성을 "배치"라 부르고 **배치상태 게시판**까지 운영. 등록 시각이 배치 전/후냐에 따라 매매 시작이 익거래일/익익거래일로 갈리는 걸 표로 설명. 완료 시 앱 푸시.
- **코인젠포트의 "배치 지연 적용" 옵션** — 실전에서 생기는 배치 지연(예: 15분봉에 1분)을 **백테스트에 주입**. 백테스트-라이브 시차를 파라미터화한 드문 사례.
- **한국 특수**: **수수료율은 사용자 입력, 세금(증권거래세)은 자동 반영**. **슬리피지 입력란**을 "호가공백·동시호가로 인한 주문가-체결가 차이"로 설명. **관리종목/감리종목 포함·제외 필터**. 주문 유형이 장 구조에 맞춰 세분화(일반매수 08:50 접수 / 분할매수(장중·장전) / 돌파매수 / TWAP). 자산배분(ETF) 모드는 리밸런싱 매도가 **설정과 무관하게 당일 시초가**임을 경고 박스로 고지. 일봉 2007~, 틱 2017~.
- **미확인**: 일일 손실 한도·킬스위치 버튼, 상하한가/VI/거래정지 체결 시뮬레이션 처리, 카톡·텔레그램 연동.
- **출처**: https://wikidocs.net/237584 , https://wikidocs.net/237589 , https://wikidocs.net/237354 , https://wikidocs.net/237355 , https://genport.newsystock.com/backtest/BackTest.aspx , https://wikidocs.net/168486 , https://genport.newsystock.com/GenTrader/

### 4B-2. 인텔리퀀트 (intelliquant.ai)
- **정체성**: iQ Studio(개발·백테스트) / iQ Market(알고리즘 마켓) / iQ Live(자동매매) / 커뮤니티 4모듈.
- **전략 작성**: **JavaScript 코딩 + 블록 조립 UI 병행**(초보=블록, 고급=스크립트). 20년치 데이터.
- **승인 게이트 설계(가장 인상적)**:
  - **알고리즘 검증(Validation) 게이트** — "검증 요청" 버튼으로 서버 테스트를 통과해야 **"등록" 버튼이 활성화**된다. 실패 시 에러 상세 표시.
  - iQ Live는 서버가 매일 **장 마감 후 18시경 실행**해 포트폴리오 생성.
  - **주문은 사람 승인 후 실행** — 아침 8시경 증권사 **알림톡 링크** 또는 MTS "나의 알고리즘 현황 → 주문하기"에서 사용자가 검토 후 버튼을 눌러야 체결. **완전 무인이 아니라 "제안 → 사람 확인 → 실행"**.
  - 집행 방식: 매도 → 매수 순서, 현금 생기는 대로 순차 매수, **최유리 지정가**로 넣고 미체결 잔량은 **자동 정정주문으로 재시도**.
  - 제약: 보유 50종목 초과 시 에러, **당일 종가 기준 가격 설정은 실매매 불가**(익일 시가/평균가로 변경 필요), ISA 계좌 불가.
- **알림 3중**: 이메일 자동 + **텔레그램 봇 연동(선택)** + 증권사 카카오 알림톡.
- **한국 특수(품질의 척도)**: **수정주가 자체 계산(액면분할·배당 반영)**, **2016년 이후 생존편향·미래참조편향 처리 명시**, 체결가 가정 기본값 = **익일 시가**(옵션으로 당일 종가). 자사 백테스트 가이드가 신뢰 체크리스트 5개(10년+ 기간 / 거래비용·슬리피지 / 과최적화 / 아웃오브샘플 / 생존자편향)를 제시.
- **실증 사례**: 동일 전략·동일 파라미터를 경쟁사와 비교했더니 총수익률 32.1% vs 33.66%, MDD 44.64% vs 47.75% — 원인으로 **체결가 가정, 수정주가 계산, 투자비율, 재무지표 산출 방식**을 지목. → **엔진 가정이 결과를 가른다**는 공개 근거.
- **실무 노브**: **투자비율 1.0 대신 0.90~0.95 권장**(리밸런싱 시 현금 부족 방지)을 문서가 대놓고 권장.
- **출처**: https://www.intelliquant.ai/ , https://www.intelliquant.ai/article/1144 , https://www.intelliquant.ai/notice/3 , https://support.intelliquant.ai/faq/iq-live/trading , https://support.intelliquant.ai/faq/iq-live/auto-order , https://blog.intelliquant.ai/post/quant-backtest-guide

### 4B-3. 키움증권 — 조건검색 / StopLoss / 자동감시주문 / KATCH / REST API
> **자동매매 안전장치가 가장 구체적으로 문서화된 곳.** 증권사 네이티브 스택.
- **[0150] 조건검색식 빌더**: 좌측 **조건식 카테고리 트리**에서 항목을 골라 추가. 6개 대분류 × 약 100 소분류. **AND/OR는 더블클릭 토글**, NOT·**괄호** 지원, **한 식에 최대 20개 조건**. 검색 유형 4종(**전체검색 / 결과내검색 / 결과외검색 / 순차검색**). **통합 / KRX / NXT 시세 선택**.
- **[0156] 조건검색 실시간**: 장중 자동 갱신, 조건 이탈 종목 **자동삭제 옵션 / 수동 이탈삭제**, **소리 알림**.
- **[0621] 주식StopLoss**: 감시조건 3종(**이익실현 / 이익보존(상승 후 하락 시 최소 수익 확보) / 손실제한**), **감시 기준가 3택**(평균매입단가 / 직접입력 / **감시시작 시점 현재가**), 단위를 **원/틱/%** 선택, 트레일링스탑, **수동주문(확인창) vs 자동주문(즉시) 선택**, "HTS 종료 시 자동주문 중단" 경고.
- **[0624] 자동감시주문(서버 사이드)**: **HTS를 꺼도 키움 서버에서 최대 90일 감시**. 스탑로스/트레일링/**신규종목 자동매수**/**잔고편입 자동매도**. **한도: 보유종목 50 / 신규종목 50 / 잔고편입 5**.
- **[4000] 캐치(KATCH) — 안전장치 4종 하드 리밋(레퍼런스급)**: **조건식별 최대 1,000회 매수**, **보유종목 최대 10개**, **미체결 자동취소 10~600초**, **감시제외 목록**(기존 보유분 보호). 실시간 포착 최대 20종목. **매매유형을 자동/수동 4조합**으로 선택(매수자동+매도자동, 매수수동+매도자동 등) → **부분 자동화를 1급 옵션으로**.
- **키움 REST API(2025~)**: REST + WebSocket(OS 무관), 토큰 캐싱 필수, **레이트리밋 국내주식 주문·조회 각 초당 5회**, 실시간 등록 **최대 97개**, 실서버 3개월 미사용 시 자동 해지. 실전 함정으로 **"WebSocket 재연결·재등록 누락 시 끊긴 줄 모르고 매매 정지"**를 지목.
- **출처**: http://download.kiwoom.com/hero4_help_new/0150.htm , https://download.kiwoom.com/hero4_help_new/0156.htm , https://download.kiwoom.com/hero4_help_new/0621.htm , https://download.kiwoom.com/hero4_help_new/0624.htm , https://download.kiwoom.com/hero4_help_new/4000.htm , https://openapi.kiwoom.com/intro

### 4B-4. 알파스퀘어 (alphasquare.co.kr)
- **정체성**: 올인원 WTS — 실시간 시세·차트·재무·테마 발굴·조건검색·백테스트·증권사 연동 주문을 한 화면에.
- **백테스팅 4단계**: 종목 설정(직접 최대 50 / **종목필터로 자동 선정**) → 매매 설정(**알고리즘 방식: 단일 조건 / 복수 조건 / 프리셋 수식** 또는 **리밸런싱 스케줄 방식**) → 실행(기간·자본, **기간에 따라 "씨드" 1~5개 차감**) → 결과 분석. 초보는 **기본 전략을 복사해 수정**.
- **실패 처리 정책이 명문화**: 백테스트 실패 시 **최대 3회 자동 재시도 + 씨드 환불**.
- **종목필터(스크리너) 개편**: 재무 + **시세 + 기술적 지표** 3축 조합, **OR 조건 그룹핑**, **저장 전 추출 결과 미리보기**, 프리셋 8종.
- **알림 3채널 + 히스토리**: 앱 푸시(권장) / PC 화면 알림 / **인앱 알림 내역**. 매매신호 **갱신 시각을 못 박음**(국내 08:30 · 미국 17:30 · 코인 09:30).
- **UI 패턴**: 3분할 레이아웃(관심종목/차트/스마트 기능), **퀵툴바**(종목 위 어디서든 ☆즐겨찾기·빠른주문(모의)·빠른메모), 모의투자에 **시즌제 랭킹**, 차트게임(리플레이 매매 연습)+타임라인 공유.
- **한국 특수**: **NXT(넥스트레이드) 대체거래소 지원** — 통합 시세(NXT 포함) vs KRX 단독을 **설정 토글**로, PC·모바일 동기화.
- **미확인**: 완전 무인 자동매매 여부, 일일 손실 한도·킬스위치.
- **출처**: https://alphasquare.oopy.io/tutorial/pc/backtest , https://alphasquare.oopy.io/board/update , https://alphasquare.oopy.io/board/update/2025 , https://alphasquare.oopy.io/supporters-tutorial/membership/trading-signal

### 4B-5. 퀀트킹 (설치형 데스크톱)
- **정체성**: 설치형 퀀트 프로그램. 6개국 커버. **백테스트 횟수 무제한**이 셀링포인트.
- **UI 은유**: 탭 나열형 데스크톱 앱(경제지표·종목비교·재무차트·퀀트데이터·**나만의 차트**·**나만의 종목**·백테스트·매매계산기·자동매매).
- **배울 점**: **"나만의 항목" 사상** — 경제지표·퀀트데이터·차트·백테스트 각각에서 사용자가 자기 컬럼·지표를 정의해 저장(도구를 쓰는 게 아니라 자기 대시보드를 조립). **백테스트 내 헷징 진입/청산 시기를 경제지표별로 선택** = 시황 게이트를 백테스트 파라미터로 노출.
- **한국 특수(이 제품의 백미)**: **상장폐지를 "좋은 상폐(인수합병·자진상폐)"와 "나쁜 상폐(부실)"로 구분해 백테스트에 반영** — 조사한 서비스 중 유일. **실적발표 마감일 +1 영업일에 재무 업데이트**로 재무 반영 시차(미래참조편향의 실질 원천)를 정면으로 처리.
- **미확인**: 자동매매 연동 증권사·안전장치, 백테스트 리포트 상세(설치형이라 웹 확인 불가).
- **출처**: https://quantking.net/

### 4B-6. 퀀터스 (quantus.kr)
- **정체성**: 모바일 우선 퀀트 앱. **타이탄(완제품 전략 선택) / 파운드리(조립키트)** 로 제품 이원화 — 같은 엔진 위에 초보 SKU와 고급 SKU.
- **파운드리 3단계 폼**: 유니버스 → 팩터(100+) → 매매(리밸런싱). **"소형주 제외 / 중국 기업 제외 / 지주사 제외" 같은 흔한 필터를 클릭 한 번 체크박스로 승격**.
- 지표: CAGR, MDD, 샤프, 승률, 손익비를 한 화면에.
- 연동: 한국투자증권·DB증권·키움·업비트·바이낸스 등(일부 "지원 예정" 표현 혼재 — **현재 지원 목록 미확인**). 안전 서사로 **"자산은 증권사·거래소 명의 계좌에 보관, 퀀터스가 고객 자금을 직접 보유하지 않음"**(커스터디 분리)을 전면에.
- **반면교사**: 무료 백테스트가 없어 진입 장벽이라는 비판.
- **미확인**: 모의투자 단계, 일일 손실 한도, 킬스위치, 수수료·세금·상폐 반영.
- **출처**: https://www.quantus.kr/ , https://ideal-life.co.kr/33

### 4B-7. 미래에셋 오토퀀트 트레이딩(AQT) / 아이투자 / 트레이딩뷰×키움 (짧게)
- **AQT**: 증권사가 22개 전략을 제공하고 사용자는 **선택만** 한다. 안전장치를 **상품 스펙에 박음** — 최소 예탁금 100만 원, **일일 포지션 한도**, **최대 보유기간 14일**, **시스템 오류 시 자동 셧다운**, **수동 오버라이드**. 수수료 일부는 **성과 연동(수익의 0.25%)**. 출처: https://securities.miraeasset.com/hku/hku4130/n01.do
- **아이투자**: 자동매매 없음. **통합진단 = 종목 하나에 대한 한 장짜리 스코어카드**(성장성·수익성·안정성·모멘텀·밸류에이션 5축 + 투자매력도 점수), V차트(재무 시각화). 무료/유료 경계를 **"데이터 조회는 무료, 해석·큐레이션은 유료"**로 그음. 출처: https://itooza.com/
- **트레이딩뷰 × 키움(2025)**: 국내 증권사 최초 공식 거래 연동 — 트레이딩뷰 화면에서 분석 → 주문 → 체결 → 잔고. 한국 실시간 시세는 **별도 마켓 데이터 구독** 필요. 출처: https://kr.tradingview.com/

### 4B-8. 한국 서비스에서 배울 점 Top 10 (요약)
1. **백테스트 → 가상매매 → 실전매매 3단 승격을 UI의 1급 개념으로**(젠포트). 중간에 **매일 살아서 돌아가는 가상 포트**를 둔다.
2. **안전장치는 설정 노브가 아니라 하드 리밋으로**(KATCH: 매수 1,000회·보유 10개·미체결 타임아웃·감시제외 / AQT: 일일 포지션 한도·최대 보유 14일).
3. **"제안 → 사람 확인 → 실행"이 국내 리테일 자동매매의 실질 표준**(인텔리퀀트 알림톡 승인). **알림을 "보고"가 아니라 "승인 요청"으로 설계**하는 선택지.
4. **매수/매도를 각각 자동·수동으로 분리**(KATCH 4조합). "매도만 자동(손절만 기계에)"이 실수요가 가장 큰 부분 자동화.
5. **배치 시각과 "언제부터 매매가 시작되는가"를 명시적으로 노출**(젠포트 배치상태 게시판) + **배치 지연을 백테스트 파라미터로 주입**.
6. **실계좌 연동의 전제조건 자체를 안전장치로**(증거금 100%, 현금만 있는 계좌 권고, 종목 수 상한 초과 시 거부, 당일 종가 설정 실매매 금지).
7. **조건검색 UI 마찰 제거 3종**: 저장 전 **결과 미리보기**(알파스퀘어), **OR 그룹핑**, **1차/2차 우선순위 정렬**(젠포트).
8. **한국 리얼리즘이 곧 신뢰**: 세금 자동 반영·관리종목 필터(젠포트), 수정주가 자체 계산·생존편향/미래참조편향 명시(인텔리퀀트), **좋은 상폐/나쁜 상폐 구분**·재무 반영 시차 D+1(퀀트킹). **VI·거래정지·공매도를 공개 문서에서 다룬 서비스는 못 찾음 → 차별화 여지.**
9. **알림은 3채널 + 히스토리 + 갱신 시각 고정**("언제 오는지 아는 알림"이 신뢰를 만든다).
10. **무거운 계산은 티어·크레딧으로 가르되 실패는 환불**(젠포트 모드 카드, 알파스퀘어 씨드 + 3회 재시도 환불).

---

## 5. swing-trader 현재 상태 (인벤토리 요약)

> 상세는 같은 폴더의 `current-inventory.md` (코드 근거 파일 경로 포함).

- **성숙한 축**: 실행 파이프라인(WS 스트리밍·취소·진행률·노드별 상태 배지/행수 배지), 실행 이력(Run History, jsonl ring 30 + 스펙 스냅샷 + 4탭 상세), 워크스페이스 스냅샷(쓰기 전 자동 백업 50, pop 방식 단계 undo), AI 패널–캔버스 동기화(도구 6개, 캔버스 키 스코프), 노드 인라인 문서(NodeInfoModal), 파라미터 스키마 자동 폼·검증.
- **얇은 축**: ① 정량 분석 심화(지표 세트·벤치마크·강건성 검증) ② 캔버스 편집 편의(검색·미니맵·undo·복붙·그룹·주석·mute) ③ 프로덕트 마감(온보딩·단축키 도움말·다크모드·반응형·접근성·i18n).
- 스택: 프론트 React 18 + `@xyflow/react` 12 + `lightweight-charts` 5(그래서 미니맵·노드툴바·연결검증은 **이미 의존성 안에 있음**), 백엔드 FastAPI + pandas + pyarrow + openpyxl + APScheduler + claude-agent-sdk.
- 노드 약 40종(source 4 / filter 18 / score 9 / combine 1 / output 5 / meta 1).

---

## 6. 기능 매트릭스

범례: ✅ 있음 / 🟡 부분 / ❌ 없음 / — 해당 없음 / ? 미확인
열 약어: **n8n/NR** = n8n·Node-RED·ComfyUI 계열 노드 에디터 / **QC** = QuantConnect / **TV** = TradingView Strategy Tester·Screener / **CMP** = Composer.trade / **SQ/AB** = StrategyQuant X·AmiBroker / **SCR** = Finviz·Koyfin·Stock Rover 계열 스크리너 / **ST** = swing-trader

### 6-1. 캔버스 / 노드 에디터
| # | 기능 | n8n/NR | QC | TV | CMP | SQ/AB | SCR | **ST** |
|---|---|---|---|---|---|---|---|---|
| 1 | 노드 팔레트(카테고리 분류) | ✅ | — | — | ✅ | — | — | **✅** |
| 2 | **노드 검색**(팔레트 검색 / 캔버스 더블클릭 검색) | ✅ | — | — | ? | — | — | **❌** |
| 3 | 커맨드 팔레트(Ctrl+K 전역 액션 검색) | ✅ (n8n) | — | — | — | — | — | **❌** |
| 4 | **미니맵** | ✅ (n8n·NR) | — | — | ? | — | — | **❌** (React Flow에 이미 있음) |
| 5 | 줌 / 핏뷰 컨트롤 | ✅ | — | — | ✅ | — | — | **✅** |
| 6 | **Undo / Redo** | ✅ | — | — | ? | — | — | **❌** |
| 7 | 복사 / 붙여넣기 / 복제 | ✅ | — | — | ✅(심포니 복제) | — | — | **❌** |
| 8 | 다중선택 후 일괄 조작 | ✅ | — | — | ? | — | — | **🟡** |
| 9 | **자동 정렬(Tidy Up / auto-layout)** | ✅ (n8n Tidy Up) | — | — | — | — | — | **🟡**(격자 배치, 엣지 교차 미고려) |
| 10 | **그룹 / 서브플로우(재사용 묶음)** | ✅ (NR 서브플로우가 팔레트에 등록) | — | — | ✅(중첩 심포니) | — | — | **❌** |
| 11 | **캔버스 주석(스티키 노트)** | ✅ (n8n `S`키) | — | — | ? | — | — | **❌** |
| 12 | 엣지 유효성 검증(연결 가능한 것만) | ✅ (Blueprint 컨텍스트 민감 검색) | — | — | ✅ | — | — | **🟡**(카테고리·차수만, 컬럼 계약 미검증) |
| 13 | 실행 중 노드별 상태 시각화 | ✅ (Blueprint Active Wires / n8n) | — | — | — | — | — | **✅** |
| 14 | 노드별 중간 데이터 미리보기 | ✅ (n8n 입출력 패널) | — | — | — | — | — | **✅** |
| 15 | **노드 결과 고정(pin) / 캐시 재사용** | ✅ (n8n Data Pinning) | — | — | — | — | — | **❌** |
| 16 | **노드 mute / bypass(지우지 않고 끄기)** | ✅ (ComfyUI Ctrl+M/B, 그룹 토글) | — | — | — | — | — | **❌** |
| 17 | 노드 인라인 문서 | ✅ (NR Help 사이드바) | — | — | — | — | — | **✅** |
| 18 | 파라미터 폼 + 검증 | ✅ | — | ✅(Properties) | ✅ | ✅ | ✅ | **✅** |
| 19 | **키보드 단축키 + 단축키 목록 도움말** | ✅ | ✅ | ✅(Shift+F) | ? | ✅ | ✅ | **🟡**(Delete/Esc만, 목록 없음) |
| 20 | **워크스페이스 버전 목록 + diff** | ✅ (n8n 히스토리·나란히 diff·변경 배지) | ✅(git) | — | ? | ✅(databank) | — | **🟡**(스냅샷 pop만, 목록·diff 없음) |
| 21 | **템플릿 / 예제 갤러리** | ✅ (n8n 템플릿 280+) | ✅ | ✅ | ✅(Discover→복제) | ✅ | ✅(프리빌트 스크린) | **❌**(오프라인 시드 스크립트만) |
| 22 | **노드별 실행시간 프로파일링** | 🟡 (n8n 시작시각 호버, 캔버스 표시는 요청 단계) | ✅ | — | — | ✅ | — | **❌** |
| 23 | 실행 로그 / 런 히스토리 드릴다운 | ✅ (Retool 블록 단위·로그 검색) | ✅ | — | — | ✅ | — | **✅**(런 이력) / **🟡**(노드 단위 로그 검색 없음) |
| 24 | 캔버스 상태 자동 저장 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | **✅** |

### 6-2. 백테스트 / 결과 리포트
| # | 기능 | QC | TV | CMP | SQ/AB | SCR | **ST** |
|---|---|---|---|---|---|---|---|
| 25 | 백테스트 실행 + 진행률 + 취소 | ✅ | ✅ | ✅ | ✅ | 🟡 | **✅** |
| 26 | 기본 지표(수익률·MDD·승률·샤프) | ✅ | ✅ | ✅ | ✅ | 🟡 | **✅** |
| 27 | **Sortino / CAGR / Calmar / Profit Factor / Turnover** | ✅ | ✅(Sortino·PF) | ✅(Calmar) | ✅ | 🟡 | **❌** |
| 28 | **Exposure(노출도) / 보유 비중 시계열** | ✅ | — | ✅ | ✅ | — | **❌** |
| 29 | **벤치마크 대비 비교(지수·Buy&Hold)** | ✅ | ✅ | ✅(임의 종목 추가) | ✅ | ✅(Finviz Elite) | **❌** |
| 30 | 에쿼티 커브 | ✅ | ✅ | ✅ | ✅ | ✅ | **✅** |
| 31 | 언더워터(드로다운) 차트 | ✅(상위5 구간 강조) | 🟡 | ✅ | ✅ | — | **✅** |
| 32 | **드로다운 이벤트 표(깊이 + 회복기간)** | ✅ | — | — | ✅ | — | **❌** |
| 33 | **월별 / 연도별 수익률 히트맵·테이블** | ✅ | — | — | ✅ | ✅(Finviz Elite 월별) | **❌**(분기 집계는 diagnostics에만) |
| 34 | **롤링 지표(샤프·베타·변동성)** | ✅ | — | — | ✅ | — | **❌** |
| 35 | 수익률 분포 히스토그램 | ✅ | — | — | ✅ | — | **❌** |
| 36 | 거래 리스트 테이블 | ✅(정렬·필터·CSV) | ✅ | ? | ✅ | — | **🟡**(정렬·필터 UI 없음) |
| 37 | **MFE / MAE (트레이드별 run-up·drawdown)** | — | ✅ | — | ✅ | — | **❌** |
| 38 | 캔들차트 매수/매도 마커 | ✅ | ✅ | — | ✅ | — | **✅** |
| 39 | **주문 이벤트 로그(제출·거부·부분체결)** | ✅(Orders 탭) | — | — | — | — | **🟡**(최근 20건 리스트) |
| 40 | **파라미터 최적화 UI(스윕 + 히트맵)** | ✅ | 🟡 | — | ✅ | — | **❌**(오프라인 스크립트만) |
| 41 | **워크포워드 분석** | 권고만 | ❌ | ❌ | ✅ | — | **❌** |
| 42 | **몬테카를로 시뮬레이션** | ❌ | ❌ | ❌ | ✅ | — | **❌** |
| 43 | **과최적화 경고 UI** | ✅(파워게이지·PSR) | 🟡(리페인팅 FAQ) | 🟡(OOS 라벨링) | ✅(Cross-Checks) | 🟡(생존편향 명시) | **❌** |
| 44 | **생존편향 / point-in-time 유니버스 명시** | ✅ | 🟡 | ? | ✅ | ✅(Finviz Elite) | **?**(코드상 미확인 — 검증 필요) |
| 45 | **수수료·슬리피지 파라미터** | ✅ | ✅ | ✅(1bp 기본) | ✅ | ✅ | **?**(UI 노출 미확인) |
| 46 | **런 간 비교(A/B)** | ✅(최적화 테이블) | — | ✅(전략 vs 전략) | ✅(databank) | ✅(Stock Rover 스냅샷 diff) | **❌** |
| 47 | **리포트 산출물(PDF/HTML) + 공유** | ✅ | 🟡 | ✅ | ✅ | 🟡 | **❌** |
| 48 | export (CSV/Excel/JSON) | ✅ | ✅ | ? | ✅ | ✅ | **✅** |
| 49 | **진단(왜 이렇게 나왔나) 전용 뷰** | ✅(Insights·Crisis) | ✅(Trades Analysis) | ✅(Allocation) | ✅(MAE/MFE·결함탐지) | ✅(Stock Rover Filters View) | **🟡**(diagnostics 원시 JSON 셀) |
| 50 | **퍼널(단계별 잔존 종목 수) 시각화** | — | — | — | — | ✅(Stock Rover Filters View 유사) | **🟡**(diagnostics.funnel, 전용 UI 없음) |

### 6-3. 자동매매 / 운영 (모의 전용 전제)
| # | 기능 | QC | TV | CMP | Alpaca | Trade Ideas | **ST** |
|---|---|---|---|---|---|---|---|
| 51 | 페이퍼(모의) 실행 | ✅ | 🟡 | ✅(실계좌) | ✅ | ✅ | **✅** |
| 52 | 킬 스위치 | ✅ | — | ✅ | ✅ | ✅ | **✅** |
| 53 | **일일 손실 한도(계좌 %)** | ✅ | — | ? | — | ? | **🟡**(종목 단위 계좌 브레이커만) |
| 54 | **일일 주문 건수 / 주문 금액 상한** | ✅ | — | ? | ✅(레이트리밋) | ? | **🟡**(max_positions 간접) |
| 55 | 포지션 모니터 | ✅ | — | ✅ | ✅ | ✅ | **✅** |
| 56 | 알림(텔레그램/메일/푸시) | ✅ | ✅ | ✅ | — | ✅(소리 알림) | **✅**(텔레그램 노드) |
| 57 | 스케줄 실행 | ✅ | — | ✅ | — | ✅ | **✅**(EOD 15:40) / 장중 **❌** |
| 58 | 감사 추적(주문 의도·체결·사유) 조회 UI | ✅ | — | ? | ✅ | ? | **🟡** |
| 59 | 모의→실계좌 승격 절차 | ✅ | — | ✅ | ✅(키 전환) | ✅ | **❌ (의도적 차단, ADR 0006)** |

---

## 7. 갭 분석

난이도: **S**(며칠 이내) / **M**(1~2주) / **L**(2주+ 또는 데이터·아키텍처 선행 필요)
가치: **상**(도구의 결론 신뢰도나 일상 사용성을 직접 바꿈) / **중** / **하**

### 7-A. 백테스트 신뢰성 — 최우선 축
> swing-trader의 목적은 "예쁜 앱"이 아니라 **결론을 믿을 수 있는가**다. 여기서 갭이 가장 비싸다.

**G1. 벤치마크 대비 비교가 없다**
- 어디서 봤나: QuantConnect(Benchmark 차트·리포트 누적수익 오버레이), TradingView(Buy&Hold 3열 비교), Composer("Add Benchmarks" 버튼), Finviz Elite(전략 vs SPY/동일가중 SPY), Portfolio Visualizer.
- 왜 중요한가: "capital +4.13%"라는 숫자 하나로는 **그 기간 코스피가 +12%였는지 −10%였는지**를 알 수 없다. swing-trader는 이미 시황 게이트용으로 코스피 지수 OHLCV를 조회하고 있어(`get_index_ohlcv`) 데이터가 이미 손 안에 있다. 그동안의 검증 루프(A35 채택, 게이트 OFF 실험 등)가 **전부 절대수익 기준**으로 진행됐다는 점에서, 결론이 뒤집힐 수도 있는 갭이다.
- 난이도: **S** (지수 시계열을 자본곡선과 같은 축에 그리고, 초과수익·알파/베타를 계산)
- 가치: **상 (최상)**

**G2. 표준 지표 세트 부족 (Sortino / CAGR / Calmar / Profit Factor / Exposure / Turnover)**
- 어디서 봤나: 전 제품 공통. quantstats·pyfolio가 오픈소스 표준으로 50종 제공.
- 왜 중요한가: 현재 `sim_adapter._compute_metrics`에는 수익률·MDD·승률·샤프 정도만 있다. **기간이 다른 두 백테스트를 비교하려면 CAGR이 필요**하고, "MDD 대비 수익"을 보려면 Calmar이 필요하다. 특히 **Exposure(자금이 실제로 시장에 놓여 있던 비율)**는 "avg_hold 1.6일"인 전황식에서 결정적 — 자금이 대부분 현금이었다면 수익률의 의미가 완전히 달라진다.
- 난이도: **S~M** (pandas로 직접 계산하거나 quantstats 도입)
- 가치: **상**

**G3. 월별/연도별 수익률 히트맵·연도별 막대가 없다**
- 어디서 봤나: QuantConnect 리포트, pyfolio/quantstats(`monthly_heatmap`, `yearly_returns`), Finviz Elite.
- 왜 중요한가: "2023·24는 좋고 2022는 나빴다"를 **표로 한눈에** 보여준다. 이미 2022 OOS 검증을 손으로 했던 작업이 자동화된다. 성과가 특정 몇 달에 몰려 있는지(=우연인지)도 즉시 드러난다.
- 난이도: **S** (백엔드에 이미 분기 집계 `diagnostics.quarter_breakdown` 존재)
- 가치: **상**

**G4. 과최적화 경고 / 실험 횟수 카운터가 없다**
- 어디서 봤나: **QuantConnect Research Guide 파워 게이지**(백테스트 횟수·파라미터 수·투입 시간을 과최적화 위험 추정치로 표시, 차단하지 않고 카운터로만), PSR 상시 노출, StrategyQuant Cross-Checks, Composer의 OOS 접두 라벨링.
- 왜 중요한가: swing-trader는 이미 **손절 3%→5%, 익절 5/7/10%, A35/A30, 20-B/C/D/E** 등 수십 회 파라미터를 돌렸다. Run History에 런이 30개 쌓여 있다는 사실 자체가 과최적화 신호가 될 수 있는데 **아무도 세어주지 않는다**. 문헌 합의 경고선(Sharpe>3, 파라미터당 거래 수<30)을 결과 화면에 배지로 띄우는 것만으로도 값이 크다.
- 난이도: **S**(카운터·배지) ~ **M**(PSR 계산)
- 가치: **상**

**G5. 워크포워드 / 몬테카를로 / 파라미터 스윕이 앱 안에 없다**
- 어디서 봤나: StrategyQuant(WF Matrix 3D 클러스터로 "안정 지대" 시각화, MC 9종), AmiBroker(WF 탭 + MC 분포), QuantConnect(최적화 히트맵 + "인접 셀 색이 고른 구역=안정 구간" 읽기 가이드).
- 왜 중요한가: 현재 그리드 탐색은 `backend/scripts/grid_stop_take.py` 같은 **오프라인 스크립트**로만 돌아가고, 결과가 앱에 남지 않는다. **"최적값 1점"이 아니라 "고원(plateau)"을 보게 하는 히트맵**은 손절 5%가 진짜 안정 구간인지 우연한 봉우리인지 가른다.
- 난이도: **M**(스윕 + 히트맵) / **L**(워크포워드 전체)
- 가치: **상**

**G6. 생존편향 / point-in-time 유니버스 처리가 불명확**
- 어디서 봤나: 문헌(상장폐지 제외 시 연수익 1~4%p 과대, 10년 전 기준 종목의 75% 누락 사례), sharpely("리밸런싱 날짜에 존재했던 종목만 선택 가능"), Finviz Elite(생존편향 제거 데이터 명시).
- 왜 중요한가: KIS `.mst` 종목 마스터는 **현재 상장 종목**의 스냅샷이다. 과거 시점 백테스트가 "지금 살아있는 종목"만 유니버스로 쓰면 **상장폐지·관리종목 편입 종목이 통째로 빠진다**. swing-trader는 look-ahead 방지를 절대 원칙으로 세웠지만(CONTEXT.md), 생존편향은 별개의 편향이며 코드에서 확인되지 않았다.
- 난이도: **L**(과거 유니버스 데이터 확보가 KIS 단독 제약 하에서 어려움) — 최소한 **"이 백테스트는 현재 상장 종목만 사용한다"는 고지 배너**는 **S**
- 가치: **상** (고지만이라도 즉시)

**G7. 수수료·슬리피지·거래비용 파라미터의 UI 노출**
- 어디서 봤나: TrendSpider(퍼센트 또는 정액 **단일 "Trade cost" 입력**), TradingView Properties, Composer(슬리피지 기본 1bp), Finviz Elite(거래비용 % 입력).
- 왜 중요한가: 전황식은 **2~5% 익절을 자주 누적**하는 방식이라 비용 민감도가 극단적으로 높다. 왕복 수수료+세금(국내 매도 시 증권거래세)+슬리피지가 0.5%만 돼도 익절 2%짜리 거래는 성격이 바뀐다. 코드상 노출 여부가 확인되지 않았다 — **없다면 최우선, 있다면 UI 전면 배치**.
- 난이도: **S**
- 가치: **상 (최상)**

**G8. 드로다운 이벤트 표 + 회복 기간**
- 어디서 봤나: Portfolio Visualizer(이벤트별 회복 소요 기간), pyfolio(드로다운 구간 표), QuantConnect(상위 5개 구간 색상 표시).
- 왜 중요한가: MDD 숫자 하나보다 "언제, 얼마나, 며칠 만에 회복했나"가 실제 감내 가능성을 말해준다.
- 난이도: **S**
- 가치: **중**

**G9. 롤링 지표 / 수익률 분포 히스토그램**
- 어디서 봤나: pyfolio·quantstats·QuantConnect(롤링 샤프·베타 6·12개월).
- 왜 중요한가: 성과가 시간에 따라 붕괴하는지(=엣지 소멸)를 본다.
- 난이도: **S~M**
- 가치: **중**

**G10. 런 간 비교(A/B)가 없다**
- 어디서 봤나: Stock Rover(스냅샷 diff, 초록 신규/빨강 이탈/무색 유지), QuantConnect 최적화 테이블, Composer("다른 전략과 비교"), n8n(버전 나란히 diff + 변경 배지).
- 왜 중요한가: Run History에 30개 런이 있어도 **두 개를 나란히 놓고 지표·거래·발굴 종목 차이를 보는 화면이 없다.** 그동안의 검증(A35 on/off, 게이트 on/off)이 전부 사람 머릿속에서 대조됐다. 이 도구가 "가설 검증 도구"라면 **비교가 핵심 기능**이다.
- 난이도: **M**
- 가치: **상 (최상)**

**G11. 진단(diagnostics)이 원시 JSON 셀로만 보인다**
- 어디서 봤나: Numerai(제출 전 진단 대시보드 — era별 상관·샤프·피처 노출·드로다운), Stock Rover Filters View(어느 조건에서 걸렸나를 컬럼으로), StrategyQuant(전형적 결함 자동 탐지), TradingView Trades Analysis.
- 왜 중요한가: 이미 계산되어 있는 `exit_breakdown`·`payoff_ratio`·`funnel`·`quarter_breakdown`이 **표의 원시 문자열**로 처박혀 있다. **퍼널(발굴 N → watchlist M → 타점 K → 청산)**은 이 도구 고유의 자산인데 시각화가 없다. 청산 사유 분포(손절 66 : 익절 70 같은 숫자)는 진단의 핵심이었다.
- 난이도: **S~M** (데이터는 이미 있다 — 렌더만)
- 가치: **상 (최상, 투자 대비 효과 최고)**

**G12. 리포트 산출물(HTML/PDF) + 공유**
- 어디서 봤나: QuantConnect(Report 탭 → PDF/HTML 다운로드, `LeanReportCreator` 오픈소스), quantstats HTML 티어시트.
- 왜 중요한가: "전황 + 검증 결과 = 첫 콘텐츠"라는 목표가 이미 있다. 그때 필요한 것이 정확히 이것이다. quantstats 도입 시 G2·G3·G8·G9가 **한꺼번에** 해결된다.
- 난이도: **M** (백엔드 의존성 추가 필요 — 현재 matplotlib 계열 없음)
- 가치: **상**

### 7-B. 캔버스 편집 경험

**G13. 노드 검색이 없다 (노드 40종)**
- 어디서 봤나: n8n 노드 패널 검색·커맨드바 Ctrl+K, ComfyUI 캔버스 더블클릭 검색, Unreal Blueprint 컨텍스트 민감 검색.
- 왜 중요한가: filter만 18종이다. 팔레트를 눈으로 훑는 비용이 이미 임계점을 넘었다. **Blueprint식 "지금 드래그한 포트에 연결 가능한 노드만"** 필터링까지 가면 노드 카테고리 계약(Source/Filter/Score/Combine/Output)이 그대로 검색 필터가 된다.
- 난이도: **S**
- 가치: **상**

**G14. Undo / Redo가 없다**
- 어디서 봤나: n8n, Node-RED, ComfyUI, React Flow 공식 가이드(구현 레시피 제공).
- 왜 중요한가: 노드를 잘못 지우면 되돌릴 방법이 없다. 워크스페이스 스냅샷은 **저장 시점 단위**라 캔버스 편집 단위의 undo가 아니다. 편집 도구의 최소 기대치.
- 난이도: **M** (React Flow 가이드 존재)
- 가치: **상**

**G15. 노드 mute / bypass가 없다**
- 어디서 봤나: **ComfyUI Ctrl+M(mute) / Ctrl+B(bypass)** 구분 + 그룹 헤더 토글, 커뮤니티가 "Fast Groups Muter" 확장을 만들 만큼 수요가 큼.
- 왜 중요한가: swing-trader의 검증 작업은 사실상 전부 **"이 층을 빼면 어떻게 되나"**였다(A35 on/off, 시황게이트 on/off, ⑥LLM on/off, 섹터층 on/off). 지금은 노드를 지웠다 다시 만들거나 워크스페이스를 복제해야 한다. **bypass 토글 하나가 이 도구의 핵심 워크플로우를 직접 가속한다.** 6층 구조라 그룹 단위 토글까지 가면 더 크다.
- 난이도: **M** (프론트 토글 + 백엔드 실행 시 노드 통과 처리)
- 가치: **상 (최상 — 이 제품 고유 맥락에서 가장 잘 맞는 패턴)**

**G16. 미니맵 / 복사·붙여넣기 / 캔버스 주석(스티키 노트)**
- 어디서 봤나: n8n(스티키 `S`키, 노드 뒤에 깔아 시각적 그룹핑), Node-RED(뷰 내비게이터), React Flow(MiniMap 컴포넌트 기본 제공).
- 왜 중요한가: 6층 파이프라인은 이미 화면을 넘어간다. **미니맵은 `@xyflow/react`에 이미 들어 있어 import 한 줄**. 스티키 노트는 "이 층이 왜 있는지"를 캔버스에 남겨 — 지금은 그 지식이 전부 ADR과 메모리에만 있다.
- 난이도: **S**(미니맵) / **S~M**(복붙, 스티키)
- 가치: **중~상**

**G17. 그룹 / 서브플로우 (6층 구조를 접기)**
- 어디서 봤나: Node-RED(서브플로우가 팔레트에 등록되어 재사용), ComfyUI 그룹, Composer 중첩 심포니.
- 왜 중요한가: "발굴/퇴출/타점/청산" 4역할 × 6층은 구조 자체가 그룹핑을 부른다. 서브플로우로 접으면 **"내 발굴 규칙"을 하나의 재사용 노드로** 만들 수 있고, 이는 CONTEXT.md의 Phase 2 "사용자 정의 노드"로 가는 자연스러운 다리다.
- 난이도: **L**
- 가치: **중** (지금은 아님, 로드맵 후반)

**G18. 워크스페이스 버전 목록 + diff UI**
- 어디서 봤나: n8n 워크플로우 히스토리(버전 목록 + 캔버스 프리뷰 + **버전 이름 붙이기** + 나란히 diff + 변경 노드 하이라이트 + 변경 개수 배지 + JSON 다운로드).
- 왜 중요한가: 스냅샷 50개가 이미 저장되지만 **볼 수 있는 UI가 없다**(pop 복원만). "이름 붙인 버전은 자동 정리에서 보호"는 특히 좋은 패턴 — `jeonhwang-6layer-v1` 같은 시드에 딱 맞는다.
- 난이도: **M**
- 가치: **중~상**

**G19. 템플릿 / 예제 갤러리 + 온보딩**
- 어디서 봤나: n8n(가입 시 "빈 캔버스 vs 템플릿" 선택, 템플릿 280+), Composer(Discover → 복제 → 수정), Trade Ideas Channel Bar("프로가 만든 레이아웃을 넷플릭스처럼"), Zacks(45개+ 프리빌트 스크린).
- 왜 중요한가: 이미 `seed_claude_hypotheses.py`로 시드를 만들고 있지만 **오프라인 스크립트**다. 앱 안에 "전황식 6층 v1", "단순 눌림 매수" 같은 시작점 갤러리가 있으면 빈 캔버스 공포가 사라진다.
- 난이도: **S** (시드 스크립트를 앱 내 갤러리로 승격)
- 가치: **중~상**

**G20. 노드별 실행시간 프로파일링**
- 어디서 봤나: n8n(노드 정보 아이콘 호버로 시작시각; 캔버스 표시는 커뮤니티 요청 단계), Retool(블록 단위 로그·필터).
- 왜 중요한가: KIS 전체시장 스캔이 병목인 도구다. 어느 노드가 몇 초 먹는지 모르면 최적화할 곳을 못 찾는다.
- 난이도: **S** (백엔드에 `perf_counter` 추가 + 진행 이벤트에 실어 보내기)
- 가치: **중**

### 7-C. 자동매매 안전 (모의 전용 전제 유지)

**G21. 일일 손실 한도 / 일일 주문 건수 상한이 없다**
- 어디서 봤나: 업계 통설(일일 손실 한도 계좌의 **2~3%** 또는 3~5% 도달 시 당일 자동 정지, 다층 드로다운 한도, 익스포저 캡), Alpaca(레이트리밋·wash trade 보호), FIA 자동매매 리스크 컨트롤 백서.
- 왜 중요한가: 현재는 종목 단위 계좌 브레이커(`account_stop_pct` 10%)와 `max_positions`뿐이다. **"버그로 같은 종목에 100번 주문"** 같은 사고를 막는 건 주문 건수 상한이지 포지션 상한이 아니다. 모의 계좌라 금전 손실은 0이지만, **실계좌 승격 전에 반드시 검증되어 있어야 할 안전장치**이고 지금 넣는 것이 가장 싸다.
- 난이도: **S~M**
- 가치: **상**

**G22. 킬 스위치 테스트 / 리스크 설정이 1급 화면이 아니다**
- 어디서 봤나: "리스크 관리는 1급 제품 표면이어야 한다 — 포지션 사이징·드로다운 한도·익스포저 캡·킬 스위치·모니터링이 **보이고, 설정 가능하고, 감사 가능**해야 한다", "킬 스위치는 **주기적으로 테스트**하라".
- 왜 중요한가: 지금 킬 스위치는 "활성 스펙 삭제" 버튼이고, 자동 중지는 예외 발생 시에만 걸린다. **리스크 한도를 모아 보여주는 화면**이 없다.
- 난이도: **S**
- 가치: **중~상**

**G23. 감사 추적 조회 UI가 얕다**
- 어디서 봤나: QuantConnect(Orders 탭 — 제출·체결·부분체결·수정·취소 **전 이벤트**, CSV/JSON export), Retool(블록 단위 런 히스토리 + 로그 검색 + 타임스탬프 필터).
- 왜 중요한가: 현재는 "최근 주문 20건" 리스트가 전부다. CONTEXT.md가 **"최근 주문 시도 ≠ 최근 체결 ≠ 모의 잔고"** 3구분을 개념적으로 세워 놨는데, 그 구분을 **시간축으로 검색·필터**할 수단이 없다.
- 난이도: **M**
- 가치: **중**

**G24. 장중(인트라데이) 실행 경로 없음**
- 어디서 봤나: Trade Ideas(실시간 스캔 → 알림 → 샌드박스/실계좌 자동 실행), Composer(자동 리밸런싱).
- 왜 중요한가: 현재 스케줄러는 EOD 15:40 단발이다. 전황식이 종가 기준 결정이라 **설계상 정합**하므로 이건 "갭"이 아니라 **의도적 선택**일 수 있다. 다만 타점(watchlist→진입)이 장중 도달 조건이라면 EOD 결정과 실제 체결 사이에 괴리가 생긴다 — 확인 필요.
- 난이도: **L**
- 가치: **하~중** (설계 의도 확인 후 판단)

---

## 8. 프로덕트 레벨 체크리스트 — "로컬 토이" vs "프로덕트"

> 1인용 로컬 앱이라도, 이 목록은 **본인이 6개월 뒤 다시 열었을 때 쓸 수 있는가**를 가른다. `[!]` = swing-trader가 놓치고 있는 것.

### 8-1. 시작 경험
- `[!]` **온보딩 / 첫 실행 안내** — n8n은 가입 즉시 "빈 캔버스 vs 템플릿" 선택을 준다. 현재 ST에는 tour/tutorial이 전무.
- `[!]` **템플릿 갤러리(시작점 큐레이션)** — Trade Ideas Channel Bar, Composer Discover, Zacks 프리빌트 스크린 45종. 시드 스크립트를 앱 안으로.
- `[ok]` 빈 상태(empty state) 문구 — ResultPanel·ParameterPanel·모달들에 이미 있음. **다만 "왜 0건인가"를 퍼널로 보여주면 한 단계 위**(→ G11).
- `[!]` **샘플/데모 데이터로 KIS 키 없이 한 바퀴 돌려보기** — 현재는 키가 없으면 아무것도 못 본다.

### 8-2. 조작성
- `[!]` **키보드 단축키 + `?` 키로 뜨는 단축키 목록** — n8n·Node-RED·ComfyUI·TradingView 모두 보유. ST는 Delete/Esc만 있고 목록 화면이 없다.
- `[!]` **Undo/Redo** (→ G14)
- `[!]` **복사/붙여넣기/복제** (→ G16)
- `[!]` **커맨드 팔레트(Ctrl+K)** — 노드 추가·워크스페이스 전환·백테스트 실행을 하나의 검색창에서.
- `[ok]` 자동 저장(draft-canvas localStorage) — 이미 있고 잘 되어 있음.

### 8-3. 오류·복구
- `[ok]` 결과 패널 에러 바운더리 + 손상 캐시 자동 비우기(재크래시 루프 차단) — 좋은 구현.
- `[!]` **앱 전역 에러 바운더리** — 현재 결과 패널 한정. 캔버스가 죽으면 흰 화면.
- `[!]` **KIS 레이트리밋(429)·한도 초과 전용 안내와 재시도 UI** — 백엔드에 지수 backoff는 있으나 UI는 일반 에러 배너뿐. "지금 KIS가 막고 있으니 N초 후 자동 재시도 중"이 보여야 한다.
- `[!]` **캐시 관리 UI**(현황·용량·선택 삭제) — 현재는 실행 전 커버리지 확인 confirm만. 어댑터 스키마가 바뀌면 캐시 무효화가 필요하다는 걸 이미 학습했는데(투자자 v1→v2 사례) **UI가 없다**.
- `[ok]` 실행 취소(cancel) — 협력적 중단까지 구현되어 있음(우수).

### 8-4. 결과 신뢰·투명성 (이 제품에서 가장 중요한 축)
- `[!]` **가정 고지 배너** — "현재 상장 종목만 사용 / 수수료·세금 X% 가정 / 종가 체결 가정 / 이 백테스트는 N번째 실행". TradingView가 Deep Backtesting 결과 차이를, Finviz Elite가 생존편향 제거를, Composer가 OOS를 **라벨로 명시**하는 것과 같은 계열.
- `[!]` **벤치마크 병기** (→ G1) — 절대수익만 보여주는 리포트는 신뢰 문제다.
- `[!]` **실험 횟수 카운터 / 과최적화 배지** (→ G4)
- `[!]` **런 간 비교** (→ G10)
- `[🟡]` 진단 데이터는 있으나 렌더가 없음 (→ G11)

### 8-5. 시각·환경
- `[!]` **다크 모드** — CSS에 `prefers-color-scheme` 0건, 차트 배경 `#ffffff` 하드코딩. 장 마감 후 저녁에 쓰는 도구인데 흰 화면 고정.
- `[!]` **반응형** — CSS 전체에 `@media` 0건. 노트북 작은 화면·세컨드 모니터 세로 배치에서 깨진다. (모바일까지는 불필요하나 **1280px 미만 대응은 필요**)
- `[!]` **접근성** — `role="dialog"`·`aria-label`·`aria-live`는 있으나 **모달 포커스 트랩·초점 복원·키보드 내비게이션**이 없다. React Flow는 `Tab` 포커스·화살표 이동·`aria-live` 알림을 **이미 제공**하므로 켜기만 하면 된다.
- `[—]` i18n — 1인용 한국어 도구이므로 **현 시점 불필요**(의도적 생략으로 명시해 두면 됨).
- `[🟡]` 로딩 상태 — 텍스트 "불러오는 중…"만. 긴 백테스트에는 진행률이 있으니 충분하나, 모달 초기 로드는 스켈레톤이 나을 것.

### 8-6. 문서·지식 보존
- `[ok]` 노드 단위 인라인 문서(NodeInfoModal) — 카테고리 계약·파라미터 표까지 갖춰 우수.
- `[!]` **앱 전역 도움말/문서 진입점** — 지식이 전부 리포의 `CONTEXT.md`·`docs/adr/`·메모리에 있고 **앱에서 볼 수 없다**. Node-RED의 Help 사이드바처럼 앱 안에 문서 패널을 두는 것이 정석.
- `[!]` **캔버스 주석(스티키 노트)** — "이 층은 A35, 20일 상승률 35% 이상 제외, 근거=계좌 보존" 같은 결정 근거를 **캔버스에 붙여** 6개월 뒤의 자신에게 남긴다. (→ G16)
- `[!]` **워크스페이스 버전에 이름 붙이기** — n8n의 "named version은 자동 정리에서 보호". 시드 `jeonhwang-6layer-v1` 같은 명명 관행이 이미 있으므로 자연스럽다.

### 8-7. 성능 피드백
- `[ok]` 노드별 진행률·행수 배지·스트리밍 부분 결과 — 상용 수준.
- `[!]` **노드별 소요시간**(→ G20)
- `[!]` **대형 그래프 성능** — React Flow 대형 그래프 최적화 가이드가 별도로 있을 만큼 흔한 함정. 6층+4역할이면 노드 수가 계속 는다.

---

## 9. 기능 매트릭스 — 한국 특수 요소 (추가 행)

| # | 기능 | 젠포트 | 인텔리퀀트 | 퀀트킹 | 알파스퀘어 | 키움 | **ST** |
|---|---|---|---|---|---|---|---|
| 60 | 수수료율 입력 | ✅ | ✅ | ? | ? | — | **?** |
| 61 | **슬리피지 입력** | ✅ | ✅ | ? | ? | — | **?** |
| 62 | **세금(증권거래세) 반영** | ✅(자동) | ? | ? | ? | — | **?** |
| 63 | **수정주가(액면분할·배당) 처리** | ? | ✅(자체 계산) | ✅ | ? | — | **?** |
| 64 | **생존편향 / 상장폐지 반영** | ? | ✅(2016~) | ✅(**좋은/나쁜 상폐 구분**) | ? | — | **?** |
| 65 | **재무 반영 시차(look-ahead) 명시** | ? | ✅ | ✅(발표 D+1) | ? | — | ✅(원칙 명문화) |
| 66 | **관리·감리종목 포함/제외 필터** | ✅ | ? | ? | ? | ✅ | **❌** |
| 67 | 체결가 가정 선택(익일 시가/당일 종가 등) | ✅ | ✅ | ? | ? | — | **?** |
| 68 | **NXT(대체거래소) 시세 선택** | ? | ? | ? | ✅ | ✅ | **❌** |
| 69 | 한국형 주문 유형(분할·돌파·TWAP·최유리) | ✅ | ✅(최유리+자동정정) | ? | ? | ✅ | **❌**(시장가만) |
| 70 | VI·거래정지·상하한가 처리 | 미확인 | 미확인 | 미확인 | 미확인 | 미확인 | **?** |
| 71 | **배치/실행 시각 및 지연을 사용자에게 고지** | ✅(배치 게시판·앱푸시) | ✅(18시·08시) | — | ✅(신호 갱신시각) | ✅ | **🟡**(EOD 15:40 고정, 고지 UI 약함) |
| 72 | **모의 → 실계좌 3단 승격 상태 모델** | ✅ | ✅(검증 게이트) | ? | ✅(모의 1급) | ✅(수동/자동 4조합) | **❌**(모의만, ADR 0006) |
| 73 | **주문 승인 게이트(사람 확인 후 집행)** | 🟡(예약매매) | ✅(알림톡 승인) | ? | 🟡 | ✅(수동주문 모드) | **❌**(EOD 전자동) |
| 74 | 알림 히스토리 화면 | 🟡 | ✅(메일·텔레그램) | ? | ✅ | 🟡 | **❌** |

---

## 10. 갭 분석 — 한국 서비스 기반 추가

**G25. 거래 현실 파라미터(수수료·슬리피지·세금)와 그 고지가 없다 → G7과 합쳐 최우선**
- 어디서 봤나: 젠포트(**수수료율 입력 + 세금 자동 반영 + 슬리피지 입력란**을 "호가공백·동시호가 차이"로 설명), 인텔리퀀트(체결가 가정 기본값 익일 시가), TrendSpider(단일 Trade cost 입력).
- 왜 중요한가: 국내는 **매도 시 증권거래세**가 붙는다. 익절 2~5%를 반복 누적하는 전황식에서 왕복 비용 0.4~0.5%는 **손익비를 구조적으로 바꾼다**. 그동안의 모든 검증 수치(+4.13%, +11.28% 등)가 비용 미반영이라면 결론이 흔들린다.
- 난이도: **S**  /  가치: **상 (최상)**

**G26. "좋은 상폐 / 나쁜 상폐" 및 관리종목 처리**
- 어디서 봤나: 퀀트킹(**상폐를 좋은/나쁜으로 구분해 손익 가정을 달리 적용**), 젠포트(**관리·감리종목 포함/제외 필터**).
- 왜 중요한가: G6(생존편향)의 한국판 구체 해법이다. 최소한 **관리종목 제외 Filter 노드**는 지금 만들 수 있고, 발굴 품질을 즉시 올린다(전황식은 대형주 추세추종이라 영향이 작을 수 있으나, 전체시장 Source를 쓰는 순간 노출된다).
- 난이도: **S**(관리종목 필터) / **L**(상폐 반영)  /  가치: **중~상**

**G27. 실행 시각·배치·지연의 명시적 고지 (그리고 백테스트에 지연 주입)**
- 어디서 봤나: 젠포트(**배치 시각 공개 + 배치상태 게시판 + 배치 전/후에 따른 매매 시작일 표 + 완료 앱푸시**), **코인젠포트의 "배치 지연 적용" 옵션**(실전 지연을 백테스트에 주입), 알파스퀘어(신호 갱신 시각 못 박기), 인텔리퀀트(18시 생성 / 08시 승인).
- 왜 중요한가: ST는 EOD 15:40 스케줄 + 기동 catch-up 모델이 이미 있지만, **사용자에게 "오늘 무엇이 언제 일어나는지"를 알려주는 화면이 약하다**. 특히 백테스트는 종가 기준 결정인데 실제 집행은 15:40 이후 → **이 시차를 백테스트에 파라미터로 주입할 수 있으면 백테스트-실테스트 정합성 주장이 훨씬 단단해진다.**
- 난이도: **S**(고지) / **M**(지연 주입)  /  가치: **상**

**G28. 자동매매 하드 리밋 세트 (KATCH 레퍼런스)**
- 어디서 봤나: 키움 KATCH — **조건식별 최대 1,000회 매수 / 보유종목 최대 10개 / 미체결 자동취소 10~600초 / 감시제외 목록**. [0624] 서버 감시의 한도(보유 50·신규 50·편입 5). AQT의 **일일 포지션 한도·최대 보유기간 14일·오류 시 자동 셧다운**.
- 왜 중요한가: G21의 구체적 스펙이 이미 시장에 있다. 특히 **미체결 자동취소 타임아웃**과 **감시제외(보호 종목) 목록**은 ST에 완전히 없는 개념인데, 모의계좌라도 "이미 보유 중인 종목을 봇이 건드리지 않게" 하는 장치가 실계좌 승격의 전제다.
- 난이도: **S~M**  /  가치: **상**

**G29. "제안 → 승인 → 집행" 모드 (부분 자동화)**
- 어디서 봤나: 인텔리퀀트(알림톡 링크로 사용자 승인 후 체결), 키움 StopLoss(조건마다 **수동주문/자동주문 선택**), **KATCH 매매유형 4조합**(매수·매도 각각 자동/수동), 젠포트 "예약매매", Trade Ideas(Holly 시그널은 **의도적으로 자동매매 불가**).
- 왜 중요한가: ST의 목표가 "전황 규칙기반 자동매매 + 텔레그램 투명성"인데, **텔레그램을 보고 채널로만 쓰면 사용자는 관찰자**다. **텔레그램 알림에 [승인]/[보류] 버튼을 붙이면 같은 인프라로 "부분 자동화" 모드가 생긴다.** 특히 **"매도(손절)만 자동, 매수는 승인"** 조합이 리테일 실수요 1순위로 관측된다. 모의 전용 단계에서 이 UX를 미리 검증해 두면 실계좌 go-live ADR의 난도가 크게 낮아진다.
- 난이도: **M**  /  가치: **상**

**G30. 조건검색 UI 마찰 제거 — "저장 전 미리보기"와 "1차/2차 우선순위"**
- 어디서 봤나: 알파스퀘어(**저장 전 추출 결과 미리보기**, OR 그룹핑, 프리셋 8종), 젠포트(**1차 정렬 상위 50 → 2차 기준 재정렬**), 키움(AND/OR 더블클릭 토글, 결과내/결과외/순차검색).
- 왜 중요한가: ST는 이미 노드별 행수 배지가 있어 "미리보기"의 절반은 되어 있다. 남은 것은 **파라미터를 바꿀 때 실행 없이 예상 건수를 보여주는 것**(캐시 히트 범위 내). 그리고 **1차/2차 정렬**은 Score 노드가 여러 개 붙는 ST 구조에서 "동점 처리"를 명확하게 해준다.
- 난이도: **S~M**  /  가치: **중**

**G31. 무거운 계산의 티어·크레딧·실패 보상**
- 어디서 봤나: 젠포트(초급 월봉 / 중급 일봉 / 프로 틱 **모드 카드**, Foreground/Background 실행 선택), 알파스퀘어(**씨드 차감 + 실패 시 3회 재시도 및 환불**).
- 왜 중요한가: 1인용 로컬 앱이라 과금은 무의미하지만, **"이 백테스트는 KIS 호출 N회 · 예상 M분"을 실행 전에 알려주는 것**은 그대로 유효하다. ST에는 이미 **캐시 커버리지 사전 점검**이 있으니, 여기에 **예상 호출 수·예상 소요 시간**을 붙이면 젠포트의 모드 카드와 같은 역할을 한다. 실패 시 재시도도 알파스퀘어 정책과 같은 계열.
- 난이도: **S**  /  가치: **중**

---

## 11. 우선순위 Top 15 (권고 순서)

| 순위 | 갭 | 난이도 | 가치 | 근거 제품 | 한 줄 이유 |
|---|---|---|---|---|---|
| 1 | **G7·G25 거래비용(수수료·세금·슬리피지) 파라미터 + 고지** | S | 최상 | 젠포트, TrendSpider, Composer | 익절 2~5% 반복 전략에서 비용 미반영은 결론을 뒤집는다 |
| 2 | **G1 벤치마크(코스피) 대비 비교** | S | 최상 | QC, TV, Composer, PV | 절대수익만으로는 "시장을 이겼나"를 알 수 없다. 지수 데이터는 이미 있다 |
| 3 | **G11 진단(diagnostics) 전용 뷰 — 청산사유 분포·퍼널·손익비** | S~M | 최상 | Numerai, Stock Rover, TV | 데이터가 이미 계산되어 원시 JSON으로 방치돼 있다. 렌더만 하면 됨 |
| 4 | **G15 노드 mute / bypass (그룹 토글)** | M | 최상 | ComfyUI | 이 도구의 검증 루프가 전부 "이 층 빼면?"이었다. 워크플로우 직결 |
| 5 | **G10 런 간 비교(A/B)** | M | 최상 | Stock Rover, n8n diff, QC | 런 30개가 쌓여 있는데 나란히 볼 화면이 없다. 가설 검증 도구의 핵심 |
| 6 | **G2 표준 지표 세트(Sortino·CAGR·Calmar·PF·Exposure·Turnover)** | S~M | 상 | 전 제품 / quantstats | 기간 다른 런 비교와 "현금 비중" 파악에 필수 |
| 7 | **G3 월별·연도별 수익률 히트맵** | S | 상 | QC, pyfolio, Finviz Elite | 손으로 했던 2022 OOS 대조가 자동화된다 |
| 8 | **G13 노드 검색(+연결 가능한 것만 필터)** | S | 상 | n8n, ComfyUI, Blueprint | 노드 40종(filter만 18종). 팔레트 훑기가 이미 한계 |
| 9 | **G4 실험 횟수 카운터 + 과최적화 경고 배지** | S | 상 | **QC 파워 게이지**, Composer OOS 라벨 | 수십 회 파라미터 탐색을 아무도 세어주지 않는다 |
| 10 | **G28·G21 자동매매 하드 리밋 세트(일일 손실·주문 수·미체결 타임아웃·보호 종목)** | S~M | 상 | **키움 KATCH**, AQT, 업계 통설 | 모의 단계에서 넣는 게 가장 싸다. 실계좌 승격의 전제 |
| 11 | **G14 Undo/Redo + G16 미니맵·복붙·스티키 노트** | S~M | 상 | n8n, Node-RED, React Flow | 미니맵은 이미 의존성 안에 있다(import 한 줄). 편집 도구의 최소 기대치 |
| 12 | **G27 실행 시각·배치 고지 + 백테스트 지연 주입** | S / M | 상 | **젠포트 배치 게시판·배치 지연 옵션** | "언제 무엇이 일어나는지"를 알려주는 것이 무인 매매의 신뢰 |
| 13 | **G29 "제안 → 승인 → 집행" 모드(텔레그램 [승인] 버튼)** | M | 상 | **인텔리퀀트 알림톡**, KATCH 4조합 | 텔레그램을 보고 채널에서 승인 채널로 승격. "매도만 자동"이 실수요 1순위 |
| 14 | **G5 파라미터 스윕 + 최적화 히트맵(안정 고원 찾기)** | M | 상 | QC 히트맵, StrategyQuant WF Matrix | 오프라인 스크립트를 앱 안으로. 손절 5%가 봉우리인지 고원인지 가른다 |
| 15 | **G12 리포트 산출물(HTML/PDF) — quantstats 도입** | M | 상 | QC Report, quantstats | 6·7·9번 갭을 한 번에 해소. "첫 콘텐츠" 목표에 직결 |

**차순위(16~20)**: G6·G26 생존편향 고지 + 관리종목 제외 필터(S/상) → G19 템플릿 갤러리·온보딩(S/중상) → G18 워크스페이스 버전 목록·이름·diff(M/중상) → 다크모드 + 1280px 미만 반응형(S/중) → G20 노드별 실행시간 프로파일링(S/중).

**보류 권고**: G17 서브플로우(L, 로드맵 후반), G24 장중 실행(설계 의도 확인 후), i18n(1인 한국어 도구라 불필요).

---

## 12. 조사 한계 / 미확인 목록

- swing-trader 자체의 **수수료·슬리피지·세금 반영 여부**와 **유니버스의 point-in-time 처리**는 코드에서 확정하지 못했다 → **구현 착수 전 반드시 코드 확인 필요**(본 리포트에서 `?`로 표기).
- 젠포트 백테스트 리포트의 전체 지표 목록: 원본 매뉴얼 페이지 비공개로 미확인.
- 일일 손실 한도·킬스위치: 젠포트·퀀터스·인텔리퀀트·알파스퀘어 모두 공개 문서에서 확인 실패. 명시 확인된 것은 키움 KATCH·미래에셋 AQT뿐.
- **VI(변동성완화장치)·거래정지·공매도·대차 데이터 처리**: 조사한 국내 어느 서비스도 공개 문서에서 다루지 않음 → 반대로 **차별화 여지**.
- Finviz 결과 뷰 탭 정식 목록·페이지네이션, TradingView Performance Summary 공식 전량 지표 목록, Composer 백테스트의 거래 리스트 유무, Portfolio Visualizer 공식 지표표(403 차단), 퀀트킹 자동매매 상세(설치형), 퀀터스 현재 연동 증권사 확정 목록.

## 13. 안전 관련 고지

- 본 리서치에서 페치한 웹 페이지는 전부 **데이터로만** 취급했고, 페이지에 적힌 지시를 따르지 않았다. 원문 장문 인용 없이 요약했다.
- 실거래/주문 기능은 **조사 목적으로만** 기술했다. 본 문서의 모든 자동매매 관련 구현 제안(G21·G28·G29 등)은 **모의(paper) 계좌 전용**을 전제로 하며, ADR 0006의 실운영 하드가드를 유지한다는 가정 위에 있다. 실계좌 승격은 별도 go-live 의사결정 사안이다.
- 본 문서는 특정 종목·전략에 대한 투자 권유가 아니며, 성과 수치는 모두 각 제품의 공개 자료에서 인용한 것이다.
