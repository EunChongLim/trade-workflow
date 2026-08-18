# 시장 데이터 소스를 KIS Open API 단독으로 전환 (pykrx/FinanceDataReader 폐기)

Phase 1 시장 데이터 소스를 **한국투자증권 KIS Open API 단독**으로 전환한다. `PyKrxDataSource`·`FinanceDataReaderDataSource`를 제거하고 `DataSource` 추상화 뒤에 `KisDataSource` 어댑터 하나만 둔다. CONTEXT.md의 기존 데이터소스 결정("Phase 1 = pykrx + FinanceDataReader")을 개정한다.

이렇게 결정한 이유:

1. **근본 원인이 "비공식 공개 엔드포인트 스크래핑" 클래스**다. pykrx의 `get_market_ohlcv_by_date`는 종목마다 `fchart.stock.naver.com`(Naver)을, 종목 마스터/시세는 `data.krx.co.kr`을 스크래핑한다. 전체시장(700+) 스캔 시 수십 회 만에 anti-scraping rate-limit에 걸려 read timeout으로 영구 실패함을 진단으로 확정("전체→거래량급증 OHLCV 28~51/712 멈춤"). KRX 벌크 엔드포인트도 동일하게 비-JSON 차단을 관측. FinanceDataReader도 동일 클래스(`fdr.DataReader` per-ticker)라 폴백으로 둬도 같은 벽에 부딪힌다.
2. **KIS는 공식 인증 API + 명시적 rate-limit**이다. 한도만 준수하면 anti-scraping 차단 없이 전체시장 스캔이 **완주**한다(영구 실패 → 신뢰성 있는 완료). `CachedDataSource`(parquet)로 웜 실행은 빠르다.
3. **Phase 2 실거래 스택이 이미 KIS로 확정**돼 있었다. 데이터 레이어를 KIS로 앞당기면 Phase 1·2가 단일 소스로 통합되고 스크래핑 취약성 클래스가 코드베이스에서 사라진다. `DataSource` ABC는 애초에 환경별 구현체 교체용 seam으로 설계됐다(이 전환이 그 의도된 사용처).

함께 확정한 하위 결정(각각 되돌리기 어렵고 맥락 없으면 의아한 트레이드오프):

- **자격증명 분리 — 안전 원칙**: Phase 1 데이터/조회는 **실전(live) 데이터 키 전용**으로만 호출한다. 주문 API를 일절 호출하지 않으므로 금전 리스크는 0이며, 휴장일/종목기본 등 모의 미지원 엔드포인트 제약도 사라진다. **모의(mock) 키는 Phase 1 어디에서도 사용하지 않는다 — 그 보존 가치는 오직 Phase 2 실거래 검증(미검증 전략이 실전 키로 오발주되는 사고 방지)이다.** Phase 2 Trade 노드는 모의/실전 키를 명시적·가드된 선택으로만 사용한다(상세 가드 설계는 Trade 작업 단위에서 별도 ADR). `KisDataSource`는 데이터 키만 보유하고 주문 엔드포인트 코드를 두지 않는다. env는 `KIS_DATA_*`와 (향후) `KIS_TRADE_*`로 네임스페이스를 분리한다.
- **수정주가 사용**(`FID_ORG_ADJ_PRC=0`): 액면분할/증자 종목에서 원주가는 가짜 급등락을 만들어 거래량급증·박스권돌파·손절 등 규칙을 엉터리로 트리거한다. 이동평균/RSI/골든크로스 등 모든 지표와 백테스트가 과거 시계열 연속성에 의존하므로 수정주가가 정확하다(폐기하는 pykrx는 원주가였고 잠재 버그였다). CONTEXT.md의 "Look-ahead/백테스트 정확도" 절대 원칙과 부합.
- **`get_business_days`는 기준 종목 OHLCV의 거래일에서 유도**(단일 출처) + 영속 캐시. 백테스트의 시점 순회 캘린더가 그 백테스트가 실제 쓰는 OHLCV 데이터 가용일과 **정의상 일치**하여 desync가 불가능하다. 기준 종목은 광범위 프록시(기본 KODEX 200 `069500`, 요청 범위가 그 상장 이전이면 장수명 종목 `005930`).
- **유니버스(전체종목/종목명)는 KIS 종목 마스터 파일**(`kospi_code.mst`/`kosdaq_code.mst`)에서 얻는다. (KOSPI200 정확 멤버십은 본 ADR의 **2026-05-17 개정**으로 도구의 primitive에서 제외 — 아래 개정 절 참조.) KIS REST에는 "전체 상장 종목"을 주는 엔드포인트가 없다(종목 코드를 알아야 조회 가능 — 닭-달걀). 마스터 파일은 공식 배포이며 1회 다운로드로 전 종목을 커버한다. `.cache/` 1일 캐시 + 다운로드 실패 시 마지막 캐시(stale) 사용.

거부한 대안:

- **FinanceDataReader를 비상 폴백으로 유지**: 동일 스크래핑 클래스라 전체시장 시나리오에서 똑같이 실패 → 거짓 안전감 + 유지보수 부담. 테스트는 이미 `DataSource` seam에서 fake로 모킹하므로 오프라인 경로로도 불필요.
- **KRX 벌크 by-date(`get_market_ohlcv_by_ticker`)로 요청 수 축소**: 요청 수는 ~38회로 적지만 KRX 공개 사이트 스크래핑이라 동일 취약성(진단 중 비-JSON 차단 관측). 비공식 소스 의존이라는 클래스 문제는 그대로.
- **pykrx 경로에 재시도+요청간격 밴드에이드**: 전체시장 스캔이 매우 느려지고 Naver가 더 세게 막으면 여전히 취약. 근본 클래스 문제 미해결.
- **`chk-holiday`(휴장일 전용 API)로 영업일 조회**: 모의 미지원 + "가급적 1일 1회 호출" 취약성 + OHLCV 가용일과 엣지 불일치(desync) 가능. 유일한 추가 가치는 "미래 개장일"인데 현재/근시일 필요 기능이 없어 YAGNI. 향후 필요 시 공통 캐시에 섞지 않는 별도 경로로 도입.

함의:

- 사용자는 **실전 데이터 app-key/secret을 발급**해 `KIS_DATA_*`에 채워야 한다(데이터 전용, 주문 미호출이라 안전). 모의 키는 Phase 2까지 보존.
- KIS도 OHLCV는 종목당 1요청(벌크 없음). 전체시장 콜드 스캔은 클라이언트 토큰버킷으로 KIS 한도를 준수하며 완주(느림) → `CachedDataSource` + rate-limiter가 필수. 직전 작업의 협력적 중지(`report_progress`/`raise_if_cancelled`/`except→raise_if_cancelled`)·종목별 진행표시·10s HTTP 타임아웃을 KIS 어댑터에서 그대로 재사용.
- `get_investor_net_buy`가 KIS `inquire-investor`로 동작하여 **KRX 회원 인증(`KRX_ID`/`KRX_PW`) 의존이 완전히 제거**된다(.env.example/관련 에러 경로 정리).
- 접근토큰은 1일 1회 발급·6시간 재사용·24시간 유효 원칙이라 `.cache/`에 영속하고 재사용해야 한다(매 실행 재발급 시 KIS가 차단).
- Phase 2 Trade 노드의 모의/실전 키 선택 가드는 본 ADR 범위 밖 — Trade 작업 단위에서 별도 ADR로 설계.

구현 중 실데이터로 확정한 사실 (라이브 검증):

- KIS 종목 마스터(.mst)의 **그룹코드는 단일 문자**(REST API의 두 글자 코드와 다름): `S`=주권(보통주/우선주), `E`=ETF/ETN, `B`=펀드, `R`=리츠 등. `get_all_tickers`/`get_ticker_names`의 종목 유니버스는 **`group_code == "S"`**로 필터해 기존 "전체 시장"(주식) 의미를 유지(필터 없으면 ETF/펀드 포함 2500+; 필터 후 KOSPI ≈924로 pykrx ~948급). .mst는 고정폭(문자)이라 cp949 **strict 디코드**(errors="ignore"는 바이트 drop으로 오프셋 밀림).
- 라이브 검증: 전체시장→거래량급증에서 OHLCV가 옛 Naver 죽음구간(28~51)을 지나 꾸준히 진행, 중지 0.06s 반영 — 보고된 "28/712 멈춤 + 중지 무반응" 해소.
- **`get_kospi200` — 좁게 격리된 pykrx 예외 (의도적 결정)** ⚠️ **2026-05-17 개정으로 철회됨 — 아래 "개정" 절이 이 결정을 대체한다. 이 문단은 이력 보존용.**: KIS .mst의 'KOSPI200섹터업종'은 멤버십 Y/N이 아니라 광범위 지수업종코드(KOSPI 'S' 924 중 ~785에 값)라 정확한 구성 도출 불가. KIS REST에도 KOSPI200 전체구성 엔드포인트가 없다. 따라서 **구성종목 티커만 pykrx `get_index_portfolio_deposit_file("1028")` 단일 호출**로 가져오고(이름은 KIS 마스터로 매핑), 실패 시 명확한 `DataSourceError`(침묵 오염 금지). 이는 "pykrx 완전 폐기"의 **의도적 예외**다 — 근거: ① KIS로 정확 도출 불가 ② 보고된 버그(per-ticker 700루프 스크래핑)와 **등급이 다른 저빈도 단일 인덱스 호출** ③ 틀린 지수구성으로 백테스트가 오염되느니 정확한 출처(pykrx index deposit)가 낫고 실패는 명시적. **격리 범위**: pykrx는 `get_kospi200`의 이 한 곳에서만 import/사용하며 OHLCV/investor/market_cap/business_days/universe 등 모든 스캔 경로는 KIS 단독 유지. (pykrx KRX 스크래핑은 동일 취약성 클래스라 throttle 시 이 노드만 명확 에러 — 별도 소스 노드, 보고된 전체시장 버그와 무관)

## 개정 — 2026-05-17: `get_kospi200` pykrx 예외 철회, KOSPI200을 노드 레시피로 대체

**상태**: 위 "구현 중 실데이터로 확정한 사실"의 `get_kospi200` 예외 결정을 **대체(supersede)**한다. 본 ADR의 나머지(KIS 단독 전환, 자격증명 분리, 수정주가, 영업일 유도, .mst 유니버스, 그룹코드 단일문자)는 그대로 유효.

**철회 근거 — 예외의 전제가 실측으로 반증됨**: 원 결정은 pykrx `get_index_portfolio_deposit_file("1028")`를 "보고된 per-ticker 700루프 스크래핑과 **등급이 다른** 저빈도 단일 인덱스 호출"이라 안전하다고 가정했다. 그러나 도입 직후 **연속 2개 세션에서 이 단일 호출이 모두 KRX throttle**(`get_index_ohlcv_by_date`가 비-JSON 응답, `Expecting value: line 1 column 1`)로 실패했다. 즉 호출 빈도·등급과 무관하게 **동일 anti-scraping 취약성 클래스**다 — "저빈도라 안전" 전제가 거짓. 예외를 유지하면 도구가 제공한다고 문서화한 "코스피200 Source"가 실사용에서 신뢰 불가.

**새 결정**:

1. **`get_kospi200`(DataSource ABC/KIS/Cached) · `KOSPI200SourceNode` · pykrx 의존성을 코드베이스에서 완전 제거**한다. 본 ADR 본문 결정 1의 "pykrx 완전 폐기"가 *예외 없이* 문자 그대로 달성된다 — 스크래핑 취약성 클래스가 코드베이스에서 0이 된다.
2. **KOSPI200은 도구의 primitive가 아니라 노드 레시피**다: `전체 시장`(`AllMarketSourceNode`, KOSPI = .mst group `S` ≈924) Source → 새 **`시가총액 상위 N` Filter**(`top_n` 기본 200). 백엔드 로직 없이 사용자가 노드 2개로 조합. 결과 컬럼(ticker/name)은 옛 `get_kospi200`과 동형. ⚠️ **아래 결정 2~4(`시가총액 상위 N` via `get_market_cap`)는 동일자 "재개정" 절로 다시 대체됨 — 그 절이 권위 출처. 이 문단은 이력 보존용.**
3. **새 `시가총액 상위 N` Filter 계약**: 입력 종목의 `get_market_cap`을 조회해 시총 내림차순 정렬 후 상위 `top_n` 통과. 기존 `시가총액 범위` 필터와 동일 패턴 — **컬럼 미추가**(Filter invariant 준수), 시총 없는 종목 skip, 동점은 ticker 오름차순으로 결정적 절단.
4. **Look-ahead 캐비엇 (수용·문서화)**: KIS `get_market_cap`은 현재 스냅샷만 제공(과거 시총 없음 — 본 ADR 본문 함의에서 이미 확정). 따라서 Backtest 모드에서 `시가총액 상위 N`을 KOSPI200 대용으로 쓰면 과거 시점도 *오늘 시총*으로 순위를 매겨 look-ahead·생존편향이 발생한다. 이는 **노드가 look-ahead를 위반하도록 설계된 것이 아니라 데이터소스 능력 갭**이며, 본 ADR이 이미 수용한 `get_market_cap`/`시가총액 범위` 필터의 동일 한계와 일관된다(거부·경고 없이 수용). **Live 발굴은 정확**. 이 캐비엇은 노드 docstring과 본 절에 명시한다 — CONTEXT.md "Look-ahead 절대 원칙"은 노드 구현 규율을 말하며, 데이터소스가 과거 시총을 못 주는 것은 그 규율 위반이 아니라 명시된 한계로 처리한다.
5. **죽은 `is_kospi200` .mst 필드 제거**: 본 ADR이 "부정확(KOSPI 'S' 924 중 ~785에 값)"으로 문서화한 `MasterRow.is_kospi200`은 어떤 노드도 쓰지 않는다(옛 `get_kospi200`은 pykrx 사용). 알려진-오류 필드를 남기지 않도록 dataclass·파싱·`.mst` 캐시 JSON 스키마에서 제거한다(.mst 캐시 schema 1회 변경 → 다음 실행 시 재다운로드).

**거부한 대안**: ① pykrx 재시도/대기 — 동일 취약성 클래스라 근본 미해결(사용자도 거부). ② `KOSPI200SourceNode`를 내부적으로 전체시장+시총상위200으로 재구현한 deprecated 별칭 — "백엔드 로직 없이 노드로" 원칙과 배치되고 근사를 정확 KOSPI200처럼 숨겨 사용자 오해 유발. ③ 백테스트 모드에서 `시가총액 상위 N` 실행 거부 — 동일 한계의 기존 `시가총액 범위` 필터(거부 안 함)와 비일관이고 KOSPI200 백테스트 자체가 불가능해짐.

## 재개정 — 2026-05-17 (동일자): `시가총액 상위 N`(get_market_cap) 폐기, `.mst` 시총규모 필터로 대체

**상태**: 바로 위 "개정" 절의 **결정 2·3·4를 대체(supersede)**한다(결정 1=pykrx 완전 제거, 5=is_kospi200 제거는 유효). KIS 단독·자격증명 분리 등 본 ADR 본문도 그대로 유효.

**철회 근거 — 라이브에서 실현 불가 판명**: `시가총액 상위 N`은 입력 종목 전체의 `get_market_cap`(KIS `inquire-price`, **종목당 1콜**)을 호출한다. `전체 시장`(KOSPI ≈924)과 조합한 KOSPI200 근사 레시피를 실행하자 ~274번째 호출에서 KIS가 **`EGW00201`(초당 거래건수 초과, HTTP 500)** 반환, 클라이언트 무재시도로 노드 abort. KIS 스펙 확인 결과 시총 벌크는 `ranking/market-cap`(FHPST01740000) 하나뿐인데 **최대 30건·페이징 불가**(순위 API 전부 동일). 즉 KIS로 top-200 시총을 효율적으로 얻을 방법이 **근본적으로 없다**. 그릴링이 이를 못 잡은 이유: 단위 테스트가 fake DataSource를 써서 `get_market_cap`×924의 **실현 가능성/비용**이 아니라 look-ahead만 검증했다(교훈: 데이터소스 호출량이 큰 노드는 라이브 비용을 설계 시 반드시 검증).

**새 결정**:

1. **`시가총액 상위 N`(`MarketCapTopNFilterNode`)·`top_n`·per-ticker `get_market_cap` 경로를 폐기.** KOSPI200/대형주 유니버스는 **KIS `.mst` 마스터에 내장된 KRX 시가총액 규모 분류**로 대체한다(API 호출 0, 레이트 한도 없음, pykrx 없음, 본 ADR anti-scraping 철학과 일관).
2. **`.mst` part2[3] 시총규모 코드 파싱**: `1`→`large`(KOSPI 실측 99) / `2`→`mid`(194) / `3`→`small`(513) / `0`·공백→`""`(미분류 112). `MasterRow.cap_size` 추가(.mst 캐시 스키마 v2→v3, 파일명 bump로 재다운로드). KOSDAQ도 동일 오프셋 가정.
3. **`DataSource.get_market_cap_size(tickers)→[ticker, cap_size]`** 추상 메서드 추가. KIS는 마스터에서 매핑(외부 호출 0), Cached는 passthrough. 마스터에 없는 ticker는 결과 제외(`get_ticker_names` 누락 규약과 동일).
4. **새 `시가총액 규모` Filter(`MarketCapSizeFilterNode`, `market_cap_size_filter`)**: `sizes: list[Literal["large","mid","small"]]`(기본 `["large","mid"]`≈293≈KOSPI200 근사). cap_size ∈ sizes만 통과, 미분류/마스터 부재는 탈락, 컬럼 보존(Filter invariant). KOSPI200 근사 = `전체 시장` + 이 필터.
5. **Look-ahead 캐비엇**: 규모 분류는 현재 KRX 기준(과거 시점 분류 아님)이나, 정밀 순위가 아닌 **안정적 구간 분류**라 백테스트 드리프트·영향이 정밀 시총 순위보다 작다. Live 정확. 노드 docstring·본 절 명시.

**거부한 대안**: ① `ranking/market-cap`(30 하드캡) — KOSPI200(200) 불가, 초대형 30종목 한정이라 목표 미달. ② pykrx 벌크 시총 재도입 — 동일자 "pykrx 완전 폐기"를 또 역전 + 동일 스크래핑 취약성(get_kospi200처럼 throttle 가능). ③ per-ticker + 디스크캐시 + EGW00201 백오프 재시도 — 하루 첫 콜드 스캔이 수분·취약, 사용자가 레이트 한도 싸움을 명시 거부. (①~③은 사용자와 묶음 질문으로 합의해 ".mst 시총규모" 채택.)

## 추가 — 2026-05-17: KIS 클라이언트 EGW00201 지수 backoff 재시도

**맥락**: `시가총액 규모`(.mst)는 시총만 우회한다. **외국인/기관 순매수·거래대금 등 다른 per-ticker 노드**(`get_investor_net_buy` 등)는 전체시장(~924) 스캔 시 동일 `EGW00201`(초당 한도, HTTP 500)에 걸렸고, 클라이언트가 첫 비-200에서 즉시 abort했다(외국인/기관은 같은 `inquire-investor` 1콜이라 차이 없음 — 한쪽만 실패한 건 캐시/투입종목수 차이).

**결정**: `KisClient.get`에 **지수 backoff 재시도**(기본 base 0.5s, ×2, cap 8s, 최대 5회) 추가. 이는 위 "거부한 대안 ③"과 모순이 아니다 — ③은 *market_cap*(parquet 캐시 없음 → 매 프로세스 콜드, 항상 느림) 해법으로서 거부한 것이고, 본 결정은 **parquet 캐시되는 per-ticker 메서드(investor/OHLCV)의 일반 회복력**이다(콜드 1회만 느리고 이후 웜). 재시도 대상 외 5xx·`rt_cd!=0`은 종전대로 즉시 `DataSourceError`(실에러 은폐 금지). backoff 직전 `raise_if_cancelled`로 협력적 중지 단일 채널 유지(긴 대기 중 중지 반응). 라이브 검증: 400종목 `get_investor_net_buy`가 EGW00201을 타고 넘어 32s 완주(이전엔 ~274콜에서 abort). market_cap은 여전히 `.mst` 규모 분류로 우회(per-ticker 미사용)가 원칙.

**개정 (2026-05-17, 동일자 — 병렬 부하 검증으로 확장)**: 사용자 지시로 *전체시장 + 필터 병렬* 직접 검증하자, EGW00201만 잡는 재시도로는 부족함이 드러났다. **병렬(ThreadPool 4워커)에서는 `EGW00316`("조회 처리 중 오류 … 재 조회 수행 부탁드립니다" — KIS가 명시적으로 재시도 요청)와 `OPSQ1002`("SESSION FULL" — 동시 세션풀 초과)가 지배적**(13필터 병렬 시 5통과/9실패, 전부 이 둘). 따라서:
- 재시도 대상을 transient 패밀리 `_RETRYABLE_MSG_CDS = {EGW00201, EGW00316, OPSQ1002}`로 확장(전부 HTTP 500 + JSON `msg_cd`).
- backoff에 **jitter 가산**(기본 `[0, base)` 균등난수) — 병렬 워커가 동시 재시도해 다시 충돌(thundering herd)하는 것 방지.
- **검증**: 사용자 지시대로 *1~2개씩만* 병렬 재검증(13 전체 병렬은 KIS 한도 초과 — 현실 사용 범위 아님). `box_breakout+n_day_high`, `market_cap_range+rsi_range` 등 2병렬 전체시장(924)이 이전 EGW00316/OPSQ1002 실패 경로를 타고 넘어 **완주**(market_cap_range 무캐시 924콜 74.7s 포함). **함의: 다수 per-ticker 필터를 13개씩 한꺼번에 전체시장 병렬하는 것은 지원 범위 밖**(KIS 동시성 한도) — 현실 워크플로는 소수 필터 조합. `_MAX_WORKERS`·동시성 캡 도입은 보류(검증 범위에서 retry+jitter로 충분).

## 추가 — 2026-05-17: 동시 in-flight 캡(KisClient gate) + UI 설정 모달 — 병렬 "보류" 해제

**상태**: 바로 위 "개정(병렬 부하 검증)" 절 마지막 문장 *"`_MAX_WORKERS`·동시성 캡 도입은 보류"* 를 **해제(supersede)**한다. 사용자 요청("다 필터 병렬처리 최대 개수 사정필요")으로 동시성 정책을 확정. ADR 0004 본문·기타 동일자 절은 그대로 유효. (이슈: `.scratch/kis-parallel-concurrency/issues/01-multi-filter-fullmarket-concurrency-cap.md`.)

**근거 — 제약의 실재 위치 확정**: ① 실패(`OPSQ1002` SESSION FULL)는 초당 요청률이 아니라 **동시 in-flight 세션 수** 초과다. ② `KisClient._pace()`의 락은 요청 *시작 간격*만 직렬화하고 실제 HTTP는 락 밖 → 파이프라인 워커 N개면 in-flight N개. ③ `app.state.data_source`는 lifespan에서 1회 생성되는 **단일 공유 KisClient** → 클라이언트 내부 캡이 곧 진짜 프로세스-글로벌 캡. 따라서 캡은 제약이 물리적으로 존재하는 KIS 클라이언트에 둔다(스케줄러 `_MAX_WORKERS`가 아니라).

**언어 정밀화**: "최대 병렬 필터 개수"의 정밀한 레버는 **"동시 in-flight KIS 요청 상한 K"**다. 캡을 클라이언트에 두면 **병렬 필터 개수는 무제한**(초과분은 gate에서 대기)이 되고 답해야 할 수치는 K 하나로 수렴 — 필터를 많이 쌓아도 *느려질 뿐 깨지지 않는* 우아한 저하. (도메인 용어 아님 — 구현/운영 설정이라 CONTEXT.md 글로서리엔 넣지 않음. 본 절이 권위 출처.)

**새 결정**:

1. **KisClient 가변 in-flight gate**: 클라이언트 내부에 크기 가변 동시성 gate(lock+condition+mutable limit) 추가. `get()`의 페이스+HTTP 구간을 gate로 감싸 동시 in-flight를 최대 K로 제한, 응답(성공/에러) 시 해제. `set_limit(k)`로 라이브 변경 가능(이후 획득부터 적용, 진행 중 요청은 자연 배수). **K≥1 항상 강제 — 무제한/비활성 모드 없음(gate 항상 활성)**, 잘못된 값(≤0·비정수)은 silent clamp 없이 명시적 거부(기존 클라이언트 정보성 에러 원칙과 정합). 기본 K=2 잠금, 안정 최대 K는 라이브 사정(후속·비차단).
2. **취소-aware 획득 + 단일 채널 불변식**: gate 획득은 bounded-wait 루프 + `raise_if_cancelled()` — 협력적 중지 단일 채널을 유지(긴 대기 중에도 중지 반응). 핸드오프가 회귀 위험으로 명시한 그 불변식. 캡+재시도 후에도 실패 시 **최종 동작은 종전 그대로 `DataSourceError`**(새 auto-block 없음, 실에러 은폐 금지).
3. **기본값 K=2, 값은 라이브로 사정**: ADR이 검증한 유일한 안정점이 1~2병렬. 기본 2. **메커니즘은 TDD로 고정**하고, 안정 최대 K는 정착된 검증 패턴(throwaway 하니스로 전체시장 다필터 라이브)으로 별도 사정해 기본값 조정.
4. **설정은 UI 모달**(env 아님 — env var 대안을 사용자가 명시 기각): 화면 헤더 `headerActions`에 설정 버튼 → 별도 모달(기존 `NodeInfoModal` 패턴 준용). K 수치 필드(기본 2) + **정적 경고 문구**("병렬을 많이 요청해도 API에서 막힐 수 있음") — **하드 실행-전 제약 없음**. FE↔BE는 기존 `/api/*`.
5. **런타임 적용**: 설정 PUT → 공유 KisClient `set_limit(k)` 즉시 반영(재기동·per-run 배관 불필요).
6. **영속**: 작은 단일 JSON(예: `.cache/settings.json`)에 저장, 시작 시 로드(없으면 기본 2), 모달 저장 시 기록. 최소 settings 모듈 신규.
7. **설정 시스템 범위 = 최소 범용**: key→value 설정 저장소 + GET/PUT, 지금은 필드 1개(동시 in-flight K)만. 필드 추가가 사소하도록 형태만 일반화(프레임워크 아님). 차기 후보: 본 핸드오프 잔여 한계 #2/#3(market_cap 캐시 정책 등).

**거부한 대안**: ① `_MAX_WORKERS` 하향 — 저렴하나 비-KIS 저렴 sibling 노드(순수계산 Filter/Score)까지 직렬화하고 KIS 제약을 파이프라인 스케줄러에 결합. ② env var(`KIS_DATA_MAX_INFLIGHT`) — 기존 `KIS_DATA_*`/`max_per_sec` 패턴과 동형이라 최저 마찰이나, 1인 시각 도구라 헤더 모달이 명시적 사용자 제어에 더 맞다고 사용자가 판단(명시 기각). ③ ExecutionContext per-run seam — KIS 한도는 계정-글로벌이라 런별 변동 유스케이스 부재 → 투기적 과설계(일반 seam 선호에도 불구, why=미래 변경비용 분산인데 분산할 미래 없음). ④ 적응형 백프레셔(OPSQ1002 시 동적 축소) — 1인 도구엔 과잉, retry+jitter가 이미 소프트 형태. ⑤ 메모리만(영속 없음) — 재기동마다 리셋, 모달 설정 UX 빈약. ⑥ 단일목적 엔드포인트만 — #2/#3가 차기 설정 후보라 최소 범용이 차후 churn↓. ⑦ 일반 설정 프레임워크(스키마·검증·그룹·마이그레이션) — 현 단계 과설계, CLAUDE.md 범위 규율 위배.

**교훈**: "재개정" 절 교훈(데이터소스 호출량 큰 노드는 라이브 비용을 설계 시 검증)의 동시성 판(版) — 데이터소스 *동시성*이 큰 노드 조합도 라이브 부하를 설계 시 검증한다. 단위 테스트는 fake DataSource라 in-flight 경합을 못 잡음 → 메커니즘은 TDD, 수치는 라이브 사정으로 분리.

## 추가 — 2026-05-18: transport(전송) 계층 transient 재시도 확장

**상태**: 위 "추가 — KIS 클라이언트 EGW00201 지수 backoff 재시도" + "개정(병렬 부하 검증)"의 재시도 대상을 **확장**한다(JSON `_RETRYABLE_MSG_CDS` 패밀리는 그대로 유효). "그 외 5xx·rt_cd!=0은 즉시 raise — 실에러 은폐 금지" 원칙을 *전송 계층*까지 정합되게 정밀화. 이슈: `.scratch/kis-transport-retry/issues/01-network-transient-not-retried.md`.

**근거**: `KisClient._request_with_retry`의 재시도는 KIS가 돌려준 JSON `msg_cd`만 검사 → `requests` 전송 예외(`ConnectTimeout`/`ReadTimeout`/`ConnectionError "Max retries exceeded"`)는 `_safe_json` 도달 전 던져져 `except Exception`에서 **재시도 0회로 즉시 `DataSourceError`**. 장시간 백테스트(수천 per-ticker idempotent GET)에서 단일 일시 네트워크 블립이 전체 백테스트를 abort. `install_default_timeout`(10s)은 정상(행 없음, 빠른 실패) — 빠진 건 그 일시 실패에 대한 재시도. **본 클라이언트 전 콜이 idempotent GET**(OHLCV/투자자/현재가)이라 전송 재시도가 안전(부작용 0) — 핵심 가능 근거.

**결정**:

1. **재시도 대상에 transport transient 추가**: `isinstance(e, (requests.exceptions.ConnectionError, requests.exceptions.Timeout)) and not isinstance(e, requests.exceptions.SSLError)`면 재시도. ConnectTimeout/ReadTimeout/conn reset/"Max retries exceeded"/DNS 일시 커버. `SSLError`(=ConnectionError 서브, 영구 TLS/인증 설정)·그 외 `RequestException`(InvalidURL/MissingSchema 등 영구·설정)은 **종전대로 즉시 `DataSourceError`**(설정·실에러 은폐 금지 원칙 유지).
2. **예산 통합**: JSON-transient와 동일 단일 예산 — 같은 `attempt`/`max_retries`(기본 5)/`_backoff`(base 0.5 ×2 cap 8 +jitter). 영구 장애는 예산 소진(≈수십 초) 후 abort(백테스트 무한행 금지, 일시 블립은 1~2회로 회복).
3. **불변식 보존**: 전송 backoff sleep 직전에도 `raise_if_cancelled()`(협력적 중지 단일 채널) — 긴 대기 중 중지 반응. in-flight gate 슬롯은 재시도·backoff 동안 유지(기존 JSON-retry와 동일, "추가 — 동시 in-flight 캡" 선례 수용).
4. **에러 정보성**: 소진 시 `DataSourceError`의 `cause`로 원 transport 예외 보존.

**거부한 대안**: ① 모든 `RequestException` 재시도 — InvalidURL/SSLError 등 영구 설정오류까지 5회 지연 후 실패, "그 외 즉시 raise" 위배·진짜 버그 은폐. ② `ConnectTimeout/ReadTimeout`만 — 보고된 에러가 generic `ConnectionError`("Max retries exceeded")로도 와 동일 버그 잔존. ③ 전송용 별도 재시도 예산 — 상태·복잡도↑, 현 필요 대비 과설계. ④ ADR 미작성 — ADR 0004가 retryable 패밀리·"그 외 즉시 raise"를 명시 소유 → transport만 코드에 두면 미래 독자 맥락 유실.

## 추가 — 2026-05-22: `get_market_cap` point-in-time 산출 (시가총액 범위 백테스트 look-ahead 수정)

**상태**: 본 ADR이 여러 곳에서 전제한 *"KIS `get_market_cap`은 현재 스냅샷만 제공(과거 시총 없음)"* 을 **대체(supersede)**한다 — `get_market_cap`은 이제 과거 시점 시총을 보유 primitive의 합성으로 *근사 산출*한다. `시가총액 규모`(.mst 분류)의 look-ahead 캐비엇("재개정" 결정 5)은 별개 메서드라 그대로 유효. KIS 단독·자격증명 분리·수정주가 등 본 ADR 나머지 전부 유효. 이슈: `.scratch/backtest-marketcap-lookahead/issues/01-marketcap-range-filter-backtest-lookahead.md`.

**근거 — 수용된 캐비엇이 거짓 correctness 주석을 낳았다**: `MarketCapRangeFilterNode`(`시가총액 범위`)는 `get_market_cap(reference_date=context.now())`를 올바르게 호출하지만 KIS 어댑터가 `reference_date`를 무시하고 현재 스냅샷(`inquire-price` `hts_avls`)을 반환 → 백테스트 전 시점이 *오늘 시총*으로 필터링(look-ahead, CONTEXT.md 1번 원칙 위반). 더하여 노드 내부에 "Look-ahead bias 방지 (ADR 0001)"라는 **사실과 반대인 주석**이 위반을 가렸다. 그릴링 결론: KIS가 과거 시총을 *직접* 못 줘도 — 보유한 수정주가 OHLCV와 마스터 발행주식수로 **합성 산출이 가능**하다(능력 갭이 아니라 미합성).

**새 결정**:

1. **`get_market_cap`은 point-in-time을 근사 산출한다**: 시가총액 = `수정종가(reference_date 이하 마지막 거래일) × 현재 발행주식수`.
2. **정확도 모델 (정직 문서화)**: KIS OHLCV는 수정주가(본 ADR 본문 결정)이므로 액면분할·무상증자는 가격 조정과 주식수 변화가 상쇄돼 *정확히* 복원된다. 잔차 오차는 유상증자·자사주 등 **비-분할 주식수 변동** 이력 종목에 한해 그 비율만큼 발생 — 어느 경우든 "현재 스냅샷"(전 종목이 가격 표류만큼 오류)보다 압도적으로 정확. 이 모델을 `get_market_cap`·`MarketCapRangeFilterNode` docstring에 명시하고 거짓 NOTE 주석은 제거한다.
3. **발행주식수는 `.mst` 종목 마스터에서** (KIS HTTP 0회) — 신규 `DataSource.get_listed_shares`. `get_market_cap_size`(cap_size)·`get_listing_dates`(listing_date)의 .mst 패턴과 동형. per-ticker `inquire-price`로 주식수를 받는 대안은 "재개정"이 폐기한 per-ticker 시총 호출의 반복이라 거부.
4. **종가는 `get_ohlcv` 경유** — `CachedDataSource`의 디스크 캐시 재활용(콜드 1회 외 빠름; implementation-plan의 `market_cap_range_filter` ~75s 콜드 한계도 부수 해소).
5. **합성 위치 = `DataSource` 베이스 Template Method**: `get_market_cap`을 ABC 구체 메서드로 두어 `self.get_ohlcv` + `self.get_listed_shares`를 호출. `CachedDataSource`는 override 없이 상속 → `self.get_ohlcv`가 캐시본이라 캐시 이득 자동, 구현 한 곳. `get_listing_dates` 선례와 동형.
6. **Live(`reference_date=None`)도 동일 경로로 통일** — 최근 거래일 수정종가 × 발행주식수. KIS `hts_avls` 스냅샷 경로(및 전용 `inquire-price` 코드)는 폐기. 두 값은 사실상 동일하고 모든 OHLCV 필터가 "마지막 종가" 방식이라 일관.

**거부한 대안**: ① 현재 스냅샷 유지 + 거짓 주석만 정직화 — 원(₩) 단위 정밀 시총은 구간 분류보다 look-ahead 편차가 커 "문서화하고 수용"이 부적절. ② 백테스트에서 `시가총액 범위` 차단(가드) — 과거 시총 합성이 실제 가능하므로 불필요한 기능 상실. ③ KIS 재무제표(대차대조표 자본금)로 분기별 발행주식수 역산 — ①보다 정확하나 분기 granularity + 우선주/액면가 근사 + KIS 신규 엔드포인트라 작업량 대비 이득 작음. ④ KRX/pykrx 외부 소스 재도입 — 본 ADR이 두 번 못 박은 anti-scraping 폐기를 역전(동일 신뢰성 취약성 복귀). (①~④는 사용자와 그릴링으로 합의해 "수정종가 × 현재 발행주식수" 채택.)

**교훈**: 데이터소스가 *직접* 못 주는 값도 보유 primitive(수정주가 OHLCV + 마스터 발행주식수)의 합성으로 산출될 수 있다 — "데이터소스 능력 갭"으로 수용·문서화하기 전에 합성 가능성을 점검한다.

## 추가 — 2026-05-25: investor endpoint를 FHPTJ04160001로 교체 + 백만원→원 단위 변환

**상태**: 본 ADR 본문 함의 *"`get_investor_net_buy`가 KIS `inquire-investor`로 동작하여 KRX 회원 인증 의존이 완전히 제거된다"* 의 endpoint 선택을 **대체(supersede)**한다 — `FHKST01010900 inquire-investor`에서 `FHPTJ04160001 investor-trade-by-stock-daily`로 교체. KIS 단독·자격증명 분리·KRX 회원 인증 의존 제거는 그대로 유효. 이슈: `.scratch/kis-investor-endpoint/issues/01-investor-endpoint-historical-fetch.md`.

**근거 — 기존 endpoint는 과거 시점 조회 불가, 단위 미통일**:

1. `FHKST01010900 inquire-investor`는 Request Query Parameter에 날짜가 없다. 스펙상 "tr_cont를 이용한 다음조회 불가 API"이며 라이브 호출 결과(005930, 2026-05-25) 호출 시점 기준 *최근 30영업일치(20260409~20260522)*만 반환. 따라서 backtest(과거 reference_time)에서 어댑터가 `start_s <= d <= end_s` string 비교로 필터링하면 *현재 시점* 범위뿐인 응답이 *과거* 윈도우와 매칭 0건 → 외국인/기관 필터를 쓰는 모든 backtest가 *항상 거래 0건*(라이브 가설 2번 백테스트로 실증; reference_time=2025-06-01 진단에서 KOSPI200·custom 005930 모두 0건 재현).
2. KIS 응답 단위는 *백만원*이다(FHPTJ04160001 스펙 "단위 : 금액(백만원) 수량(주)" 명시; FHKST01010900은 스펙에 단위 미기재이나 동일 종목 동일자 응답값과 라이브 비교로 백만원 일치 확인 — 005930 20260522 `frgn_ntby_tr_pbmn=-1007516`은 -1조 75억원으로만 현실적). 어댑터는 받은 숫자를 그대로 저장하고, `_InvestorNetBuyFilterParams.min_amount` description은 "(원)"이라 표기 → default 100억원 가정이 실제론 100억 *백만원*=1경원 임계가 되어 어떤 종목도 통과 못 함. min=0 진단에선 표면화 안 됐을 뿐 의도 파괴.

**새 결정**:

1. **`_INVESTOR_TR`/`_INVESTOR_PATH`를 `FHPTJ04160001`/`/uapi/domestic-stock/v1/quotations/investor-trade-by-stock-daily`로 교체.** 신 endpoint는 `FID_INPUT_DATE_1`(YYYYMMDD) 입력 — 입력일 기준 과거 30영업일치 일별 반환. backtest 과거 reference_time이 정상 동작. 신 endpoint 모의(mock) 미지원이나 본 ADR 본문 "Phase 1은 실전 데이터 키 전용" 결정과 정합하여 영향 없음.
2. **30일 초과 lookback은 `FID_INPUT_DATE_1` 페이지네이션** — OHLCV `cur_end` 페이지 패턴과 동형. 첫 호출은 `FID_INPUT_DATE_1 = end`, 응답 가장 오래된 일자 `earliest` 받으면 다음 호출은 `FID_INPUT_DATE_1 = earliest - 1영업일`(달력일 -1로 근사, KIS가 영업일 정렬해 줌). 응답 가장 오래된 일자 ≤ `start_s`이거나 응답 행 수 < 30이면 종료. 응답 키는 `output2`(일별 배열) + `output1`(헤더, 미사용). 라이브 검증으로 `FID_INPUT_DATE_1` 입력만으로 과거 페이지 도달 확인하여 `tr_cont` 헤더 메커니즘은 미사용(`KisClient.get` 시그니처 변경 회피).
3. **응답값을 백만원→원으로 변환** (× 1,000,000). 어댑터 출력 `foreign_net_buy`/`institution_net_buy` 컬럼은 원 단위로 통일 — 시가총액·거래대금 등 다른 도메인 값과 일관, 필터 default `min_amount=10_000_000_000`(100억원)도 의도대로 동작. 노드 description "(원)"은 그대로 유효.
4. **`CachedDataSource._investor_dir`을 `investor` → `investor_v2`로 bump** (.mst 스키마 v2→v3 bump 선례 동형). 옛 디렉토리(`backend/.cache/investor/`)에는 옛 endpoint 응답(백만원 단위 미변환 + 옛 fetched 범위 메타)이 잔존해, bump 없이는 동일 ticker 동일 범위 호출이 *cache hit으로 옛 데이터 반환* → 새 endpoint/단위 변환이 라이브에서 무효화됨(라이브 검증 중 case C/D `/pipeline/run` 0건 발견으로 root cause 확정). 옛 디렉토리는 자연 잔존 후 사용자가 수동 정리(자동 삭제는 안전 마진 외).

**거부한 대안**: ① 단일 호출 30일치만, 페이지네이션 보류 — backtest 기간이 30일을 넘으면 데이터 부족으로 종목이 조용히 false-negative 탈락이라 거부, MVP라도 backtest 정확성 우선. ② 백만원 단위 유지 + description "(백만원)" 재정의 — 다른 도메인(시총·거래대금) 원 단위와 비일관, 입력 직관 깨짐, 사용자도 명시 거부. ③ 옛 endpoint 유지하고 backtest에서 외국인 필터 차단 — KIS가 *직접 줄 수 있는* 데이터를 못 쓰게 막는 불필요한 기능 상실(2026-05-22 `get_market_cap` 합성 결정과 동일 정신, 능력 갭이 아니라 endpoint 미스매치). ④ 단위 변환 안 하고 default·docs를 일치 — *원 단위로 의도된* min_amount가 잘못된 임계로 누적되는 위험 잔존.

**교훈**: 외부 API endpoint를 처음 도입할 때 *Request 파라미터에 시점/날짜 입력이 없으면 과거 조회 불가*다 (시점 가변성의 명시적 입력이 없으면 endpoint는 호출 시점 기준이라 봐야 함). 어댑터 함수 시그니처(`start`, `end`)와 endpoint 능력의 미스매치는 단위 테스트(fake) 시점엔 못 잡고 *과거 reference_time으로 backtest해야* 비로소 드러나는 클래스 버그. → 신규 KIS endpoint 도입 시 (a) 스펙 시트의 Request Query Parameter에 시점 입력이 있는지 확인, (b) 어댑터 첫 라이브 검증을 *과거 일자*로 한 번 더 한다.

## 추가 — 2026-05-25: CachedDataSource 메타 합집합 정책 폐기, fetched_intervals 도입 (OHLCV 과거 fetch fix)

**상태**: 본 ADR 본문 *"`CachedDataSource`(parquet)로 웜 실행은 빠르다"* 의 캐시 동작 모델을 **정밀화**한다 — 캐시 메타는 *호출 단위 interval list*로 저장. KIS OHLCV endpoint(FHKST03010100)와 `_fetch_ohlcv_paged` 페이지네이션 코드는 *라이브 검증 결과 의도된 동작 확정*으로 수정 없음. 이슈: `.scratch/kis-ohlcv-fetch/issues/01-historical-ohlcv-cache-poisoning.md` (예정).

**근거 — endpoint·페이지네이션 정상, 메타 합집합이 단일 root cause**:

1. **KIS endpoint 라이브 5 case 검증** (ticker=005930, FHKST03010100): DATE_2 기준 backward 최대 100영업일치를 array 최신→과거 순으로 반환. range가 100영업일 미만이면 그 범위 내 모든 영업일만 반환 (C1 21영업일 range → 20 rows, C4 62영업일 range → 63 rows). DATE_1은 *과거 한계*만 강제. **코드의 backward 페이지네이션 의도는 정확** — `_fetch_ohlcv_paged`의 `cur_end = earliest - 1day` 진행과 `len(out2) < 100 or earliest <= start_s` 종료 조건이 endpoint 실제 동작과 정합. *< 100 = DATE_1까지 도달*이 항상 성립.
2. **Cache poisoning 라이브 재현**: 임시 cache_dir에서 호출 A(2017-08-21~2018-01-02, received 88 rows) → 호출 B(2024-08-01~2026-05-23, received 437 rows) 순차 실행 후 호출 C(2020-04-30~2020-06-15) → **0 rows 반환**. prod `.cache/ohlcv/005930.parquet`의 evidence(rows=448, 분포 {2017:87, 2018:1, 2019~2023:0, 2024:23, 2025:242, 2026:95}, 메타 [2017-08-21, 2026-05-22])와 정확히 일치. 가설 7·8b OOS(2020-2023) backtest 거래 0건, 진단 4의 RSI 통과 1~3/99의 단일 원인.
3. **`_write_meta`의 합집합 정책이 root cause**: 기존 `fs = min(existing, new); fe = max(existing, new)`로 *호출들의 fetched range를 합집합*해 단일 [start, end]로 박는다. 호출 A와 B 사이 *물리적 gap*(2018-2023)이 메타에는 *풀 커버*로 기록 → `_read_cache_slice`의 `meta["fetched_start"] <= start AND meta["fetched_end"] >= end` 조건이 *gap 슬라이스도 hit 판정* → 빈 parquet 슬라이스를 영구 반환. fake DataSource 테스트는 cache 미관여라 못 잡음(2026-05-25 investor 절 교훈 동형).

**새 결정**:

1. **메타 데이터 모델을 `fetched_intervals` interval list로 마이그레이션**: JSON 스키마 `{"fetched_intervals": [{"start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}, ...]}` — 호출 단위 [start, end]를 정렬·중복없는 interval list로 보존. 기존 단일 `{fetched_start, fetched_end}` 스키마는 폐기.
2. **`_read_cache_slice` cache hit 판정**: 요청 [a, b]가 *어떤 단일 interval에 풀 포함*(`interval.start <= a AND interval.end >= b`)되면 hit. 그렇지 않으면 miss → base 호출. **두 interval에 걸치는 요청도 miss** — 호출 단위 정합성 우선(다음 호출로 두 interval이 자연 병합되면 이후 hit). 단순·결정적.
3. **`_write_meta` 병합 정책**: 새 호출의 [start, end]를 list에 추가하되, *겹치거나 인접한*(end+1day == 차기 interval.start) interval은 *단일 interval로 병합* — 정상적인 연속 fetch는 자연 통합되어 결국 단일 interval에 수렴. gap이 있는 호출들은 분리 보존되어 *gap 슬라이스가 cache hit으로 잘못 빈 결과를 반환하는 일이 없다*.
4. **Cache 디렉토리 bump**: `.cache/ohlcv` → `.cache/ohlcv_v2` 디렉토리 변경(메타 스키마 변경, .mst v2→v3 + investor v1→v2 bump 선례 동형). 동일 시점에 `.cache/investor_v2` → `.cache/investor_v3`도 같은 스키마 마이그레이션(동일 cache 정책 공유, 동형 fix). 옛 디렉토리는 자연 잔존 후 수동 정리(자동 삭제는 안전 마진 외).
5. **페이지네이션 코드 무수정**: `_fetch_ohlcv_paged`·`_fetch_investor_paged`·`_fetch_index_ohlcv_paged` 종료 조건과 backward 진행 모두 endpoint 실제 동작과 정합 — 라이브 검증으로 확정. 본 절은 *cache 정책*만 변경.

**거부한 대안**:

① **단일 interval 유지 + 영업일 캘린더 비교** — 메타에 풀 range를 박고 cache hit 시 *영업일 캘린더와 actual rows 비교해 gap 검출*. 영업일 캘린더 자체가 `get_business_days` → `get_ohlcv`라 순환, 거래정지·상장 전 영업일은 *영구 gap*이라 매번 재fetch로 cache 무용 + base 비용 폭증.
② **단일 interval 유지, 합집합 폐기 (마지막 호출 range만 기록)** — 옛 호출 데이터가 메타에서 잊혀져 cache miss → 재fetch. parquet은 보존이지만 메타가 판정 권위라 활용 불가, cache 이득 손실.
③ **페이지네이션 종료 조건 강화 (`len < 100` 제거, `earliest <= start_s`만)** — 라이브 검증으로 *< 100 = DATE_1 도달*이 항상 성립함을 확정해 무의미. 진짜 transient 부분 응답(EGW00316 등)은 이미 backoff retry 패밀리(`_RETRYABLE_MSG_CDS`)로 처리.
④ **호출자 책임 위임 (Backtest 엔진이 전체 range 단일 호출로 사전 fetch)** — 어댑터 정합성 미해결, adhoc analysis·notebook 등 다른 호출 패턴에서 재발. 어댑터 자체가 호출 패턴에 견고해야 단일 데이터 진입점 원칙 유지.

**교훈**: 캐시 메타가 *호출의 합집합*이면 *호출들 사이의 gap*이 *cache hit 빈 슬라이스*로 변질된다 — 합집합은 정보 손실 연산이고, fetched range는 *호출 단위 단순 추적*이 아니라 *어떤 [start, end]에 실제 데이터가 있는지 권위 출처*다. 메타를 *호출 단위 interval list*로 두면 호출의 자연 경계가 보존되고 정상 연속 fetch는 자연 병합된다. 능력 갭이 아니라 *메타 정책의 단일 root cause*. (2026-05-25 investor 절 교훈 "단위 테스트는 cache 미관여라 못 잡음 → *과거 reference_time*으로 라이브 검증"의 cache 동작 판(版) — fake 테스트는 cache hit 판정과 무관해 메타 정책 결함을 못 잡고, *prod cache evidence + 임시 cache로 호출 시퀀스 재현*만이 root cause를 노출.)

## 추가 — 2026-06-04: 업종 분류·업종지수 데이터 (.mst 중분류 폴백 + get_index_ohlcv 재사용)

**상태**: 본 ADR "KIS 단독·.mst 내장 필드" 원칙을 **업종**으로 확장한다(시총규모·상장일·상장주수 절들과 동형). 섹터 추세 필터(⑤, 설계문서 §3.2)가 종목→업종지수 매핑에 쓴다. 이슈: `.scratch/jeonhwang-sector/issues/01-sector-trend-filter.md`.

**결정**:

1. **종목→업종 = .mst 지수업종 분류**. KIS `.mst` part2에 지수업종 대[4:8]/중[8:12]/소[12:16] 분류 코드가 내장(probe 실측 `.scratch/sector-industry`). 종목 업종 = **중분류≠"0000" ? 중분류 : 대분류**(제조업 종목은 중분류가 세부 업종 — 전기전자 0013·화학 0008·철강 0011·운수장비 0015; 비제조는 대분류 — 금융 0021·전기가스 0017, 중분류 0000). 둘 다 0000이면 ""(미분류 → 섹터 필터 보수적 탈락). `MasterRow.industry_code` + `get_industry(tickers)`(HTTP 0회), 캐시 v5→v6 bump.
2. **업종지수 OHLCV = get_index_ohlcv 재사용**. 실측 업종 코드가 **KRX 업종지수 코드와 동일 체계**라(0013 전기전자 등) 기존 `get_index_ohlcv`(이미 `FID_COND_MRKT_DIV_CODE="U"` 업종)에 업종 코드를 넣으면 바로 그 업종지수 일봉을 받는다 — **데이터소스 코드 변경 0**.
3. **1차 KOSPI 단독**. KOSDAQ part2 업종 오프셋은 미검증이라 `_parse_industry`가 KOSDAQ는 ""(설계문서 "코스피 단독 1차"와 정합). KOSDAQ 업종은 후속 슬라이스(probe 오프셋 확인 후).

**거부한 대안**: ① KIS 업종 분류 *API* 별도 호출 — `.mst`에 이미 내장돼 HTTP 불필요(시총규모·상장일과 동일 정신, 능력 갭 아님). ② 대분류만 — 제조업(0027)이 전기전자+화학+철강을 한 덩어리로 묶어 "어느 섹터가 주도인가"를 못 가린다(섹터 쏠림 의미 약화). ③ 업종코드↔업종명 매핑 선구축 — 계산(④⑤)은 코드만 쓰므로 불요, 표시·알림용은 후속.

**검증**: `.mst` 업종 오프셋은 공개 URL(인증 불필요) probe로 KOSPI 실측 — KRX 업종지수 코드와 일치 확인. 실제 업종지수 OHLCV 응답(업종 코드로 호출)은 라이브(KIS 인증) tdd 중 확인 예정.

## 추가 — 2026-08-18: 캐시의 *확정 경계* — 미확정(오늘) 봉 영속 금지 + 영업일 캐시 범위를 실확보분으로

**상태**: 본 ADR의 캐시 모델(*"영업일 데이터는 한 번 가져오면 변경되지 않으므로 영구 캐시"*)에서 **암묵 전제였던 "가져온 데이터는 이미 확정본"** 을 명시 규칙으로 승격한다. 감사 `.scratch/feature-audit/autotrade-fitness.md` §3-3·§4-4(P0 #4·#5).

**근거 — 시간축이 만든 두 번째 cache poisoning 계열**:

1. **미완성 일봉의 영구 캐시**: `CachedDataSource`에 today 가드가 없어, 장중 실행 한 번이 그 순간의 미완성 일봉을 `ohlcv_v2/<ticker>.parquet`에 **영구 저장**했다. 이후 그 종목·그 날짜의 종가·거래량은 영원히 장중 스냅샷이며, 자동매매 손절/사이징뿐 아니라 **이후 모든 백테스트가 그 값을 쓴다**. prod evidence(2026-08-18 감사 시점): `ohlcv_v2` 3종목(073240·161890·475150)과 `index_ohlcv_v2/0001`이 같은 날 13:0x에 기록돼 그날 봉을 13시 스냅샷으로 굳히고 있었다.
2. **영업일 캐시의 범위/내용 불일치**: `_write_bdays_cache(fstart, fend, days)`가 **요청한 `end`** 를 커버 범위로 적었다. 실확보분은 그보다 짧을 수 있어, 확보하지 못한 구간이 이후 *cache hit 빈 목록*으로 굳는다. prod evidence: `.cache/kis_business_days.json` = `end 2026-10-04` / 실제 마지막 날 `2026-08-18` — **2026-08-19~10-04의 모든 날이 "영업일 아님"** 으로 답해져 EOD 스케줄러가 통째로 무동작할 상태였다(감사 §3-3 예측의 실물 확인).

**새 결정**:

1. **확정 경계 = 18:00 KST** (`data_sources/settle.py:last_settled_date`). KRX 정규장은 15:30 마감이지만 시간외 종가매매(15:40~16:00)·시간외 단일가(16:00~18:00)가 이어지고 일별 시세의 누적거래량은 시간외 체결을 포함해 늘어난다 — 이 도구는 거래대금·유동성을 필터로 쓰므로 "가격만 확정"으로는 부족. 경계를 늦게 잡는 비용은 *재fetch 1회*, 이르게 잡는 비용은 *영구 오염*이라 비대칭이므로 늦은 쪽을 택한다. 자동매매 EOD(15:40)가 만든 봉은 캐시에 남지 않고, 그날 18:00 이후 첫 호출이 확정본을 캐시한다.
2. **미확정 구간은 디스크 무접촉**: parquet에서 경계 이후 행을 제거하고, `fetched_intervals`의 `end`도 경계로 자른다. 요청 전 구간이 미확정이면 parquet도 메타도 만들지 않는다. **메모리 반환값은 그대로**(호출자는 오늘 봉을 본다) — 막는 것은 *영속*뿐.
3. **미확정 꼬리만 증분 fetch**: 확정 구간이 이미 캐시돼 있으면 캐시에서 읽고 `[경계+1, end]`만 base에 묻는다. 미확정 하루 때문에 전 구간을 다시 내려받는 퇴행(웜→콜드)을 막는 짝 장치.
4. **프로세스 메모리 캐시도 같은 경계**: `KisDataSource._ohlcv_cache`는 `end <= 경계`일 때만 저장·재사용한다. 이것이 없으면 오전 11시에 담긴 미완성 봉을 15:40 EOD가 같은 키 `(ticker, today, today)`로 그대로 읽는다 — 디스크만 막으면 새는 경로.
5. **영업일 캐시의 `end`는 실제 확보한 마지막 영업일**(`max(days)`). 하나도 확보 못 했으면 아예 기록하지 않는다(빈 커버 주장 금지). 그 결과 불변식 `end == max(days)`가 서고, 미확보 구간은 항상 캐시 뒤쪽 꼬리 하나뿐이므로 **꼬리만 증분 fetch**하면 된다(정책이 매 호출 전 범위 재fetch가 되지 않게 하는 짝 장치).
6. **bump는 영업일 캐시 파일에만**: `kis_business_days.json` → `kis_business_days_v2.json`. v1은 `end`의 *의미*가 달라(요청 범위) 재사용 불가이고 재구축 비용은 기준종목 1개 재fetch뿐이다. 반면 **`ohlcv_v2`/`investor_v3`/`index_ohlcv_v2` 디렉토리는 bump하지 않는다** — interval의 의미는 그대로이고 오염은 확인된 4개 파일 규모인데, bump는 900+ 종목 전량 콜드 재fetch를 강요한다(비례하지 않음). 오염 행은 그 날짜를 포함하는 다음 fetch의 `drop_duplicates(keep="last")`로 자연 교정되며, 즉시 지우려면 해당 `<ticker>.parquet`+`.meta.json`만 삭제하면 그 종목만 콜드가 된다. 옛 파일·디렉토리는 자연 잔존(수동 정리).

**거부한 대안**: ① **경계를 15:30(정규장 마감)으로** — 가격은 확정이나 누적거래량이 시간외로 더 늘어 유동성 필터가 흔들린다. ② **오늘 봉을 아예 반환하지 않기** — 자동매매 EOD가 당일 종가로 판정해야 하므로 데이터가 필요하다. 문제는 *사용*이 아니라 *영속*이다. ③ **캐시 디렉토리 전면 bump**(2026-05-25 선례 그대로) — 그때는 메타 *스키마·의미*가 바뀌어 옛 파일이 전부 오독 대상이었지만, 이번엔 의미가 그대로고 오염이 국소적이라 비용이 정당화되지 않는다. ④ **기동 시 자동 복구(오염 행 삭제)** — 사용자 실데이터를 도구가 조용히 덮어쓰는 쪽이 더 위험. 삭제 판단은 사용자에게 남긴다.

**교훈**: 2026-05-25의 교훈이 *"메타를 합집합하면 gap이 hit이 된다"* 였다면 이번은 **"캐시는 *확정된 것만* 담아야 한다 — 시간축에서도 gap이 생긴다"** 이다. 두 사고 모두 *"캐시가 실제로 아는 것"보다 넓은 커버를 주장*해서 났고(공간축=호출 사이 gap, 시간축=아직 오지 않은 종가), fake 기반 단위 테스트는 캐시 미관여라 둘 다 못 잡았다. 이번엔 *주입 가능한 시계*(`now_fn`)로 장중/장후를 결정적으로 재현해 유닛에서 고정했다 — 라이브 재현에 의존하지 않고 회귀를 막는 형태.
