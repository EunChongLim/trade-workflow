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
2. **KOSPI200은 도구의 primitive가 아니라 노드 레시피**다: `전체 시장`(`AllMarketSourceNode`, KOSPI = .mst group `S` ≈924) Source → 새 **`시가총액 상위 N` Filter**(`top_n` 기본 200). 백엔드 로직 없이 사용자가 노드 2개로 조합. 결과 컬럼(ticker/name)은 옛 `get_kospi200`과 동형.
3. **새 `시가총액 상위 N` Filter 계약**: 입력 종목의 `get_market_cap`을 조회해 시총 내림차순 정렬 후 상위 `top_n` 통과. 기존 `시가총액 범위` 필터와 동일 패턴 — **컬럼 미추가**(Filter invariant 준수), 시총 없는 종목 skip, 동점은 ticker 오름차순으로 결정적 절단.
4. **Look-ahead 캐비엇 (수용·문서화)**: KIS `get_market_cap`은 현재 스냅샷만 제공(과거 시총 없음 — 본 ADR 본문 함의에서 이미 확정). 따라서 Backtest 모드에서 `시가총액 상위 N`을 KOSPI200 대용으로 쓰면 과거 시점도 *오늘 시총*으로 순위를 매겨 look-ahead·생존편향이 발생한다. 이는 **노드가 look-ahead를 위반하도록 설계된 것이 아니라 데이터소스 능력 갭**이며, 본 ADR이 이미 수용한 `get_market_cap`/`시가총액 범위` 필터의 동일 한계와 일관된다(거부·경고 없이 수용). **Live 발굴은 정확**. 이 캐비엇은 노드 docstring과 본 절에 명시한다 — CONTEXT.md "Look-ahead 절대 원칙"은 노드 구현 규율을 말하며, 데이터소스가 과거 시총을 못 주는 것은 그 규율 위반이 아니라 명시된 한계로 처리한다.
5. **죽은 `is_kospi200` .mst 필드 제거**: 본 ADR이 "부정확(KOSPI 'S' 924 중 ~785에 값)"으로 문서화한 `MasterRow.is_kospi200`은 어떤 노드도 쓰지 않는다(옛 `get_kospi200`은 pykrx 사용). 알려진-오류 필드를 남기지 않도록 dataclass·파싱·`.mst` 캐시 JSON 스키마에서 제거한다(.mst 캐시 schema 1회 변경 → 다음 실행 시 재다운로드).

**거부한 대안**: ① pykrx 재시도/대기 — 동일 취약성 클래스라 근본 미해결(사용자도 거부). ② `KOSPI200SourceNode`를 내부적으로 전체시장+시총상위200으로 재구현한 deprecated 별칭 — "백엔드 로직 없이 노드로" 원칙과 배치되고 근사를 정확 KOSPI200처럼 숨겨 사용자 오해 유발. ③ 백테스트 모드에서 `시가총액 상위 N` 실행 거부 — 동일 한계의 기존 `시가총액 범위` 필터(거부 안 함)와 비일관이고 KOSPI200 백테스트 자체가 불가능해짐.
