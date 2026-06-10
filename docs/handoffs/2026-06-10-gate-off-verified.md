# 핸드오프 — 시황 게이트 OFF 검증 완료: 게이트 = 강력 입증된 안전장치 (2026-06-10)

> 선행: [2022 OOS 발견·검증 초점 이동](2026-06-10-oos-findings-market-gate.md)(배경·확정 전부 여기) ·
> [진입품질 2차](2026-06-09-entry-quality-patch.md) · [4역할화 설계 대기](2026-06-09-paper-trading-4roles.md).
> ADR 0008 슬7·슬8.

## 현재 상태 (한 줄)

선행 핸드오프의 **1순위(시황 게이트 OFF 2022 검증) 완료**. 게이트(`trend_t`=코스피 20선)를
끄니 A35가 +11.88% → **−12.14%**로 무너짐 → **게이트가 진짜 안전장치임을 반증 시도로 입증**.
브랜치 `feat/entry-quality-patch`(미머지). 미커밋: `run_gate_off_2022.py`+`gate_off_2022_out.txt`.

## 이번 세션 한 일 — 게이트 OFF 검증 (선행 1순위)

`run_gate_off_2022.py` 작성·실행. **4-cell**: {baseline(overheat off), A35(overheat on)} ×
{게이트 ON, OFF}, 2022-01-01~2024-12-31. 전체 표·연도별·장세별 = `gate_off_2022_out.txt` 참조.

**게이트 OFF 구현 메모**(다음 세션이 재현/변형 시 필수): `market_trend_filter`엔 `overheat`와
달리 `enabled` 파라미터가 **없음** → spec에서 `trend_t` 노드를 **제거**하고 `wl_t→overheat`로
**배선 우회**(`load()`의 `gate_enabled=False` 분기, `EdgeSpec.model_copy(update=...)`).

### 핵심 발견

1. **게이트 방어 기여도(★)** — A35(채택 설정) 기준:
   - 게이트 ON: capital **+11.88%** / MDD **−9.48%** / 2022 진입 **3건**
   - 게이트 OFF: capital **−12.14%** / MDD **−22.55%** / 2022 진입 **13건**(승률 15%·평균 −3.83%)
   - → 수익 24%p 증발(흑자→적자), MDD 2.4배 악화. 2022 진입 폭증(3→13)이 자본을 깎음.
   - baseline도 동형: ON +4.18%/−15% → OFF −2.16%/−25.6%.
2. **"20선 아래만 위험" 가설 정정** — 게이트 OFF로 2022 표본 확보:
   - 2022 종목20선**위** 10건 −3.33%(승률20%) / 종목20선**아래** 3건 −5.52%(승률0%) → **둘 다 손실**.
   - 코스피 약세장(3_20선아래)도 종목 위/아래 둘 다 손실(65건 −0.74% / 30건 −1.30%).
   - → **"20선 아래만 위험"이 아니라 "약세장 진입 자체가 위험"**. 위치 무관하게 깨짐.
   - 반대로 코스피 강세(2_20선위)에선 종목20선아래 +2.26% → **눌림 알파는 시장 좋을 때만 발현**.
     게이트가 정확히 그 조건만 통과시킴(=게이트의 역할 규명).
3. **재현성 확인** — 게이트 ON 2개가 선행 `oos_2022_out.txt`와 **정확히 일치**
   (+0.1188/−0.0948/127, +0.0418/−0.1500/138). 배선 우회가 ON 경로를 안 깸 + 결정론 재현.

## 다음 작업 (우선순위 — 사용자 미확정, 이번 세션 끝에 dismiss)

1순위 완료 후 다음 선택을 사용자가 보류(핸드오프 요청). 선행 핸드오프 2·3·4순위가 유효:

1. **발견 기록 + A35 근거 정정**(선행 3순위, 가벼움): 이번 OOS 결과를 메모리/문서에 반영 +
   ADR 0008 슬7·슬8과 시드 주석의 "A35 근거 = 수익 +11.28%(3배)"를 **"계좌 보존(MDD −15%→−9.5%)
   + 책 끝물 경계 정합"**으로. **이번 검증으로 근거가 더 강해짐**(게이트 OFF MDD −22.55% 대비).
2. **4역할 모의투자 설계**(선행 2순위): superpowers:brainstorming → writing-plans/to-prd.
   요건 = [2026-06-09-paper-trading-4roles.md](2026-06-09-paper-trading-4roles.md). 타점 진입(20선
   아래 허용)은 **"검증 대기 가설"로 표시**. 검증 끝났으니 '도피처' 우려 해소.
3. **게이트 한계 추가 검증**(옵션, 무거움): 급락 초입(2020.3) 대응력. 캐시에 2020 없어 **KIS fetch
   선행 필요**. 게이트의 미해결 한계를 직접 침.
4. **⑥ON(LLM 이슈) 재평가는 4역할화 이후**(선행 4순위).

## 확정 (절대 흔들지 말 것) — 선행 핸드오프와 동일, 재게시 안 함

[선행 핸드오프 §확정](2026-06-10-oos-findings-market-gate.md) 참조: A35 단독 · 20선 막기/섹터 cap
폐기 · Adaptive 전황식 · (A)책/(B)백테스트가설/(C)성과변형 3구분 · 35%·손절5%=검증값.
**이번 검증이 추가 확정**: 시황 게이트(`trend_t`)는 약세장 진입을 막는 핵심 안전장치 — 끄지 말 것.

## 미해결 / 열린 질문

- **게이트 한계(미검증)**: 코스피 20선은 2022 점진 하락은 막았으나 **2020.3 급락 초입은 못 막을
  수 있음**(캐시 2021-05~, 2020 없음). 위 다음작업 3.
- **2022 표본 13건은 작음**(20선아래 3건뿐) — 통계적 신뢰 제한. 정정 결론(약세장 진입=위험)의
  방향은 명확하나 크기는 약함.
- **의외 관찰(미확정)**: 게이트 OFF에서 A35(−12.14%)가 base(−2.16%)보다 capital **나쁨**(거래단위
  평균은 비슷). sizing·순서·계좌차단기의 경로 의존 추정. "A35 끝물 경계가 약세장에선 보장 없다"는
  단서 — 채택 영역(게이트 ON) 아니므로 부차적이나 기록.
- (선행 유지) 생존편향·시총 look-ahead(ADR 0004) · 종가신호 vs 체결 괴리 — 모의투자에서 드러남.

## 미커밋 파일

- `.scratch/regime-diagnosis/run_gate_off_2022.py` (신규, 이번 세션)
- `.scratch/regime-diagnosis/gate_off_2022_out.txt` (신규, 결과 산출물)
- (무관·세션 전부터) `.scratch/result-download/analysis/analyze_h3.py`(M) · `_probe_cache/`(??)

## 참조

- 이번 산출물: `.scratch/regime-diagnosis/{run_gate_off_2022.py, gate_off_2022_out.txt}`
- 선행 OOS(게이트 ON): `.scratch/regime-diagnosis/{run_oos_2022.py, oos_2022_out.txt}`(커밋 4d08e0e)
- 게이트 노드: `market_trend_filter`(`backend/src/swing_trader/nodes/library/filters.py:123`), 시드 노드 id `trend_t`
- 시드 spec: `backend/.cache/workspaces/claude/jeonhwang-watchlist-sizing-v1.json`
- ADR 0008 슬7·슬8: `docs/adr/0008-rule-pipelines-and-watchlist-state.md`
- 4역할 설계: `docs/superpowers/specs/2026-05-31-jeonhwang-autotrade-design.md` §3.1·§3.3

## 다음 세션 추천 스킬

- **발견 기록 + A35 근거 정정** = 문서 Edit(스킬 불필요). 메모리 `project_swing_trader_autotrade_pivot` 갱신.
- **4역할 설계 진입 시** → **superpowers:brainstorming** → **superpowers:writing-plans** 또는 **to-prd**.
- **게이트 한계(2020) 검증** = KIS fetch 선행 후 측정 스크립트(`run_gate_off_2022.py` 기간 변형).
