# 핸드오프 — 실테스트(모의투자) 4역할화 설계 (2026-06-09)

> 선행: [진입품질 2차](2026-06-09-entry-quality-patch.md) **완료·확정**. ADR 0008 슬7·슬8.

## 현재 상태 (한 줄)

진입품질 2차 종료(A35 단독·Adaptive 전황식). backend **730 passed·ruff clean**. 브랜치
`feat/entry-quality-patch`, 커밋 `a0e516f`→`bce2f43`→`ea3bb0d`→`eef1917` (**미머지**, 미커밋
변경: `.scratch/result-download/analysis/analyze_h3.py`·`_probe_cache/`는 이번 작업 무관).
**다음 = 실테스트 4역할화 설계** — 단 **사용자가 ChatGPT에 방향 재검토를 의뢰 중**(아래 ⚠️).

## 확정된 것 (절대 흔들지 말 것 — 사용자 명시 제약)

- 진입품질 = **A35 단독**(최근 20거래일 상승률 ≥35%면 신규 매수 제외). A30(≥30%)=보수 옵션. 근거·수치=ADR 0008 슬7·슬8.
- **20선 막기 폐기**(20-B/C/D/E)·**섹터 cap 폐기**(cap1/2/3) — 되살리지 말 것.
- 전략 정체성 = **Adaptive 전황식**(A35=책 "끝물 경계" 정합 / 20선 아래 매수 허용=책 "20선 이탈 보류"와 충돌하나 성과상 유지하는 변형). "책 그대로"라 표현 금지.
- 35%·손절 5% = **백테스트 검증값**(책 직접 수치 아님).
- 발굴 `sector_trend`/`sector_momentum`(⑤④)=책 정합·유지. `sector_cap`과 별개.
- `overheat_filter`=A 전용(`enabled`/`lookback_days`/`max_return_pct`). 시드 `sizing-v1`·`6layer-v1` 타점 `trend_t→overheat→pullback`, `sizing-a30-v1`=보수.
- ⑥ON(LLM 이슈)은 **4역할화 이후** 재평가(지금 측정 금지).

## 다음 작업: 실테스트 4역할화 (이번 세션 사용자 지시 — 설계만, 구현 금지)

정식 구현 전 **설계·문서·로그 스키마·검증지표까지만**. 발굴/타점/퇴출/청산을 모의투자 기준 분리.
핵심 구분: **발굴≠매수 / watchlist 탈락(퇴출)≠보유 청산 / 후보 강등≠매도**.

| 역할 | 책임 | 비고 |
|---|---|---|
| 발굴 | watchlist 구성(매수신호 아님) | 20선 아래라고 즉시 삭제 X — 관찰/강등 분리. sector_trend/momentum 유지 |
| 타점 | 신규 진입 판단 | 시황 게이트→trend_t→**overheat(A35)**→pullback→변동성수축→pending |
| 퇴출 | watchlist 강등/제외(청산 아님) | 정배열 붕괴·120선 우상향 훼손·상대강도/섹터/거래대금 약화·이슈 소멸 |
| 청산 | 보유 종목 매도 | 손절−5%·계좌−10% 방어·변동성 이탈·섹터 악재·피날레. 발굴/퇴출 조건 섞지 말 것 |

사용자가 이번 세션에 **역할별 입력/출력/로그 필드/검증 지표 + 6단계 작업순서(코드확인→MEMORY갱신→설계문서→로그스키마→검증지표→구현전 보고) + 12항목 보고형식**을 매우 상세히 지시함. 그 요건 전문은 이 핸드오프를 만든 대화의 마지막 직전 사용자 메시지에 있음 — **다음 세션은 ChatGPT 검토 반영 후 그 요건을 따를 것**. (요건이 길어 여기 복제하지 않음 — 핵심만 위 표.)

## ⚠️ ChatGPT 방향 검토 대기 중 (먼저 처리)

사용자가 4역할 설계 착수 직전 멈추고 ChatGPT에 방향 재검토를 의뢰함. 검토 프롬프트:
**`.scratch/chatgpt-review-2026-06-09.md`** (진입품질 2차 결론 + Adaptive 절충 긴장점 + 4역할 계획 + 7개 검토질문).

**다음 세션 시작 시: 사용자에게 ChatGPT 검토 결과를 먼저 물어보고**, 그 피드백(특히 "20선 아래 매수=Adaptive 변형 절충 위험도", "4역할 경계", "⑥ 순서", "모의→실거래 함정")을 4역할 설계에 반영할지 확인한 뒤 진행.

## 미처리 (다음 세션 TODO)

- **MEMORY.md 갱신** — 사용자 요청했으나 세션 축소로 보류. `project_swing_trader_autotrade_pivot.md`의 "🎯다음 목표"가 stale(진입품질 2차 완료·A35 단독·20선/섹터 폐기·Adaptive 명명·다음=실테스트 4역할화 미반영). 기존 스타일 최소 변경으로 갱신 필요.

## 참조 (중복 금지 — 경로만)

- ADR: `docs/adr/0008-rule-pipelines-and-watchlist-state.md` 슬7(Adaptive 명명·4분류)·슬8(A35 배선·섹터 cap 폐기)
- 진입품질 2차 핸드오프: `docs/handoffs/2026-06-09-entry-quality-patch.md`
- 설계 §3.3(4역할/실테스트): `docs/superpowers/specs/2026-05-31-jeonhwang-autotrade-design.md`
- 시드: `backend/scripts/seed_claude_hypotheses.py` · 노드: `backend/src/swing_trader/nodes/` · 백테스트 엔진: `backend/src/swing_trader/nodes/sim_adapter.py`
- 측정 산출물: `.scratch/regime-diagnosis/{run_20de,run_avc,run_verify_seed,run_sector_cap}.py` + `*_out.txt`

## 다음 세션 추천 스킬

- (ChatGPT 검토 결과 확인 후) **superpowers:brainstorming** — 4역할 설계 방향 합의
- **superpowers:writing-plans** 또는 **to-prd** — 설계/PRD 문서화 (관측 가능 로그 중심)
- 실제 구현 진입 시에만 **superpowers:test-driven-development** (이번 세션은 구현 금지)
