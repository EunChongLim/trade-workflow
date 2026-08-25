# ⑥ LLM 이슈 노드 — 비결정 외부 판단을 캐시로 결정화

종목선정 ⑥(증자·합병·대규모계약·악재 등 "의미있는 이슈"의 호재성)은 규칙으로 환원되지 않아 LLM 판단이 필요하다. LLM은 비결정적이고 외부 의존이라 CONTEXT.md 핵심 원칙 둘(**백테스트 결정성**·**look-ahead 방지**)과 충돌한다. 이를 **판단 캐시 + 접수일 필터**로 해소하고, 호출은 `claude -p` subprocess로 한다(키 불필요).

## 결정

1. **판단기는 어댑터**(`ClaudeIssueJudge`, duck-typed) — `score(ticker, ref, disclosures) → 0~100` 호재성. `ExecutionContext`에 `issue_judge`로 주입(노드 stateless 유지, `trade_client`/`ledger` 패턴). 백엔드 교체 가능(claude -p ↔ SDK).

2. **결정성 = 판단 캐시가 진실원본** — `claude -p`에 `--temperature` 플래그가 없어 호출은 비결정적이다. 그래서 결정성을 호출이 아니라 **캐시**가 담당한다: 키 = `(ticker, reference_time, lookback, 공시내용해시, prompt+schema+model 해시)`. 첫 백테스트가 캐시를 채우면 이후 재실행은 hit → 동일 결과. **캐시 파일이 곧 백테스트 입력 데이터의 일부**다. seam(프롬프트·스키마·모델)을 바꾸면 키가 달라져 옛 점수가 자동 무효화된다(데이터 어댑터 cache-invalidation 원칙의 자동화).

3. **호출 = `claude -p`, OAuth 재사용** — `--bare`는 OAuth/keychain을 안 읽어 `ANTHROPIC_API_KEY`를 강제하므로 **쓰지 않는다**. 대신 subprocess `cwd`를 임시 빈 디렉토리로 둬 이 저장소의 `CLAUDE.md`/hooks 자동발견을 회피하고, **`--system-prompt`로 시스템 프롬프트를 통째 *대체***(글로벌 `~/.claude/CLAUDE.md`는 cwd와 무관하게 로드되므로 `--append-system-prompt`가 아니라 대체여야 차단된다 — 실증 확인)하며, `--tools "" --disable-slash-commands --no-session-persistence`로 격리한다. 구독 로그인을 재사용해 키가 불필요(1인 로컬 도구).

4. **무이슈 단축** — 공시 0건이면 LLM 호출 없이 즉시 50(호재성 중립). 대부분 종목이 특정 윈도에 주요사항보고서 0건이라 비용·시간 핵심 절감 + 결정적.

5. **실패 = fail-fast** — 타임아웃 + 제한 재시도(일시 장애·rate-limit 흡수) 후에도 실패면 예외. 캐시로 성공분이 보존돼 재실행 시 실패분만 재시도. LLM 판단은 백테스트 입력이라 실패를 중립값으로 묻으면 그 백테스트가 거짓이 된다(DemandScore fail-fast 일관).

## look-ahead 가드

접수일(`rcept_dt`) ≤ `reference_time`만 입력(노드가 `end=ref`로 호출). 6b Naver 뉴스는 시점격리 난관으로 백테스트 제외, 실테스트에서만 붙인다(설계 §3.3).

## 거부한 대안

- **`anthropic` SDK** — `temperature 0`로 호출 자체의 결정성·async 대량·토큰/비용 추적이 가능하나 신규 의존 + `ANTHROPIC_API_KEY` 필요. 캐시가 결정성을 담당하므로 temperature 0의 이점이 상쇄된다. 첫 백테스트(캐시 미스 대량)가 순차 subprocess로 막히면 어댑터 교체로 전환(판단기 추상화의 존재 이유).
- **`--bare`** — 완전 격리(hooks/CLAUDE.md/plugin skip)는 깔끔하나 OAuth를 못 써 키 의존. cwd 격리 + 도구 차단으로 동등한 격리를 키 없이 달성.
- **이슈 강도 / 악재 위험 점수** — TotalScore가 가중합·높을수록 매수라 합산에 정합하려면 **호재성**(호재↑/무이슈 중립/악재↓)이어야 한다.

## 함의

- **비결정성 격리** — 백테스트 재현성이 캐시 파일에 의존한다. 캐시 삭제 시 첫 실행이 비결정적으로 재산출(이전과 다를 수 있음). ⑥이 다른 노드와 다른 유일한 지점(ADR 0008 함의 "⑥ LLM 이슈 노드는 예외").
- **모델 = sonnet**(claude-sonnet-4-6) — 증자가 호재냐 악재냐 같은 맥락 의존 판단의 신뢰도. 캐시라 비용 1회성.
- **위치** `swing_trader/llm/judge.py` — 판단기는 데이터소스가 아닌 별 관심사(ADR 0004 "data source = KIS 시세 단독"과 비충돌).
- **출력 파싱** — 구조화 출력은 `--output-format json` 응답의 `structured_output` 키에 있다(자유 텍스트 `result`가 아님 — 실증 확인).
- **제목 기반 판단** — 6a가 DART `report_nm`(공시 제목)만 수집하므로 LLM 입력은 제목 리스트다. 시스템 프롬프트가 "본문 없이 제목으로 일반적 방향성을 판단하라"를 명시해야 한다(실증: 미명시 시 모델이 본문을 요구하며 50 보류 → ⑥ 무력화. 6b 뉴스 본문은 백테스트 제외라 더더욱).

근거 설계: 설계문서 §3.3, 이슈 [.scratch/jeonhwang-llm-issue/01](../../.scratch/jeonhwang-llm-issue/issues/01-dart-news-llm-issue-node.md).

## 추가 — 2026-08-25: 공시 *목록*도 확정 구간 디스크 캐시

판단 캐시만으로는 ⑥ 포함 백테스트가 매 실행 (corp_code, 구간)마다 opendart
list.json을 live 호출한다 — 실제로 S3a 골든 픽스처 캡처가 opendart 커넥션
타임아웃으로 깨지며 드러났다(백테스트 결정성·가용성이 외부 API에 묶임).
`DartDisclosureSource`에 목록 캐시를 넣는다(`dart/_list_cache.py`,
`cache_dir/dart_list_v1/<corp_code>.json`):

- **확정 경계 = 접수일 기준 어제** — 접수일이 지난 공시 목록은 불변이라 영구
  캐시. 오늘 접수분은 아직 늘어날 수 있어 디스크에 쓰지 않고 매번 live(미확정
  꼬리만 재조회 — KIS `cached.py`의 확정 경계·`fetched_intervals` 패턴 재사용).
- 공시 0건 구간도 캐시(interval 메타) — 무이슈 단축(결정 4)과 결합해 재실행의
  live 호출이 0으로 수렴한다.
