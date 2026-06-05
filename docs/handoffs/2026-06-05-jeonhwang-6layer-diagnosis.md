# 핸드오프 — 전황 ⑥ LLM 이슈 완료 + 6층 백테스트 진단 (2026-06-05)

## 현재 상태

전황 6층 **완전체 완성**(시황·섹터④⑤·종목①②③·진입·비중·청산·**⑥ LLM 이슈**) + 2024 Q1 백테스트 진단 완료. 백엔드 **693 통과·ruff clean**. 이번 세션 커밋 4개(`ee8ca64` 어댑터·배선 / `d3ccb65` ctx 버그fix / `2362d63` 시드 / + 본 핸드오프).

## ⑥ LLM 이슈 노드 — 완료

- **6c 어댑터** `ClaudeIssueJudge` (`backend/src/swing_trader/llm/judge.py`): `score(ticker, ref, disclosures) → 0~100` 호재성. claude -p subprocess(**OAuth 재사용·키0**, cwd + `--system-prompt` 대체로 글로벌 `~/.claude/CLAUDE.md` 차단, `--tools ""`/`--json-schema`/`structured_output` 키 파싱) + 판단캐시(prompt+schema+model 해시 → seam 자동무효화·= 백테스트 진실원본, `--temperature` 부재) + 무이슈 단축 50 + 재시도 후 fail-fast. sonnet. 7 단위 테스트.
- **[ADR 0009](../adr/0009-llm-issue-node-cached-nondeterminism.md)** 신설 + CONTEXT 용어(이슈 점수·이슈 판단기) + 이슈 `.scratch/jeonhwang-llm-issue/01` 결정 기록.
- **배선 4곳**: `dependencies` / `main` lifespan / `api·pipeline`(POST+WS) / `run_hypothesis_backtest` + ExecutionContext.
- **라이브 검증**: 삼성 자기주식취득 공시 → `score_issue=68` + 캐시 ✓ (실증 2회: `--bare`는 OAuth 미독해라 안 씀, `structured_output` 키, 제목 기반 판단).
- **⚠️ ctx 버그 fix (`d3ccb65`)**: `SubPipelineRunner.run_role_at`이 ExecutionContext를 **화이트리스트식 재생성** → `disclosure_source`/`issue_judge`(+잠복 `trade_client`/`ledger`) 누락 → **4역할 메타 경로에서만** 터짐(api 통합테스트는 top-level이라 통과 = verify_exact_path 교훈). `dataclasses.replace`로 전 주입채널 자동보존.
- **시드** `jeonhwang-6layer-v1`(⑥ ON), `jeonhwang-watchlist-sizing-v1` = ⑥ OFF 비교군.

## 🎯 핵심 진단 (사용자 목표 '코드 아닌 실작동 검증' 달성)

2024 Q1 ON/OFF 비교 (**capital 기준**):

| 지표 | ⑥ ON (6layer) | ⑥ OFF (sizing) |
|---|---|---|
| capital_return | **−0.06%** (본전) | **+1.86%** |
| capital_max_drawdown | −8.03% | −7.89% |
| avg_hold_days | **1.59** | **1.73** |
| trade_count | 44 | 45 |

**근본 문제 = 청산이 추세추종을 무력화**. 고정 손절 −3%/익절 +5%가 보유 10일보다 먼저 터져 `avg_hold 1.6일`. 발굴 6층(시황·섹터·이평·상대강도·이슈)이 잡은 **중기 추세·호재가 초단기 청산에 사장**. ⑥ ON < OFF인 것도 이슈(중기 호재)와 청산(1.6일)의 **시간축 불일치** + 44거래(통계적으로 무의미한 샘플). **⑥의 효용은 청산이 추세를 보유할 때만 발현**된다.

## 다음 작업

**청산 규칙 재설계** = 6층 전체 효용의 전제. 변동성 기반 손절(평소 변동폭 N배 이탈)·추세 이탈 익절(20일선 등)로 전황 "추세 끝까지 보유"를 실현. 이미 만든 `volatility_ratio_score`(변동성 이탈)·`price_vs_ma_filter`(20일선)를 청산 노드에 활용. 그 후 ⑥ 재평가 + 더 긴 기간/다분기 백테스트(샘플 확대).

## 참조 (중복 금지)

- **상태/방향**: 메모리 `project_swing_trader_autotrade_pivot`(SessionStart 자동 로드).
- **권위**: [ADR 0009](../adr/0009-llm-issue-node-cached-nondeterminism.md)(⑥ 결정성·캐시)·[ADR 0008](../adr/0008-rule-pipelines-and-watchlist-state.md)(4역할).
- **백테스트 재실행**: `cd backend && .venv/Scripts/python.exe scripts/run_hypothesis_backtest.py --name claude/jeonhwang-6layer-v1 --start 2024-01-01 --end 2024-03-31` (OHLCV 캐시 웜·판단캐시라 재실행 빠름).
