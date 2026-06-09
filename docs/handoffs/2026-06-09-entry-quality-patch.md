# 핸드오프 — 손절 6건 진단 + 1차 진입품질 패치 (2026-06-09)

> [2026-06-06 타점/손절 진단](2026-06-06-timing-stoploss-diagnosis.md) 후속.
> 흐름: 시황 3구간(폐기) → 6건 진단 → **A(과열/끝물) 채택 후보** → 20선 계열(20-A/B/C 역효과, 20-D/E 미완) 검증 중.

## 현재 상태 (한 줄)

> ✅ **2026-06-09 진입품질 2차 전체 완료** — ADR 0008 슬7·슬8 · 커밋 a0e516f·bce2f43·ea3bb0d(+섹터 커밋). **① 20선 막기 폐기**(20-D/E 측정, 차단평균손익 양수=수익원 차단) · **② A35 1차채택·A30 보수**(다축 확정검증, MDD −15%→−9%) · **③ A35 정식 배선**(overheat A전용 노드 TDD 730 passed + 시드 타점 `trend_t→overheat→pullback`·손절 0.03→0.05 + A30 워크스페이스, 재현 완벽 일치) · **④ 섹터 cap 폐기**(타점 후보 분산은 HHI 못 줄이고 집중수익만 잃음 — cap1 +0.60% 폭락, 책 '좋은 섹터 집중' 재확인). 전략 = **Adaptive 전황식**, 진입품질 = **A35 단독 확정**. 산출물 `.scratch/regime-diagnosis/{run_20de,run_avc,run_verify_seed,run_sector_cap}.py`. **다음 = 실테스트 4역할화 등(설계 §3.3) 또는 사용자 지정.** 아래는 1차(20-D/E 미구현 시점) 히스토리.

backend **731 passed · ruff clean**. **모든 변경 미커밋**. 다음 작업인 **20-D/E 노드(`RelaxedMa20SurviveFilterNode`)는 미구현**(도구 호출 형식 오류로 중단됨 — 재구현 필요).

## 진행 경과 (확정)

### 0. 시황 3구간 비중차등 — 폐기
`RegimeWeightScoreNode`(scores.py) + 시드 `jeonhwang-watchlist-sizing-regime-v1` 구현했으나 백테스트 **-2%p 역효과**(2번=수익 구간을 0.8로 축소 = 손해). → 폐기. 노드·시드는 코드에 잔존(전황 기본엔 미배선).

### 1. 6건 진단
- 6건 모두 정배열·120우상향·변동성수축을 **통과** → 기존 필터로 정상 눌림과 구분 불가.
- 공통 = 고점 직후 첫 눌림(끝물/하락 전환). 녹십자·삼바 거래량 동반 급등 후, 고려아연 고점 대비 -32%.
- **5건(한전·SKT·녹십자·대웅·삼바)은 종목 신호로 정상 눌림과 구분 불가 = 시장(2024Q4 하락장)이 원인.** 차트: `.scratch/regime-diagnosis/charts/`, `charts_vol/`.

### 2. A (과열/끝물 제외) — 유력 후보 ⭐
- `OverheatFilterNode`(filters.py): 가설 A(20일 상승률)/B(60선 이격)/C(120선 이격)/E(고점 대비 급락), 각 `None`=off. **7 테스트·등록 완료**.
- 백테스트(2023-24, capital, 손절5, **타점**에 삽입):
  - A `≥30%`: **+8.62%**, MDD **-9.13%**, 승률 53.2%
  - **A `≥35%`: +11.85%, MDD -9.59%, 승률 55.2% ← 최적.** 25~40% 모두 양수+MDD개선(완만 = 과적합 아님)
  - B(60선): +2.42%(약함) / C(120선): +4.89%(거래 -45 과함) / E(고점급락): **-8.52% 역효과**
- **연도 분리(과적합 점검)**: A30 → 2023 -5.82%→**+0.97%**(방어), 2024 +10.74%→+7.61%(유지). **양쪽 + = 과적합 아님.**
- A30 차단 27~34건, 평균 **-0.72%**(나쁜 거래 위주), missed 13~21건(평균 +6.96%), **고려아연(-9.4%) 차단**.
- **A는 6건을 직접 거의 못 막음**(고려아연만). 대신 "더 나쁜 끝물"을 막아 전체 개선 = 과적합 아님.
- 정합성 = 책 "끝물 경계"와 정합 (**Strict 전황식**).

### 3. 20-A (당일 재등록 cooldown) — 미채택, 실험 옵션
- `block_readd_same_day`(trade.py/sim_adapter.py, **기본 False**). 8곳 수정 + 테스트 + 등록. `evicted_today = 퇴출∩watchlist_before`, `_discover`/`_apply_timing`에 exclude.
- 백테스트: **-15.69%**(역효과), MDD -22.26%. **SK텔레콤 못 막음(재등록 아님)**. 차단 27건이 오히려 수익(+2.79%, 깊은 눌림).
- 분류 = strict/cooldown, 기본 off, **실험 옵션(성과 변형). 미채택.**

### 4. SK텔레콤 규명 (산출물)
- signal 12/16 / entry 12/17. 종가 계속 <20선, 정배열 O.
- **재등록 아님**(20-A 차단 0; 잔류였다면 종가<20선이라 매일 퇴출됐을 것) → **12/16 신규 발굴**.
- 원인 = **발굴이 20선 아래 정배열을 등록 + 타점에 종목 20선 조건 없음 = 20-B 영역**. 스크립트 `run_sk_trace.py`.

### 5. 20-B / 20-C
- **20-B**(close≥ma20): **-10.08%** control, 미채택. 책 strict 최근접이나 성과 최악.
- **20-C**(ma20 slope≥0): slope5 +4.34%(무영향) / slope20 +0.35%(악화). **TDD 보류**. 책 코드화 가설.

## 다음 단계 (사용자 지시 순서)

1. **20-D/E 임시 실험 노드 측정** — `RelaxedMa20SurviveFilterNode` **재구현 필요**(미적용 상태):
   - 20-D: `close>=ma20 OR (close>=ma20*0.98 AND ma20_slope5>=0 AND rebound)` — rebound ∈ {prev_close, open, prev_low} **개별 측정**
   - 20-E: `close>=ma20*0.99 / 0.98 / 0.97` 각각
   - 비교군: baseline / 20-B / A30 / A35. 컬럼: 거래·승률·capital·MDD·손익비·평균수익·평균손실·6건차단·차단평균손익·missed·**책 정합성 분류**
   - **baseline보다 명확히 좋지 않으면 20선 제약 계열 종료**
2. **A30/A35 확정 검증**: 반기별 / 상승·횡보·하락장별 / 코스피 1·2·3구간별 / 차단거래 목록 / missed 분석 / **A35 + 섹터 제한(S-1~7) 조합**
3. 최종 보고: **Strict 전황식 vs Adaptive(성과 변형) 분리** 명시

## 핵심 교훈·제약 (반드시 지킬 것)

- **20선 아래 깊은 눌림 = 수익원.** 차단 계열(20-A/B/C)은 전부 역효과. **A(과열 제외)만 효과.**
- **책 정합성 표기**: Strict(20선 이탈 보류) / Adaptive(20선 아래 허용=성과 변형) 분리. 성과 좋아도 "책 그대로"라 하지 말 것.
- 목표 = **계좌 생존(MDD)**, 6건 박멸 아님. **A30·A35 둘 다 후보** 유지. 모든 수치 = 백테스트 가설.
- **필터 효과 vs 엔진 버그 수정 분리.** 6건만 막는 과적합 금지.

## 주의

- ⚠️ **20-C 백테스트 비정상 느림**(slope filter run당 ~40분 — `CachedDataSource`의 range별 캐시 miss → KIS 조회 의심). 20-D도 slope 포함이라 동일 위험. **측정 전 캐시 동작 점검 권장**(짧은 기간 or 캐시 워밍업).
- 미커밋 변경 다수 — `git status` 참조. **커밋 여부는 사용자 결정.**
- 백테스트 background는 클로드 재시작 시 죽음 → `-u ... > out.txt`로 실시간 저장(스크립트들 이 패턴).

## 참조

- [ADR 0008](../adr/0008-rule-pipelines-and-watchlist-state.md) 슬1~6 · 설계 [§3.1·§5](../superpowers/specs/2026-05-31-jeonhwang-autotrade-design.md) · 책 `docs/memo/{시황,추세,트레이딩}.txt`
- 백테스트 스크립트: `.scratch/regime-diagnosis/` (run_validation·run_20a·run_20bc·run_sk_trace·plot_trades·plot_volume·check_ma·check_filters)
- 실행: `cd backend && .venv/Scripts/python.exe -u ../.scratch/regime-diagnosis/<script>.py > ../.scratch/regime-diagnosis/<out>.txt 2>&1`
- 전황 기본 시드: `scripts/seed_claude_hypotheses.py` → `claude/jeonhwang-watchlist-sizing-v1`

## 다음 세션 추천 스킬

- **superpowers:tdd** — 20-D/E 노드 정식 구현(유의미 시) 및 회귀 유지
- **superpowers:systematic-debugging** — 20-C/20-D 백테스트 느림(캐시 miss) 진단
