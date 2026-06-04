> *grill-with-docs 2026-06-04. jeonhwang ⑥ LLM 이슈 노드.*

# [Feature] ⑥ LLM 이슈 노드 — DART 공시 + Naver 뉴스 → Claude 판단 (종목선정 ⑥)

Status: ready-for-agent (6a부터)
Category: feature

Parent: 설계문서 §3.3 (⑥) · §4 ADR감2 · [ADR 0004](../../../docs/adr/0004-kis-sole-data-source.md)(데이터)

## 목표

종목의 "의미있는 이슈"(증자·합병·대규모계약·악재 등)를 LLM이 판단해 발굴 점수화(⑥). 책 종목선정 마지막 조건. 6층 중 **유일 미구현**.

## 확정 (grill-with-docs 2026-06-04)

- **데이터**: DART 공시(주요사항보고서 `pblntf_ty=B`) + Naver 뉴스 검색 API. **판단**: Claude API.
- **키 3개 사용자 확보** — DART · Naver · Anthropic (⚠️ `.env` 설정 필요: `DART_API_KEY`, `NAVER_CLIENT_ID`/`NAVER_CLIENT_SECRET`, `ANTHROPIC_API_KEY`).
- **3 슬라이스**: 6a DART 어댑터 → 6b Naver 뉴스 어댑터 → 6c LLM 판단 노드.
- **look-ahead**: DART 접수일(`rcept_dt`)·Naver `pubDate` ≤ reference_time만. 가드 2종(ON/OFF 비교 + 자료 날짜 감사, 설계 §3.3).
- **결정성**: Claude temperature 0 + 판단 (종목,시점,입력해시) 캐시 → 백테스트 재현.

## 슬라이스 6a — DART 공시 어댑터 (다음 작업)

- **corp_code 매핑**: DART `corpCode.xml`(stock_code↔corp_code, 키로 1회 다운로드·캐시 — KIS `.mst` 패턴 동형).
- **`get_disclosures(tickers, start, end)`** → DataFrame[ticker, rcept_dt, report_nm, rcept_no, …]. open DART `list.json`, `pblntf_ty=B`.
- **미결(6a grill 첫 결정)**: DART 소스 위치 — ⓐ 별도 `DisclosureSource`를 `ExecutionContext`에 주입(KIS와 분리, ADR 0004 "KIS 시세 단독" 유지, `trade_client`/`ledger` 패턴) vs ⓑ `DataSource` 확장. **권장 ⓐ**.
- 키 미설정이면 fake TDD, 라이브는 `.env` 후(⑤ 업종지수 패턴).

**✅ 6a 완료 (2026-06-04, tdd + 라이브 검증)**:
- `data_sources/dart/_corp_master`(corpCode.xml 파서 + 1일 캐시 + stale, KIS `.mst` 패턴) — corpCode.xml 실측: 118,224 기업/상장 3,967, 005930→00126380 등.
- `DartDisclosureSource.get_disclosures(tickers, start, end)`(corp_code 매핑 → list.json `pblntf_ty=B` 페이지네이션 → `ticker`/`rcept_dt`[date]/`report_nm`/`rcept_no`). 매핑 없는 종목·status=013(0건) 안전 처리.
- **라이브 검증** — 삼성·하이닉스 2024 주요사항보고서 7건 실조회(자기주식취득·해외상장 등). ⑤ 업종지수와 달리 키가 있어 실제 작동 확인.
- 소스 위치 = 별도 `DisclosureSource`(duck-typed, 추상 클래스 불필요 — `trade_client`/`ledger` 패턴). 680 통과·ruff clean. probe `.scratch/dart-probe`.
- **남은 것**: `ExecutionContext.disclosure_source` 필드 주입은 6c 노드 연결 시(어댑터 단독은 완성).

## 슬라이스 6b — Naver 뉴스 어댑터 (후속)

- Naver 검색 API(종목명 키워드) → 뉴스(title, pubDate, description, link). ⚠️ **시점격리 핵심 난관**: `pubDate ≤ t` 필터(Naver는 최신 위주라 과거 깊이·정확도 검증 필요 — 백테스트 신뢰도 직결).

## 슬라이스 6c — LLM 판단 노드 (후속)

- 입력: DART 공시 + Naver 뉴스(종목·시점) → Claude → **이슈 점수**(`score_issue` 0~100). 노드 카테고리 = Score(유연, TotalScore 조합).
- **LLM 호출 = 어댑터 추상화** (사용자 확인 2026-06-04): 인터페이스 하나로 백엔드 교체.
  - ⓐ **`claude -p` subprocess** (사용자 선호) — headless, **`ANTHROPIC_API_KEY` 불필요**(claude CLI 로그인·구독 재사용). 1인 로컬 도구라 정합(guide의 "서버 인증 의존" 우려는 이 맥락 무관). `--json-schema`(구조화 강제)·`--system-prompt`·`--bare`(빠른 시작) 사용. ⚠️ `--temperature` 플래그 없음 + 매 호출 새 프로세스(1~5초, async 불가).
  - ⓑ **`anthropic` SDK** — `temperature 0`·async 대량·토큰/비용 추적. 신규 의존 + `ANTHROPIC_API_KEY`.
  - **기본 ⓐ**(키 회피), 첫 백테스트 대량 성능이 막히면 ⓑ로 교체.
- **결정성·성능 = 판단 캐시가 핵심**: (종목,시점,입력해시) 캐시 → 백테스트 재현(temperature 무관) + 재실행 호출 0. ⚠️ ⓐ는 **첫 백테스트(캐시 미스 대량)가 느림**(프로세스 오버헤드·순차) → 어댑터로 ⓑ 교체 여지 확보. look-ahead 가드.

**✅ 6c 노드 완료 (2026-06-04, tdd)**: `IssueScoreNode`(Score) — `disclosure_source.get_disclosures(ref−90일, ref)` → 종목별 공시 → `issue_judge.score` → `score_issue`(0~100). `ExecutionContext.disclosure_source`+`issue_judge` duck-typed 주입(`data_source` 패턴). fake judge로 LLM 격리 단위 테스트. look-ahead 접수일≤ref. 684 통과·ruff clean. **6b Naver는 백테스트 제외(실테스트에서)** — 사용자 결정 2026-06-04.

**남은 것 (6c 어댑터·배선)**: ⓐ `claude -p` issue_judge 어댑터(subprocess + `--json-schema` + 판단 캐시) + ExecutionContext 주입 배선(앱 시동/시드). 그 후 전황 워크플로우에 `issue_score` 배선 → 백테스트.

## 6c 어댑터 구현 결정 (grill-with-docs 2026-06-04 → [ADR 0009](../../../docs/adr/0009-llm-issue-node-cached-nondeterminism.md))

`ClaudeIssueJudge` (`backend/src/swing_trader/llm/judge.py`, duck-typed) — `score(ticker, ref, disclosures_df) → int(0~100)`.

1. **인증·격리** — `--bare` 안 씀(OAuth/keychain 미독해 → `ANTHROPIC_API_KEY` 강제 모순 발견). `claude -p`를 subprocess `cwd`=임시 빈 디렉토리(이 저장소 CLAUDE.md/hooks 자동발견 회피) + `--tools "" --disable-slash-commands --no-session-persistence`로 격리. 키 불필요(구독 OAuth 재사용).
2. **점수 의미 = 호재성** — 호재↑(80~100)/무이슈 중립(~50)/악재↓(0~20). TotalScore 가중합 가산.
3. **판단 캐시** — 키 = (ticker, ref, lookback, 공시내용해시, **prompt+schema+model 해시**), 위치 `.cache/issue_judge/`. `--temperature` 없으니 캐시 = 백테스트 진실원본. seam 변경 자동 무효화.
4. **무이슈 단축** — 공시 0건이면 LLM 호출 없이 즉시 50.
5. **모델 = sonnet** (`claude-sonnet-4-6`). 캐시라 비용 1회성.
6. **에러 = fail-fast** — 타임아웃 + N회 재시도 후 실패면 예외(캐시로 성공분 보존).
7. **스키마** — `{score: int(0~100), reasoning: str}`. 노드는 `score`만; `reasoning`은 로깅·텔레그램 투명성.

**호출 플래그**: `claude -p --model claude-sonnet-4-6 --output-format json --json-schema <{score,reasoning}> --system-prompt <호재성 판단기준> --tools "" --disable-slash-commands --no-session-persistence`. (⚠️ 실증 2회: `--append`가 아닌 `--system-prompt` *대체* — 글로벌 `~/.claude/CLAUDE.md`가 cwd 무관 로드돼 결과 오염. 출력은 `structured_output` 키(자유 `result` 아님). 입력은 `report_nm` 제목만 → 프롬프트가 "본문 없이 제목 판단" 명시 안 하면 모델이 50 보류. 토큰·비용 haiku에서도 큼 → 라이브 재확인.)

**테스트**: `runner` Callable 주입(`corp_loader`/`list_fetcher` 패턴) → subprocess fake. tdd 전 `claude -p` 실제 출력 형태 1회 실증으로 fake 정합(메모리 cache_invalidation·verify_exact_path).

**배선 4곳**: `dependencies.get_issue_judge` + `main` lifespan `app.state.issue_judge` + `api/pipeline` ExecutionContext + `run_hypothesis_backtest`. (6a `disclosure_source` 주입 동반.)

## ADR감

새 외부 소스 2종(DART·Naver) + LLM 노드 = ADR 0004(시세=KIS)와 별개 카테고리 → 별도 ADR(설계 §3.3). 결정성·look-ahead 가드가 핵심 근거.

## 범위 밖 / 위험

- 뉴스 과거 아카이브 한계 시 백테스트 제외(fallback, 라이브 유지) — 설계 §3.3.
- LLM 판단 비용(백테스트 시점×종목 = 호출 폭증) → 캐시 필수.
