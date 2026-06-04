# 핸드오프 — 전황 6층 자동매매: 비중·섹터·⑥ (2026-06-04)

## 현재 상태

책 6층 중 **시황 / 섹터④⑤ / 종목선정①②③ / 진입 / 비중 / 청산 완성**, **⑥ LLM 이슈만 부분 완료**(6a DART 어댑터 + 6c 판단 노드). 백엔드 **684 통과·ruff clean**. 이번 세션 커밋 7개(`005b2f5`→`a851d27`).

## 참조 (중복 금지 — 여기 보면 됨)

- **상태/방향**: 메모리 `project_swing_trader_autotrade_pivot` (SessionStart 자동 로드) — 슬라이스별 상세·다음 작업·미검증을 다 기록.
- **설계**: `docs/superpowers/specs/2026-05-31-jeonhwang-autotrade-design.md` (6층 §3.1~3.7), [ADR 0004](../adr/0004-kis-sole-data-source.md)(데이터·업종 절)·[0008](../adr/0008-rule-pipelines-and-watchlist-state.md)(4역할).
- **이슈**: `.scratch/jeonhwang-llm-issue/01`(⑥ — 6c 어댑터 남은 것 상세)·`.scratch/jeonhwang-sector/01`(섹터④⑤)·`.scratch/watchlist-state-engine/01~04`.
- **이번 세션 커밋**: 비중 `005b2f5` / 섹터⑤ `03f293e` / 섹터④ `c5f5901` / ⑥설계 `f18ed9f` / .env `31f0ccc` / 6a DART `43dcfe9` / 6c 노드 `a851d27`.

## 다음 작업 — ⑥ 마무리 (그러면 6층 전체 백테스트)

1. **6c `claude -p` issue_judge 어댑터** — `ClaudeIssueJudge.score(ticker, ref, disclosures) → int(0~100)`. subprocess `claude -p --json-schema {score,reasoning} --system-prompt` + **판단 캐시**(`(ticker, ref, 입력해시) → 점수`, 디스크). 테스트는 subprocess fake. ⚠️ `--temperature` 플래그 없음 → **캐시가 결정성 담당**, `ANTHROPIC_API_KEY` 불필요(CLI 로그인 재사용). (근거: 이번 세션 claude-code-guide 답변.)
2. **주입 배선** — `ExecutionContext.disclosure_source`(=`DartDisclosureSource`, 6a)·`issue_judge`(=`ClaudeIssueJudge`)를 앱 시동/시드에서 주입. `dependencies.py`·`main.py` 참조(KIS `data_source` 주입 패턴 동형).
3. **워크플로우 배선** — 전황 시드(`jeonhwang-watchlist-sizing-v1`) 발굴에 `issue_score` + `score_threshold` → **6층 전체 워크플로우로 백테스트 → 문제 진단**(사용자 핵심 목표).

## 미검증 (사용자 KIS/키 환경 필요)

- ⑤ 업종지수 OHLCV·④ 전체 업종 순위 **KIS 라이브 응답** (fake만 통과 — DART 6a는 라이브 검증 ✅).
- 비중·계좌차단기 **실테스트**.
- **전황 6층 백테스트** (전체 워크플로우 — ⑥ 배선 후, 04 −15% 재현/개선 확인).
- **6b Naver 뉴스 = 백테스트 제외, 실테스트에서** 붙임 (사용자 결정 2026-06-04 — 뉴스 시점격리 난관 회피).

## 다음 세션 스킬

- **grill-with-docs**(6c 어댑터 설계: claude -p 호출·캐시 키·json-schema 스키마, ADR) → **tdd**(red-green, subprocess fake) → 정직검증. (정착 루프 — 메모리 `feedback_workflow_loop`)

## 키 (`.env` 설정 완료)

`DART_API_KEY`·`NAVER_CLIENT_ID`/`NAVER_CLIENT_SECRET` 설정됨. `ANTHROPIC_API_KEY`는 `claude -p`(CLI 로그인 재사용)라 불필요 — `.env.example`에 주석으로 안내.
