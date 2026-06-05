# 매매 규칙을 4역할 노드 파이프라인으로, 상태 이월은 메타노드로

전황 watchlist 매매를 담기 위해, 한 매매법의 규칙을 **4역할(발굴/퇴출/타점/청산) 노드 파이프라인**으로 표현하고, watchlist·positions의 **시점 간 상태 이월은 Trade 메타노드(엔진)**가 담당한다. 메타노드는 기존 sub-pipeline 1개(발굴)에서 **4역할 sub-pipeline을 받도록 확장**하고, "현재 watchlist/positions"를 각 역할 파이프라인에 **Source로 주입**한다.

이것은 ADR 0003이 예고한 재검토의 실현이다 (아래).

## 이렇게 결정한 이유

1. **복잡한 매매법은 파라미터로 표현 불가.** 전황은 watchlist(갈래B: 입장조건 ≠ 퇴출조건, 며칠~몇 주 이월), 눌림 타점, 손절 3겹(변동성 이탈·고정%·계좌10%)을 쓴다. 기존 Trade 노드의 스칼라 파라미터(`stop_loss_pct` 등)로는 담을 수 없다.

2. **규칙을 노드로 빼면 매매법이 교체 가능.** 규칙이 노드 조합(데이터)이면, 전황이 안 맞을 때 노드 조합만 갈아끼우면 되고 엔진은 한 줄도 안 바뀐다. "모든 것을 노드로"(CONTEXT.md 핵심 원칙)의 실현.

3. **비대칭 해소.** 발굴(입장) 규칙은 이미 노드(sub-pipeline)였고 엔진은 그것을 `run_at`으로 실행만 했다(`sim_adapter.py`). 퇴출·타점·청산만 엔진 파라미터로 박혀 있던 비대칭을, 넷 다 노드로 통일.

4. **후방호환 — 일반화가 기존을 특수 케이스로 포함.** 퇴출·타점 파이프라인을 안 꽂으면 watchlist가 빈 통과 단계가 되어 발굴→즉시진입(기존 단일 파이프라인)으로 환원된다. 기존 동작 = 4역할 중 발굴만 갖춘 특수 케이스.

## ADR 0003과의 관계 (부분 개정)

ADR 0003은 "진입/청산 규칙을 실행 노드 파라미터로 통합"하고 끝에 *"더 복잡한 매매 전략(조건부 분할 매수, 다단계 청산)이 필요해지면 재검토"*라 명시했다. 전황의 watchlist + 다단계 청산이 정확히 그 조건이다.

- 0003의 핵심 우려 — *"매수/매도 규칙 노드는 단독 의미가 없다"*(`[Source]→[Filter]→[매수규칙]`이 불명확) — 는 **4역할 sub-pipeline**으로 해소된다. 퇴출/타점/청산은 "watchlist·positions를 입력받아 대상을 거르는" 명확한 Filter류 파이프라인이라 단독 의미가 있다("이 종목들 중 퇴출 대상은?").
- 0003의 옳았던 통찰 — *"규칙은 실행 컨텍스트에 종속"* — 은 **상태 이월·체결을 엔진이 맡는다**로 유지된다. 노드는 "무엇이 대상인가"만 결정하고, "그 상태를 이월하고 체결한다"는 엔진.
- **stop/take 파라미터 이전**: 기존 `stop_loss_pct`/`take_profit_pct`도 청산 파이프라인 노드로 옮긴다(일부만 파라미터로 남기면 "일부는 노드, 일부는 엔진 파라미터"로 어정쩡).

## 거부한 대안

- **(가) 엔진에 규칙 박기** — watchlist 상태층을 엔진에 두고 퇴출/타점/청산을 엔진 파라미터로. 구현은 가깝지만 전황 전용이 되어 매매법 교체 불가. 사용자가 명시적으로 거부("다른 매매법으로 못 바꾼다").
- **(다) 완전 노드화** — watchlist 상태까지 stateless 노드가 자체 보관. 기존 노드 모델(stateless = look-ahead 방지의 토대)을 깨고 시점 간 상태를 노드가 들면 미래참조 위험. **상태는 엔진, 규칙은 노드**가 안전한 경계.

## 함의

- **메타노드 확장**: `_extract_sub_spec`(현재 상류 전체를 sub-pipeline 1개로 묶음)를 **역할별 4 sub-pipeline 구분**으로 확장. ADR 0001의 메타노드 모델 위에 쌓는다.
- **상태 주입**: "현재 watchlist/positions"를 각 역할 파이프라인의 Source로 주입하는 신규 메커니즘. 노드는 stateless를 유지(상태는 엔진이 주입).
- **watchlist 진실원본 비대칭**(미해결): 백테스트 = 엔진 내 시뮬 상태 / 실거래 = 로컬 영속 스토어(KIS가 watchlist를 안 줌). positions는 KIS 잔고 진실원본인데 watchlist만 로컬 진실 → 크래시 자가치유 설계가 별도 필요(ADR 0005 자가치유는 positions만 커버).
- **백테스트 결정성 유지**: 노드는 결정적이라 백테스트 재현성 불변(단 ⑥ LLM 이슈 노드는 예외 — 별도 가드, 설계문서 §3.3).
- **하위호환**: 4역할 중 발굴만 가진 워크스페이스는 기존과 동일 동작.

근거 설계: [전황 자동매매 마스터 설계문서](../superpowers/specs/2026-05-31-jeonhwang-autotrade-design.md) §2.3.

---

## 구현 결정 — 슬라이스 1: 인프라 전용 (2026-06-02, grill-with-docs)

4역할 중 **인프라(메타노드 4역할 포트 + watchlist 상태 이월 + 주입)**만 구현하고, 역할 파이프라인은 빈 통과로 둔다(퇴출 없음 · 타점 즉시통과 · 청산 기존 스칼라). 설계문서 §5 로드맵 1번의 첫 tracer-bullet 수직 슬라이스.

1. **4역할 구분 = `EdgeSpec.target_port`** (optional, `발굴`/`퇴출`/`타점`/`청산`). `None`이면 발굴. `Pipeline._extract_sub_spec`을 메타노드 진입 엣지의 포트별로 4개 sub_spec으로 분리한다.
   - **후방호환**: 기존 워크스페이스·프론트 `buildPipelineSpec`은 `target_port`를 안 보내 전부 발굴 포트로 해석 → 기존 단일-발굴 동작 보존. 한 노드가 여러 포트의 상류로 공유되면 각 sub_spec에 복제(시점 캐시로 비용 흡수).
   - **기각한 대안**: ① 역할별 종착 노드 id를 메타 파라미터로 지정(연결과 파라미터 이중화 → 동기화 위험), ② 역할 마커 노드(ADR 0003이 거부한 "단독 의미 없는 노드" 재도입).

2. **상태 주입 = `ExecutionContext` 경유** (노드 stateless 유지 — 본문 (다) 완전 노드화 거부의 일관). `ExecutionContext`에 `watchlist`·`positions`(immutable) 추가. 신규 `WatchlistSourceNode`·`PositionsSourceNode`(Source 카테고리)가 `_produce(context)`에서 그 상태를 DataFrame으로 방출(없으면 빈 DataFrame). 엔진이 각 역할 sub-pipeline 실행 직전 현재 상태를 주입한다. `data_source`/`trade_client`/`ledger`와 동일한 주입 채널 패턴.

3. **watchlist 항목 스키마** = `ticker` + `name` + `register_date`(최초 등록일 — 재발굴 시 갱신 안 함, 갈래B "며칠~몇 주 이월" 추적) + 발굴 통과 컬럼(`score_*` 등 — 현 백테스트 `score_cols` 패턴 계승 + 알림 "왜 등록됐나" 근거).

4. **watchlist 잔류 정책** (단일 경로 — bypass 없음): 발굴 통과 → watchlist 등록(이미 있으면 register_date 유지). 타점 통과 **+ 슬롯 확보**한 종목만 pending화하며 watchlist에서 제거. **슬롯 부족 · 타점 미통과 종목은 watchlist에 잔류**해 다음 시점 재평가(퇴출조건이 걸리거나 슬롯/타점이 나면 처리).
   - **후방호환 완화**: 발굴만 있는(타점 빈통과=전부 통과) spec은 슬롯 부족분이 watchlist에 잔류하므로 기존 04의 "슬롯 부족분 폐기"와 **비트 동일이 아니라 의미 동등**(결국 슬롯만큼 진입; interval=1 회귀로 검증). 04 계열 가설 백테스트 결과의 미세 변동은 수용 — watchlist 머무름이 이 작업의 존재 이유이고(04 −15%의 근본 원인), 04 계열은 재검증 대상이다.

5. **청산 = 이번 슬라이스 범위 밖**. 청산 포트는 만들되 비워두고, 청산은 기존 `decide_exit` 스칼라 파라미터(`stop_loss_pct`/`take_profit_pct`/`hold_days`) 경로를 유지한다. 본문 "stop/take 파라미터 → 청산 노드 이전"은 후속 슬라이스.

6. **범위 = 백엔드 + `claude/*` 워크스페이스 JSON 시드** (claude-canvas-sync에서 정착한 검증 경로). 프론트 4핸들 연결 UI는 후속 슬라이스.

이슈: [.scratch/watchlist-state-engine/issues/01](../../.scratch/watchlist-state-engine/issues/01-meta-node-four-roles-infra.md).

---

## 구현 결정 — 슬라이스 3: 청산 노드화 (2026-06-03, grill-with-docs)

함의 3(Trade 노드 stop/take 파라미터 → 청산 노드 이전)의 실현. 4역할(발굴/퇴출/타점/**청산**) 완전 노드화 완성.

1. **통합 청산 노드** — 손절/익절/시간을 한 노드로(현 `decide_exit` 로직을 품음). 분리(노드별 Filter + Combine)는 first-trigger 우선순위·갭-체결(ADR 0001: 시가가 임계가를 갭으로 관통하면 *그 시가* 체결)·동시 트리거 시 체결가 충돌을 표현하지 못해 기각. 노드는 "청산 대상 + `exit_reason` + `price_policy` + `exit_price`"를 결정한다 — **stop/take 체결가는 진입가 대비 노드 파라미터(pct)라 엔진이 모르므로 노드가 `exit_price`까지 산출**(갭-체결 시가도 노드가 당일 바를 갖고 해석). 엔진은 체결·자본 반영(`_finalize_trade`)만 한다. ADR 0008 경계는 *청산 체결가 결정=규칙=노드 / 자본 반영=엔진*으로 정착 + ADR 0001 갭-체결 보존. (구현 중 발견 — 초안의 "엔진이 체결가 산출"은 stop/take pct를 엔진이 모른다는 사실로 정정.)

2. **positions 주입 스키마** — `PositionsSourceNode`가 `avg_price`(=진입가) + `days_held`(엔진이 영업일 인덱스로 계산해 주입) 방출. 청산 노드가 avg_price 대비 손절/익절, days_held 대비 시간 청산 판정. 실거래 positions(KIS 잔고)는 `days_held` 부재 → 시간 청산 자동 skip(기존 실테스트와 동일).

3. **후방호환** — 청산 포트 미배선 시 기존 스칼라 `decide_exit` 경로 유지(슬라이스 1·2 일관). Trade 노드 stop/take 파라미터는 폴백으로 보존(완전 제거 아님 — 미배선 워크스페이스 보호). 기존 백테스트 테스트 회귀 0이 기준.

4. **스코프** — 이번 슬라이스는 백테스트 청산만. 실테스트(`_run_paper._exit_held`) 청산 노드화는 후속(같은 `decide_exit` 공유라 자연 확장).

5. **청산 노드 카테고리** — 행 줄임(청산 대상) + 컬럼 추가(`exit_reason`/`price_policy`)는 기존 Filter(컬럼 보존)·Score(행 보존) 계약에 안 맞음 → tdd 첫 단계에서 인터페이스 설계(전용 베이스 또는 계약 완화). decide_exit를 품는 deep module이 목표.

이슈: [.scratch/watchlist-state-engine/issues/03](../../.scratch/watchlist-state-engine/issues/03-liquidation-node.md).

---

## 구현 결정 — 슬라이스 4: 비중 (sizing) (2026-06-03, grill-with-docs)

설계문서 §3.5 + §4 ADR감 4(sizing 엔진 확장)의 실현. "변동성 반비례 비중"을 이 ADR의 경계(**규칙=노드, 자본=엔진**)에 얹는다 — 가중치 *산출*은 노드(weight 컬럼), 자본 *배분*은 엔진(`decide_qty`).

1. **고정 배율 모델** — 균등(`equity/max_positions`)에 종목별 배율을 곱한다. 진입이 시점에 걸쳐 1건씩 일어나 "동시 보유 집합 전체"를 진입 시점에 모르므로, `Σweight=1` 정규화(집합 의존)를 피하고 **종목 독립 배율**을 쓴다. cash 제약이 합 초과를 자연 흡수. 미배선/미운반 시 배율 1.0 = 균등 환원(후방호환·ON/OFF 실험). **기각**: 배치 정규화(같은 시점 진입분 합 1 — 슬롯·기보유와 상호작용 복잡), 동적 리밸런싱(전황 "타점에 사서 청산까지 보유" 철학과 불일치).

2. **배율 = 노드 / 곱하기 = 엔진** (본 ADR 경계 일관). 신규 `SizeWeightScoreNode`(Score)가 `weight_size = clamp(목표일변동성 ÷ 종목일변동성, [floor, cap])` 산출 — 종목 독립이라 정규화 집합이 불필요(노드가 완결). 엔진 `decide_qty`에 `size_multiplier` 추가, `base_alloc = equity/max_positions × multiplier`. **기각**: 변동성을 엔진이 직접 조회(규칙을 엔진에 박기 — 본문 (가) 거부 일관).

3. **발굴 시점 배치** — 배율 노드를 발굴 파이프라인에 둔다. 실테스트(`_enter_top1`의 `run_at`=발굴 별칭, pipeline.py)는 타점을 안 돌리므로, 발굴에 둬야 백테스트·실테스트 양쪽이 비중을 받는다. 변동성(20일 stdev)은 발굴~타점 며칠로 거의 안 변해 "등록 시점 변동성"을 수용. 운반: `score_*` 운반(`_discover_to_watchlist`·`_extract_score_cols`)을 `weight_*`까지 일반화해 발굴→watchlist→pending→진입까지 따라간다(노드는 어느 역할에 꽂든 운반됨).

4. **계좌 10% 차단기 = 엔진 종가 MTM 최후체크** (손절 3겹 ③, 자본 의존이라 노드 불가 — 설계문서 §3.6). "한 종목 평가손실 ≥ 계좌 10%"는 *계좌 전체 평가*가 필요하고 일봉에선 종가에만 정합(장중 equity는 비현실 근사) → 매 영업일 장중 first-trigger 청산(고정%/변동성/익절) 통과분을 **종가에 평가**: `(진입가−종가)×주수 ≥ account_stop_pct × 당일 종가 MTM equity`면 종가 청산(`exit_reason=account_block`). "최우선"은 종가 단계 내 우선으로 정합 — 장중 stop이 먼저 터지면 그것이 우선이고, 차단기는 갭 등 특수상황의 최후방어(고정 손절이 켜지면 거의 미발동). **자본 레이어(`initial_capital`) 활성 시에만** — 퍼센트 모델은 equity가 없어 배율·차단기 모두 미적용(균등).

5. **스코프 = 백테스트 + 실테스트** (`decide_qty` 공유). 실테스트는 4역할 미적용(발굴→즉시진입)이나 발굴 weight·decide_qty multiplier·`_exit_held` 후 종가 차단기로 비중·차단기가 적용된다. 실테스트 4역할化(타점·watchlist)는 별도 후속.

6. **후방호환** — 배율 노드 미배선 spec은 `weight_size` 부재 → multiplier 1.0 → 균등. `account_stop_pct` None이면 차단기 off. 기존 백테스트 회귀 0이 기준. ON/OFF 비교는 시드 2벌(균등 `jeonhwang-watchlist-v1` / 비중 `jeonhwang-watchlist-sizing-v1`)로 기여도 분리.

이슈: [.scratch/watchlist-state-engine/issues/04](../../.scratch/watchlist-state-engine/issues/04-position-sizing.md).

---

## 구현 결정 — 슬라이스 5: 청산 = 책 충실(짧은 익절 빈도) + 변동성 이탈① (2026-06-05, grill-with-docs → 책 재대조 정정)

⚠️ **정정**: 이 슬라이스 초안(같은 날)은 고정 익절을 제거하고 20일선 이탈까지 보유하는 "추세화"로 갔으나, **책 재대조에서 전황 방법론을 일반 추세추종 교리로 덮은 오류**임이 드러나 정정했다. 전황 손익비(책 p158)는 *"저변동성 중대형주 2~5% 익절 × 큰 비중 × 빈도 = 누적, '큰 한 방' 아님"* — 추세 종목을 골라 **짧은 익절을 자주** 먹는 전략이다. **avg_hold 1.6일은 추세추종 무력화가 아니라 전황 정체성과 일치**한다(터틀류 let-winners-run은 전황이 아님). 백테스트도 책 충실(익절5%/손절3%) capital −0.06% > 초안 추세화(익절 제거) −5.74%로 책이 우위.

1. **전황 청산 = 책 손절 3겹 + 익절** — 익절 2~5%(손익비 p158, 빈도 누적) + 고정 손절 3~5%②(손절 3겹) + **변동성 이탈①**(평소 N배 = 단/장기 변동성 비율 ≥ N, 본 슬라이스 신규 구현) + 계좌 10%③(엔진 차단기, 슬라이스 4). 20일선은 전황에선 **watchlist 퇴출/후보 강등**에 쓴다(청산 즉시 아님, 책 p245). **노드 확장 보존(전황 미배선)**: `decide_exit`에 ma_break(종가<20MA·종가체결)·disaster_stop(−10% 갭)도 구현했으나 책 전황엔 없어 전황 시드엔 미배선 — 노드 라이브러리 옵션으로 보존(다른 매매법 조합용, "모든 것을 노드로").

2. **체결가 = 추세 종가 / 재앙 갭-체결** — 20일선·변동성 이탈은 **종가 기준**(추세 판정은 종가 확정 후, 장중 터치는 노이즈) → 종가 체결. 재앙 손절(−10%)만 장중 갭-체결(ADR 0001: 갭-down은 시가, 장중은 stop). first-trigger 우선순위: 갭재앙(시가) → 장중재앙(stop) → 변동성 이탈(종가) → 20일선 이탈(종가) → 시간(종가).

3. **노드 데이터준비 + 순수 판정 경계** — `LiquidationSignalNode`가 `get_ohlcv(과거 ~25일 + 당일)`로 20MA·변동성 비율을 계산(노드 = 데이터 접근)해 확장된 `decide_exit`(순수 first-trigger, ADR 0005 엔진 경계)에 넘긴다. 슬라이스 3의 decide_exit 래핑 구조 위에 추세 트리거 통합 — 분리(Filter+Combine)는 first-trigger·갭-체결 표현 불가(슬라이스 3 일관).

4. **퇴출과 추세이탈 지표 공용** — watchlist 퇴출(20일선 이탈 OR 변동성 ≥ 2.0)과 청산의 추세이탈 부분이 **같은 지표**다. 청산 = 퇴출 추세이탈 + 재앙손절 + 시간 안전망. "추세 이탈하면 watchlist도 빠지고 보유도 청산"의 의미 일관(설계 §3.6 "변동성 비율 노드 양방향").

5. **후방호환** — 기존 `stop_loss_pct`/`take_profit_pct`/`hold_days`는 보존(미배선 spec·슬라이스 3 일관). 새 파라미터(`ma_break_period`·`vol_exit_ratio`·`disaster_stop_pct`)는 옵셔널 추가. 기존 백테스트 회귀 0 기준.

6. **스코프** — 백테스트 청산(decide_exit 공유라 실테스트 자연 확장). 임시값 1차(20MA 20 · 변동성 5/20 ≥ 2.0 · 재앙 −10% · 시간 60) → 2차 백테스트 최적화.

근거: 진단 핸드오프 [docs/handoffs/2026-06-05-jeonhwang-6layer-diagnosis.md](../handoffs/2026-06-05-jeonhwang-6layer-diagnosis.md), 설계문서 §3.6.
