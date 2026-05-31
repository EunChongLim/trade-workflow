# Phase 1 노드 카탈로그

swing-trader의 노드 라이브러리 초기 세트. 그릴링과 [ADR](adr/) 결정을 기반으로 정의됨. 본 문서는 **노드 명세**이지 상세 구현 스펙은 아니며, 각 노드의 정확한 파라미터/UI/내부 동작은 구현 단계에서 결정.

모든 일반 노드는 **DataFrame in → DataFrame out 함수**. 메타 노드(Backtest)만 예외 (시점 재실행기).

---

## MVP 단계

| 단계 | 목표 | 포함 노드 |
|---|---|---|
| **MVP 0** | 노드 시스템 + 실행 엔진 기본 동작 | Source 1 + Filter 1 + Output 1 = 총 3개 |
| **MVP 1** | 다양한 매매 분석을 노드 조합으로 표현 가능 | + Filter 5 + Combine + Score 2 + Source 1 + Output 1 = 누적 ~13개 |
| **MVP 2** | 백테스트 + 시각화로 전략 검증 가능 | + Backtest 메타 노드 + Output(차트) = 누적 ~15개 |
| **Phase 1 완성** | 알림/보조 노드까지 모두 갖춤 | + 남은 Filter/Score/Source/Output = 총 ~25개 |

---

## Source 카테고리

종목 집합의 시작점. 입력 없음, 출력은 종목 DataFrame.

| 노드 | MVP | 설명 | 주요 파라미터 |
|---|---|---|---|
| **사용자 정의 종목** | 1 | 사용자가 ticker 리스트를 직접 입력 | `tickers: List[str]` |
| **전체 시장** | 1 | 코스피 + 코스닥 전체 | `include_kosdaq: bool` |
| 섹터별 | 후반 | 섹터 분류 기준 종목 | `sector: str` |
| 테마별 | 완성 | 테마주 그룹 (별도 데이터 소스 필요) | `theme: str` |

> **KOSPI200은 primitive Source가 아니다** — `전체 시장`(KOSPI) Source + `시가총액 규모`(`sizes=[large,mid]`) Filter **레시피**로 근사한다. KIS는 과거·벌크 top-N 시총을 제공 못 하고(초당 한도 EGW00201, 순위 API 30캡), pykrx 지수 deposit은 anti-scraping throttle로 신뢰 불가했다. 대신 `.mst` 내장 KRX 시총규모 분류(대형/중형/소형)를 쓴다 — API 호출 0 ([ADR 0004](adr/0004-kis-sole-data-source.md) 2026-05-17 재개정). 규모는 현재 KRX 기준이라 백테스트 시 근사.

---

## Filter 카테고리

조건 통과한 종목만 출력. 행 줄임, 컬럼 유지.

### 가격/추세

| 노드 | MVP | 설명 | 주요 파라미터 |
|---|---|---|---|
| **박스권 돌파** | 0 | 직전 N일 박스권을 X% 이상 돌파한 종목 | `box_period`, `breakout_pct` |
| **이평선 정배열** | 1 | 단기 > 중기 > 장기 이평선 정렬된 종목 | `short`, `mid`, `long` |
| **N일 신고가** | 1 | 직전 N일 신고가 또는 신고가 대비 X% 이내 | `period`, `tolerance_pct` |
| **시장 추세** | 1 | KOSPI/KOSDAQ 지수 close가 직전 N영업일 MA 위/아래일 때 입력 통과 (시장 와이드 게이트) | `index`, `ma_period`, `direction` |
| 골든크로스 | 후반 | 단기 이평선이 장기 이평선 상향 돌파 직후 | `short`, `long`, `within_days` |

### 거래량/수급

| 노드 | MVP | 설명 | 주요 파라미터 |
|---|---|---|---|
| **거래량 급증** | 1 | 평균 대비 N배 이상 거래량 발생 | `avg_period`, `multiplier` |
| **외국인 순매수** | 1 | N일 연속 외국인 순매수 + 최소 금액 | `consecutive_days`, `min_amount` |
| **기관 순매수** | 1 | N일 연속 기관 순매수 + 최소 금액 | `consecutive_days`, `min_amount` |
| 거래대금 임계값 | 후반 | 일평균 거래대금 ≥ X억 | `avg_period`, `min_value` |

### 기본정보

| 노드 | MVP | 설명 | 주요 파라미터 |
|---|---|---|---|
| **시가총액 범위** | 1 | 시총 최소/최대 범위 (소형주/대형주 필터링) | `min_marketcap`, `max_marketcap` |
| **시가총액 규모** | 1 | KRX 시총규모(대형/중형/소형) 분류로 필터 (전체시장과 조합해 KOSPI200 근사, .mst 내장·API 0콜) | `sizes` |
| 상장기간 | 후반 | 신규 상장 종목 제외 등 | `min_days_since_ipo` |

### 기술적 지표

| 노드 | MVP | 설명 | 주요 파라미터 |
|---|---|---|---|
| RSI 범위 | 후반 | RSI 값이 [min, max] 범위 내 | `period`, `min`, `max` |
| 볼린저 밴드 돌파 | 후반 | 볼린저 상단/하단 돌파 | `period`, `std_dev`, `direction` |

### 점수 기반

| 노드 | MVP | 설명 | 주요 파라미터 |
|---|---|---|---|
| **점수 임계값** | 1 | 특정 Score 컬럼 값 ≥ 임계값 (Score 노드와 항상 함께) | `column`, `threshold` |

---

## Score 카테고리

종목에 점수/메트릭 컬럼 추가. 행 개수 그대로, 컬럼 추가.

| 노드 | MVP | 설명 | 주요 파라미터 | 추가 컬럼 |
|---|---|---|---|---|
| **거래량 점수** | 1 | 평균 거래량 대비 비율을 0~100으로 정규화 | `avg_period` | `score_volume` |
| **모멘텀 점수** | 1 | N일 수익률 기반 점수 | `period` | `score_momentum` |
| **수급 점수** | 1 | 외국인+기관 매수 강도 점수 | `period`, `weight_foreign`, `weight_institution` | `score_demand` |
| **상대강도 점수** | 전황 | 종목의 *지수 대비* N일 수익률 스프레드 (>0 = 시장 아웃퍼폼). 백분위 아닌 절대 스프레드라 `ScoreThreshold(≥0)`와 페어 | `index`, `period` | `score_rel_strength` |
| **변동성 점수** | 전황 | 종목의 일간 수익률 표준편차를 부호 반전(저변동성 = 높은 점수). 절대 변동성이라 `ScoreThreshold(≥ −X)`(= 변동성 X 이하)와 페어 | `period` | `score_volatility` |
| 종합 점수 | 후반 | 여러 Score 컬럼을 가중 합산 | `columns: Dict[str, float]` | `score_total` |

---

## Combine 카테고리

두 이상의 입력 흐름을 하나로 합침. ([ADR 0002](adr/0002-dataframe-node-data-model.md) — pandas merge 기반)

| 노드 | MVP | 설명 | 주요 파라미터 |
|---|---|---|---|
| **Combine** | 1 | 두 입력 DataFrame을 `mode`에 따라 결합 | `mode: enum(AND, OR, DIFFERENCE, XOR)` |

- `AND`: pandas inner join (두 입력에 모두 있는 종목)
- `OR`: pandas outer join (어느 한쪽이라도 있는 종목)
- `DIFFERENCE`: A에는 있지만 B에는 없는 종목
- `XOR`: 한 쪽에만 있는 종목 (대칭차)

---

## Output 카테고리

파이프라인 종착점. 결과를 외부로 내보냄. 다음 노드로 흐르지 않음.

### Display (화면 표시)

| 노드 | MVP | 설명 | 주요 파라미터 |
|---|---|---|---|
| **결과 리스트** | 0 | DataFrame을 표 형태로 대시보드에 표시 | `sort_by`, `top_n` (선택) |
| **캔들 차트** | 2 | 선택 종목의 OHLCV 캔들 + 보조지표 차트 | `period`, `indicators` |
| 종목 상세 카드 | 후반 | 종목 클릭 시 상세 분석 정보 카드 | `metrics: List[str]` |

### Export (파일 저장)

| 노드 | MVP | 설명 | 주요 파라미터 |
|---|---|---|---|
| **엑셀 다운로드** | 1 | DataFrame → xlsx 파일 | `filename`, `include_columns` |
| CSV 다운로드 | 후반 | DataFrame → csv 파일 | `filename`, `delimiter` |

### Notify (외부 알림)

| 노드 | MVP | 설명 | 주요 파라미터 |
|---|---|---|---|
| **텔레그램 알림** | 완성 | 발굴 결과를 텔레그램 봇 메시지로 전송 (구현됨) | `chat_id`, `include_columns`, `top_n` (봇 토큰은 `TELEGRAM_BOT_TOKEN` env — 스펙에 평문 미저장) |
| 슬랙 알림 | 후반 | 슬랙 웹훅으로 전송 | `webhook_url`, `template` |

### Persist (저장소 기록)

| 노드 | MVP | 설명 | 주요 파라미터 |
|---|---|---|---|
| 발굴 기록 DB | 완성 | SQLite에 발굴 결과 누적 저장 (시점별 추적) | `table_name` |

---

## 메타 노드

[ADR 0001](adr/0001-backtest-as-meta-node.md) — 일반 노드와 동작 모델이 다른 특수 노드. 자신의 입력 파이프라인 정의를 참조하여 시점 파라미터를 바꿔가며 재실행.

| 노드 | MVP | 설명 | 주요 파라미터 |
|---|---|---|---|
| **Backtest** | 2 | 입력 파이프라인을 과거 기간에 반복 실행하여 매매 시뮬레이션 | `start_date`, `end_date`, `interval`, `entry_rule`, `exit_rule`, `max_positions` |

**Backtest 노드 출력**: 백테스트 결과 DataFrame (거래내역, 누적 수익률, MDD, 승률, 샤프 등). 일반 노드로 연결 가능 (예: 결과 시각화).

**Backtest 파라미터 상세는 [ADR 0003](adr/0003-entry-exit-rules-in-execution-node.md) 참조** — 진입/청산 규칙은 별도 노드가 아닌 Backtest 노드 파라미터에 통합.

---

## Phase 2 추가 예정 (참고)

| 카테고리 | 노드 | 설명 |
|---|---|---|
| Trade (신규) | KIS 매수/매도 노드 | KIS Developers API로 실거래 (모의투자 → 실거래) |
| 사용자 정의 | GUI 수식 빌더 | 사용자가 코드 없이 새 노드 정의 |

---

## 확장 가이드 (신규 노드 추가 시)

새 노드 구현 절차:
1. 카테고리 결정 (Source / Filter / Score / Combine / Output / 메타)
2. 입출력 DataFrame 시그니처 정의 (입력 컬럼, 출력 컬럼 추가/감소)
3. 파라미터 정의
4. 노드 클래스 구현 (기반 클래스 상속)
5. 노드 라이브러리 등록 (카테고리, 표시 이름, 아이콘)

새 카테고리 추가는 매우 드물어야 함 (Phase 2의 Trade 카테고리 외에는 거의 없을 듯). 새 카테고리 도입 시에는 ADR 작성 권장.

새 메타 노드 추가는 [ADR 0001](adr/0001-backtest-as-meta-node.md)에서 기술한 시점 재실행기 메커니즘 구현이 필요하므로 비용이 큼.
