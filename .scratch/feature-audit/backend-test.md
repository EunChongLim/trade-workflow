# 백엔드 전 기능 실행 테스트 (2026-08-19)

브랜치 `feat/product-level-upgrade` · 대상 = **노드 43개 + 라우트 전수 + 백테스트 엔진 + 자동매매 + 데이터 소스**.
단위 테스트 통과 여부가 아니라 **실제로 돌렸는가**를 기준으로 판정했다.

## 실행 환경 (안전 장치)

| 항목 | 방법 | 확인 |
|---|---|---|
| 원본 `backend/.cache` 무접촉 | 전체를 스크래치로 복사(`cp -r`)해서 사용, `SWING_TRADER_CACHE_DIR`로 뿌리 이동 | 검증 전후 9,961개 파일의 **경로·크기·mtime 전부 동일** (manifest diff 무차이) |
| KIS 데이터 실호출 0 | `KisDataSource(client=BlockingClient)` — HTTP 클라이언트가 호출 시 예외. 캐시 miss = 시끄러운 실패 | 노드 43개 / 라우트 100케이스 / WS·백테스트 42케이스 전부 **실호출 시도 0** |
| KIS 주문·잔고 0 | `KIS_TRADE_*`를 **빈 문자열**로 못 박아 `load_dotenv(override=False)`가 실 키를 되살리지 못하게 함. 자동매매는 `FakeTradeClient`만 | `app.state.trade_client is None` 단언으로 매 실행 전 확인 |
| 실테스트·실운영 미실행 | Trade 노드는 `mode=백테스트`만 실행. 실테스트는 **거부 경로만** 검증 | — |
| 저장소 소스 무수정 | 하네스는 전부 스크래치 | `git status` 에 backend 변경 0 |

> ⚠️ **1건 예외 (보고 대상)**: 라우트 하네스 **첫 시도**에서 `main.py`의 import 시점 `load_dotenv`가 `.env`의 `KIS_TRADE_*`를
> 되살려 `KisTradeClient`가 조립됐고, `GET /autotrade/paper-balance` · `GET /autotrade/recent-fills` 두 건이
> **KIS 모의투자(openapivts) 도메인에 읽기 전용 조회를 실제로 보냈다** (잔고 1건 반환: `005930 2주`).
> 주문·체결 API는 호출되지 않았고 계좌 상태 변경도 없다. 즉시 위 차단 장치를 넣고 재실행했으며 이후 실행에서는 0건이다.

하네스: `C:/Users/ecLim/AppData/Local/Temp/claude/C--Users-ecLim-Desktop-ToyProject-swing-trader/65d6324a-6183-4662-8171-af02541cde34/scratchpad/harness/{offline,api_base,test_nodes,test_api,test_ws_backtest,test_autotrade,test_datasource}.py`
데이터 창: **2024-01 ~ 2024-04** (캐시가 890+ 종목을 커버하는 구간), 기준 시점 `2024-03-29`.

---

## 요약

| 영역 | 통과 | 비고 |
|---|---|---|
| A. 노드 43개 (실행·계약·빈 입력) | **43 / 43** | 전부 실제로 파이프라인에서 돌았고 출력 컬럼 계약도 맞음 |
| A. 노드 43개 (데이터 없는 종목) | **21 / 43** | 22개 실패 — **원인은 노드가 아니라 `CachedDataSource` 결함 1개** (F-1) |
| B. API 라우트 | **99 / 100 케이스** | 실패 1건 (F-3) |
| B. WebSocket 3종 | **10 / 10 케이스** | 실행·진행률·취소·푸시·인증 거부 전부 동작 |
| C. 백테스트 엔진 | **32 / 32 케이스** | 창 봉인·슬리피지·지표 v3·월별·드로다운·벤치마크·diagnostics·우회 모두 실동작 확인 |
| D. 자동매매 (fake) | **27 / 27 케이스** | 발굴/발주 분리·멱등·만료·스펙 교체·중지·거부 전부 동작 |
| E. 데이터 소스 | **18 / 20 케이스** | 실패 2건 (F-1, F-2) |

## FAIL 목록

### F-1 (심각) — 빈 캐시 히트가 `ticker` 컬럼 없는 DataFrame을 돌려준다 → 노드 22개가 `KeyError`로 죽는다

`backend/src/swing_trader/data_sources/cached.py` `CachedDataSource._read_cache_slice`:

```python
if not path.exists():
    return pd.DataFrame()      # ← 컬럼이 하나도 없다
```

`DataSource.get_ohlcv`의 문서화된 계약은 `ticker,date,open,high,low,close,volume`이다.
같은 파일의 **지수용 쌍둥이** `_read_index_cache_slice`는 `pd.DataFrame(columns=_INDEX_OHLCV_COLUMNS)`로 올바르게 반환한다 — 종목용만 빠졌다.

**이 상태는 실제로 존재한다.** 사용자의 실 캐시 `backend/.cache/ohlcv_v2/`에 **parquet 없이 meta만 있는 종목이 11개** 있다
(`217590`, `279570`, `475560`, `480370`, `487570`, `J0113321F` 등). KIS가 빈 결과를 준 종목(상장 직후·거래정지·폐지)에 대해
`_merge_into_cache`가 "재호출 방지"로 메타만 쓰기 때문에 정상적으로 만들어지는 상태다.

재현 (실제 실행 결과):

```
custom_tickers_source(tickers=['999999']) → rsi_range_filter
NodeExecutionError: Node f (rsi_range_filter) failed: 'ticker'
```

요청 종목이 **전부** 이 상태일 때 터진다. 1종목 파이프라인(사용자가 특정 종목을 직접 넣는 흔한 경로)·
`liquidation_signal`처럼 종목별 1건씩 조회하는 경로가 정확히 그 조건이다.
혼합 배치는 정상 종목 프레임이 컬럼을 채워 주어 우연히 살아난다 — **조용히 숨는 결함**이다.

영향 노드 22개: `box_breakout_filter`, `volume_surge_filter`, `foreign_net_buy_filter`, `institution_net_buy_filter`,
`moving_average_aligned_filter`, `moving_average_slope_filter`, `n_day_high_filter`, `price_vs_ma_filter`,
`overheat_filter`, `market_cap_range_filter`, `trading_value_threshold_filter`, `rsi_range_filter`,
`golden_cross_filter`, `bollinger_breakout_filter`, `volume_score`, `momentum_score`, `relative_strength_score`,
`volatility_score`, `volatility_ratio_score`, `size_weight_score`, `demand_score`(문구는 다르나 같은 뿌리), `stock_detail_card`.

한 줄 수정으로 22개가 동시에 낫는다.

### F-2 (중간) — `CutoffDataSource`가 `get_index_ohlcv`를 구현하지 않아 지수 기반 노드 5개는 look-ahead 검증 자체가 불가능

`backend/src/swing_trader/data_sources/cutoff.py`는 `get_index_ohlcv`를 감싸지 않는다 → 베이스의 `NotImplementedError`가 그대로 올라온다.
그 결과 `market_trend_filter`(시황 게이트), `relative_strength_score`, `regime_weight_score`, `sector_trend_filter`,
`sector_momentum_filter` 다섯은 이 저장소가 look-ahead 회귀를 막으려고 만든 하네스로 **한 번도 검증된 적이 없다**.

이번 실행에서 지수 비의존 노드 16개는 전부 통과했다(전체 base 결과 == cutoff 결과). 나머지 5개는 **검증불가**다.
시황 게이트는 이 도구의 안전장치 중 가장 중요한 것(2022 OOS에서 −12%p 차이를 만든 그것)이라, 못 재는 자리가 하필 거기다.

### F-3 (사소) — `PATCH /auth/users/{user_id}`가 없는 사용자에 404가 아니라 `422 {"detail":"nope"}`

`api/accounts.py::patch_user`가 `UserNotFoundError`(= `AccountError` 하위)를 `except AccountError → 422`로 삼킨다.
detail이 예외 문자열(=사용자 id)뿐이라 화면에 이유가 안 나온다. 같은 파일의 `DELETE /auth/users/{id}`는 404를 제대로 준다.

### F-4 (사소, Windows 한정) — 워크스페이스 이름에 Windows 예약 장치명이 통과한다

`api/workspaces.py`의 `NAME_PATTERN = ^[a-zA-Z0-9_-]+$`가 `CON`/`PRN`/`AUX`/`NUL`/`COM1`…을 허용한다.
`PUT /workspaces/user/CON` → 스토어가 `CON.json.tmp`를 열려다 `OSError [WinError 233]` (하네스 프로세스가 그 자리에서 멈췄다).
1인 로컬 도구라 악용 시나리오는 아니지만, 500도 아닌 **행(hang)** 으로 끝나는 자리다.

---

## A. 노드 43개 — 개별 실행

레지스트리에서 뽑은 43개 전부에 대해 **최소 파이프라인**(`Source → (필요 시 점수 체인) → 대상 노드`)을 만들어
`Pipeline.run()`으로 실제 실행했다. 검사 축 5개:

- **실행**: 기본/최소 파라미터로 도는가 (실 캐시 데이터 12종목, 기준일 2024-03-29)
- **출력 계약**: 카테고리 계약(Filter=컬럼 보존·행 감소, Score=행 보존·점수 컬럼 추가 등) + 문서화된 산출 컬럼
- **빈 입력**: 0행 DataFrame을 넣어 죽지 않는가
- **데이터 없는 종목**: 캐시가 커버하지만 시세가 0행인 종목(위 F-1의 실제 상태)
- **reference_time**: 데이터 요청의 `end`가 기준 시점을 넘지 않는가(look-ahead 0) + 시점을 실제로 반영하는가

| # | 노드 type | 실행 | 출력 계약 | 빈 입력 | 데이터 없는 종목 | reference_time | 종합 | 근거 |
|---|---|---|---|---|---|---|---|---|
| 1 | `custom_tickers_source` | PASS | PASS | PASS | PASS | 시점 비의존 | **PASS** | rows=12 cols=['ticker', 'name'] |
| 2 | `all_market_source` | PASS | PASS | PASS | PASS | 시점 비의존 | **PASS** | rows=923 cols=['ticker', 'name'] |
| 3 | `watchlist_source` | PASS | PASS | PASS | PASS | 해당없음 | **PASS** | rows=1 cols=['ticker', 'name', 'register_date'] |
| 4 | `positions_source` | PASS | PASS | PASS | PASS | 해당없음 | **PASS** | rows=1 cols=['ticker', 'qty', 'avg_price', 'days_held'] |
| 5 | `box_breakout_filter` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=0 cols=[] / 무데이터: ERROR KeyError: 'ticker' |
| 6 | `volume_surge_filter` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=0 cols=[] / 무데이터: ERROR KeyError: 'ticker' |
| 7 | `foreign_net_buy_filter` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=11 cols=['ticker', 'name'] / 무데이터: ERROR KeyError: 'ticker' |
| 8 | `institution_net_buy_filter` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=1 cols=['ticker', 'name'] / 무데이터: ERROR KeyError: 'ticker' |
| 9 | `moving_average_aligned_filter` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=8 cols=['ticker', 'name'] / 무데이터: ERROR KeyError: 'ticker' |
| 10 | `moving_average_slope_filter` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=12 cols=['ticker', 'name'] / 무데이터: ERROR KeyError: 'ticker' |
| 11 | `n_day_high_filter` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=12 cols=['ticker', 'name'] / 무데이터: ERROR KeyError: 'ticker' |
| 12 | `price_vs_ma_filter` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=5 cols=['ticker', 'name'] / 무데이터: ERROR KeyError: 'ticker' |
| 13 | `overheat_filter` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=11 cols=['ticker', 'name'] / 무데이터: ERROR KeyError: 'ticker' |
| 14 | `market_cap_range_filter` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=12 cols=['ticker', 'name'] / 무데이터: ERROR KeyError: 'ticker' |
| 15 | `market_cap_size_filter` | PASS | PASS | PASS | PASS | 시점 비의존 | **PASS** | rows=12 cols=['ticker', 'name'] |
| 16 | `market_trend_filter` | PASS | PASS | PASS | PASS | PASS | **PASS** | rows=12 cols=['ticker', 'name'] |
| 17 | `sector_momentum_filter` | PASS | PASS | PASS | PASS | PASS | **PASS** | rows=11 cols=['ticker', 'name'] |
| 18 | `sector_trend_filter` | PASS | PASS | PASS | PASS | PASS | **PASS** | rows=10 cols=['ticker', 'name'] |
| 19 | `volume_score` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=12 cols=['ticker', 'name', 'score_volume'] / 무데이터: ERROR KeyError: 'ticker' |
| 20 | `momentum_score` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=12 cols=['ticker', 'name', 'score_momentum'] / 무데이터: ERROR KeyError: 'ticker' |
| 21 | `relative_strength_score` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=12 cols=['ticker', 'name', 'score_rel_strength'] / 무데이터: ERROR KeyError: 'ticker' |
| 22 | `volatility_score` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=12 cols=['ticker', 'name', 'score_volatility'] / 무데이터: ERROR KeyError: 'ticker' |
| 23 | `volatility_ratio_score` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=12 cols=['ticker', 'name', 'score_volatility_ratio'] / 무데이터: ERROR KeyError: 'ticker' |
| 24 | `size_weight_score` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=12 cols=['ticker', 'name', 'weight_size'] / 무데이터: ERROR KeyError: 'ticker' |
| 25 | `regime_weight_score` | PASS | PASS | PASS | PASS | PASS | **PASS** | rows=12 cols=['ticker', 'name', 'weight_regime'] |
| 26 | `demand_score` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=12 cols=['ticker', 'name', 'score_demand'] / 무데이터: ERROR NodeContractError: Node demand_score contract violated |
| 27 | `total_score` | PASS | PASS | PASS | PASS | PASS | **PASS** | rows=12 cols=['ticker', 'name', 'score_volume', 'score_momen |
| 28 | `issue_score` | PASS | PASS | PASS | PASS | 시점 비의존 | **PASS** | rows=12 cols=['ticker', 'name', 'score_issue'] |
| 29 | `score_threshold_filter` | PASS | PASS | PASS | PASS | PASS | **PASS** | rows=12 cols=['ticker', 'name', 'score_volume', 'score_momen |
| 30 | `trading_value_threshold_filter` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=12 cols=['ticker', 'name'] / 무데이터: ERROR KeyError: 'ticker' |
| 31 | `rsi_range_filter` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=12 cols=['ticker', 'name'] / 무데이터: ERROR KeyError: 'ticker' |
| 32 | `golden_cross_filter` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=12 cols=['ticker', 'name'] / 무데이터: ERROR KeyError: 'ticker' |
| 33 | `bollinger_breakout_filter` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=5 cols=['ticker', 'name'] / 무데이터: ERROR KeyError: 'ticker' |
| 34 | `listed_period_filter` | PASS | PASS | PASS | PASS | 시점 비의존 | **PASS** | rows=12 cols=['ticker', 'name'] |
| 35 | `set_combine` | PASS | PASS | PASS | PASS | 시점 비의존 | **PASS** | rows=4 cols=['ticker', 'name'] |
| 36 | `result_list` | PASS | PASS | PASS | PASS | 시점 비의존 | **PASS** | rows=12 cols=['ticker', 'name'] |
| 37 | `excel_download` | PASS | PASS | PASS | PASS | 시점 비의존 | **PASS** | rows=12 cols=['ticker', 'name'] |
| 38 | `candle_chart` | PASS | PASS | PASS | PASS | PASS | **PASS** | rows=12 cols=['ticker', 'name', 'ohlcv'] |
| 39 | `stock_detail_card` | PASS | PASS | PASS | FAIL | PASS | **FAIL** | rows=12 cols=['ticker', 'name', 'card'] / 무데이터: ERROR KeyError: 'ticker' |
| 40 | `telegram_notify` | PASS | PASS | PASS | PASS | 시점 비의존 | **PASS** | rows=12 cols=['ticker', 'name'] |
| 41 | `discovery_persist` | PASS | PASS | PASS | PASS | 시점 비의존 | **PASS** | rows=12 cols=['ticker', 'name'] |
| 42 | `liquidation_signal` | PASS | PASS | PASS | PASS | PASS | **PASS** | rows=4 cols=['ticker', 'qty', 'avg_price', 'days_held', 'exi |
| 43 | `trade` | PASS | PASS | PASS | PASS | 시점 비의존 | **PASS** | rows=23 cols=['ticker', 'name', 'entry_date', 'entry_price', |

<!-- fail=22 -->

**43개 전부 실행에 성공했고 출력 계약도 전부 맞았다.** 빈 입력에서 죽는 노드도 0개다.
`reference_time`은 계측한 모든 데이터 요청에서 `end ≤ 기준시점`이었다 — **look-ahead 유출 0건**.
종합 FAIL 22건은 전부 "데이터 없는 종목" 축 하나이고, 원인은 F-1 한 개다.

주의할 부분:
- `trade`(메타)는 `mode=백테스트`로만 실행했다. `실테스트`·`실운영`은 **거부 경로만** 검증(B절).
- `telegram_notify`는 `httpx.post`를 가짜로 바꿔 전송 5건을 확인했다(외부 전송 0).
- `excel_download`·`discovery_persist`는 스크래치 사용자 루트로 강제해 실제 파일·SQLite를 만들었다.
- `issue_score`는 DART·Claude를 fake 어댑터로 대체(실 호출 0).
- `all_market_source`는 실 마스터에서 **923종목**을 반환했다.

## B. API 라우트 전수

런타임 `app.routes` 순회 결과 **52개**(FastAPI 문서 4 + SPA catch-all + `/health` GET/HEAD 포함).
그중 애플리케이션 라우트 전부를 정상 경로 + 에러 경로 + 인가(소유자 vs 멤버)로 찔렀다. **100케이스 중 99 PASS**.

| 라우트 | 검증한 케이스 | 결과 |
|---|---|---|
| `GET /health` | 정상 → PASS | PASS |
| `HEAD /health` | 정상 → PASS | PASS |
| `GET /auth/state` | 미인증 공개 → PASS | PASS |
| `GATE` | 미인증 401 → PASS | PASS |
| `POST /auth/bootstrap` | 최초 소유자 201 → PASS<br>재실행 409 → PASS<br>필드누락 422 → PASS | PASS |
| `GET /auth/me` | 정상 → PASS | PASS |
| `POST /auth/users` | 소유자 201 → PASS<br>중복 409 → PASS<br>약한 비번 422 → PASS<br>멤버 403 → PASS | PASS |
| `GET /auth/users` | 소유자 목록 → PASS<br>멤버 403 → PASS | PASS |
| `POST /auth/login` | 정상 → PASS<br>비번틀림 401 → PASS<br>비활성 계정 401 → PASS | PASS |
| `GET /autotrade/status` | 멤버 403 → PASS<br>정상 → PASS<br>활성 상태 → PASS | PASS |
| `GET /autotrade/active-spec` | 멤버 403 → PASS<br>미설정 null → PASS<br>활성 후 반환 → PASS | PASS |
| `PUT /autotrade/active-spec` | 멤버 403 → PASS<br>가드①실테스트 노드 없음 422 → PASS<br>가드②우회 노드 422 → PASS<br>가드③미실행 역할배선 422 → PASS<br>가드④청산 규칙 없음 422 → PASS<br>정상 활성화 → PASS | PASS |
| `DELETE /autotrade/active-spec` | 멤버 403 → PASS<br>해제 → PASS | PASS |
| `GET /autotrade/recent-orders` | 멤버 403 → PASS<br>정상 → PASS | PASS |
| `GET /autotrade/recent-fills` | 멤버 403 → PASS<br>KIS 미연결 → PASS | PASS |
| `GET /autotrade/paper-balance` | 멤버 403 → PASS<br>KIS 미연결 → PASS | PASS |
| `POST /settings/autotrade-notify/test` | 멤버 403 → PASS<br>토큰없음 ok=False → PASS<br>토큰있음 전송 → PASS<br>chat_id 없음 no_chat_id → PASS | PASS |
| `POST /chat/claude-auth/token` | 멤버 403 → PASS | PASS |
| `DELETE /chat/claude-auth/token` | 멤버 403 → PASS | PASS |
| `POST /chat/claude-auth/open-login` | 멤버 403 → PASS | PASS |
| `DELETE /auth/users/{id}` | 멤버 403 → PASS<br>마지막 소유자 409 → PASS<br>정상 204 → PASS<br>없음 404 → PASS | PASS |
| `PATCH /auth/users/{id}` | 멤버 403 → PASS<br>비활성화 → PASS<br>없음 404 → **FAIL** | **FAIL** |
| `CSRF` | 나쁜 Origin 403 → PASS | PASS |
| `GET /nodes` | 43개 반환 → PASS | PASS |
| `POST /pipeline/run` | 정상 → PASS<br>멤버 백테스트 허용 → PASS<br>미등록 타입 400 → PASS<br>source 우회 422 → PASS<br>스키마 위반 422 → PASS<br>멤버 실테스트 403 → PASS<br>소유자 실운영 차단 → PASS | PASS |
| `POST /pipeline/cache-coverage` | 정상 → PASS<br>기간없음 checkable=False → PASS | PASS |
| `GET /settings` | 소유자 → PASS<br>멤버(거래평면 미노출) → PASS | PASS |
| `PUT /settings` | 소유자 max_inflight → PASS<br>멤버 max_inflight 403 → PASS<br>멤버 개인키 허용 → PASS<br>잘못된 값 422 → PASS<br>타임아웃 하한 422 → PASS<br>소유자 알림 chat_id → PASS<br>멤버 알림 chat_id 403 → PASS | PASS |
| `PUT /workspaces/{ns}/{name}` | 정상 → PASS<br>잘못된 ns 422 → PASS<br>경로이탈 이름 거부 '..' → PASS<br>경로이탈 이름 거부 'a/b' → PASS<br>경로이탈 이름 거부 'a.b' → PASS<br>경로이탈 이름 거부 'a%20b' → PASS | PASS |
| `GET /workspaces/{ns}/{name}` | 정상 → PASS<br>없음 404 → PASS<br>남의 것 404 → PASS | PASS |
| `GET /workspaces` | 목록 → PASS<br>사용자 격리(멤버 0건) → PASS | PASS |
| `GET /draft` | 없을 때 404 → PASS<br>저장 후 200 → PASS | PASS |
| `PUT /draft` | 정상 → PASS | PASS |
| `DELETE /workspaces/{ns}/{name}` | 정상 204 → PASS<br>없음 404 → PASS | PASS |
| `GET /run-history` | 정상 → PASS | PASS |
| `GET /run-history/{id}` | 없음 404 → PASS | PASS |
| `GET /chat/history` | 정상 → PASS | PASS |
| `GET /chat/conversations` | 정상 → PASS | PASS |
| `POST /chat/conversations` | 정상 → PASS<br>잘못된 캔버스키 4xx → PASS | PASS |
| `POST /chat/conversations/select` | 없는 대화 4xx → PASS | PASS |
| `DELETE /chat/conversations/{id}` | 없음 4xx → PASS | PASS |
| `POST /chat/reset` | 정상 → PASS | PASS |
| `POST /chat/restore-snapshot` | 스냅샷 없음 4xx → PASS | PASS |
| `GET /chat/claude-auth/status` | 정상 → PASS | PASS |
| `POST /auth/logout` | 정상 → PASS<br>후속 401 → PASS | PASS |

### 인가 (핵심)

- **미인증**: 화이트리스트 4개(`/health`, `/auth/state`, `/auth/bootstrap`, `/auth/login`) 외 전부 401. WS 3종도 핸드셰이크 거부. ✅
- **멤버 → 소유자 전용**: `/auth/users` 계열 5개, `/autotrade/*` 7개, `/settings/autotrade-notify/test`, `/chat/claude-auth/{token,open-login}` 3개 — **전부 403**. ✅
- **거래 평면**: 멤버가 `mode=실테스트` 스펙을 `POST /pipeline/run` → **403, 실행 전 거부**(데이터 소스 호출·이력 기록 0). ✅
- **`실운영`은 소유자도 차단**: ADR 0006 하드가드가 노드 안에서 `NodeContractError`. ✅
- **CSRF**: `Origin: http://evil.example` 로 상태 변경 요청 → 403 `bad_origin`. ✅
- **사용자 격리**: 소유자가 만든 워크스페이스를 멤버가 `GET` → 404, 목록 0건. 남의 run-history → 404. ✅
- **거래 평면 설정 숨김**: 멤버의 `GET /settings`는 `autotrade_notify: null`, `max_inflight_editable: false`. ✅

### 최근 추가된 것들

- `POST /settings/autotrade-notify/test` — 토큰 없음 `no_token` / 토큰 있음 실제 전송(가짜 httpx로 1건 확인) / chat_id 없음 `no_chat_id` 3분기 전부 동작. 소유자 전용. ✅
- `/auth/users` 계열 — 생성(201)·중복(409)·약한 자격(422)·목록·비활성화(로그인 401 확인)·삭제(204)·마지막 소유자 삭제 거부(409) 동작. **PATCH의 404만 F-3**. ✅/⚠️
- `/autotrade/*` — 아래 D절.

## WebSocket 3종

| WS | 검증 | 결과 |
|---|---|---|
| `/ws/pipeline/run` | 백테스트 스펙 실행 → `started`/`node_progress`(39건)/`finished`/`done`, 거래 30건 | PASS |
| `/ws/pipeline/run` | 캔버스 키(`workspace`) 바인딩 → RunHistory에 1건, 다른 캔버스 0건 | PASS |
| `/ws/pipeline/run` | **취소** — 2022-01~2024-12 interval=1(수십 초 규모) 실행을 `node_progress` 8건 뒤 `cancel` → **`cancelled` 즉시(<0.1s)**, `done` 없음 | PASS |
| `/ws/pipeline/run` | 잘못된 spec → `fatal` 후 close | PASS |
| `/ws/workspaces` | `?prefix=user` 구독 중 PUT → `workspace_upserted` 푸시, DELETE → `workspace_deleted` 푸시 | PASS |
| `/ws/workspaces` | `?prefix=bogus` → 1008 close | PASS |
| `/ws/chat` | 연결 + 턴 밖 `cancel`·빈 텍스트 무시(끊기지 않음) | PASS |
| `/ws/*` | 미인증 3종 전부 핸드셰이크 거부 | PASS |

> `/ws/chat`은 **LLM 턴을 돌리지 않았다**(Claude 실호출 회피). 프로토콜 골격·인증·이물 처리까지가 이번 범위이고,
> 실제 턴 스트리밍은 **검증불가**로 남긴다.

## C. 백테스트 엔진 실동작

12종목 / 2024-01-15 ~ 2024-03-15 / `max_positions=3` / interval=3 기준으로 여러 조합을 완주시켰다.

| 항목 | 결과 | 근거 |
|---|---|---|
| 기본 조합 완주 | PASS | 거래 30건, 컬럼 `ticker,name,entry_date,entry_price,exit_date,exit_price,hold_days,return_pct,exit_reason,shares,invested,pnl,capital_curve,equity_curve,metrics,diagnostics,daily_node_counts` |
| **창 봉인** (`end_date` 밖 거래 0) | PASS | 진입일 min=2024-01-16 / max=2024-03-15, 청산일 max=2024-03-15 — **창 밖 0건** |
| 창 끝 강제청산 | PASS | `exit_reason`에 `end_of_data` 존재 (분포: take_profit 19 / stop_loss 9 / end_of_data 2) |
| **슬리피지 전 경로** | PASS | 0.0 → 0.01 로 평균 수익률 **+1.43% → +0.30%**, 같은 거래의 진입가는 전부 상승(매수 ×(1+s)) |
| entry_rule 3종 | PASS | `next_day_open` 30건 / `next_day_close` 25건 / `limit_price(-2%)` 23건 — 전부 완주하고 결과가 다름 |
| entry_rule 검증 | PASS | `limit_price` + `entry_limit_pct` 없음 → 400 |
| 청산 규칙 0개 / `end<start` / `max_positions` 없음 | PASS | 전부 400 거부 |
| `compounding=False`, `initial_capital=None` | PASS | 완주 |
| **지표 v3** | PASS | `metrics_version=3`, 33개 키(cagr·sharpe·sortino·calmar·profit_factor·exposure·trade_edge_ratio·equity_basis·realized/capital_max_drawdown 등) |
| **월별표** | PASS | `monthly_returns={'2024': {'01': 0.076, '02': 0.112, '03': -0.040, ...}}` |
| **드로다운표** | PASS | `drawdown_events` 5건 + `max_drawdown=-4.11%` = `capital_max_drawdown` |
| **벤치마크** | PASS | `benchmark_return=5.58%`, `benchmark_cagr`, `benchmark_max_drawdown`, `benchmark_monthly_returns`, `beta=0.908`, `alpha=0.563` |
| 벤치마크 끄기 | PASS | `benchmark_ticker=null` → 완주하고 `benchmark_*` 키 없음 |
| **diagnostics** | PASS | `exit_breakdown`·`payoff`(payoff_ratio 1.087)·`quarter_breakdown`·`funnel`(discover 168 / timing 283 / slot_blocked 17 / entry 30) — metrics와 분리된 컬럼 |
| 자산곡선 | PASS | `capital_curve` 42점 · `equity_curve` 42점 |
| RunHistory 요약 반영 | PASS | `summary.metrics_version=3`, total_return·cagr·excess_cagr·max_drawdown·sharpe·win_rate·trade_count |
| **우회(bypass) pass-through** | PASS | `rsi_range_filter(min=60,max=70)`을 우회 → 12행 그대로 통과 / 해제 → 2행. 데이터 소스 호출 없음 |
| **취소** | PASS | 위 WS 절 |

## D. 자동매매 — **fake trade client 전용** (실 KIS 주문 0)

`FakeTradeClient`(주문·잔고·체결 전부 로컬)로 발굴 잡(`run_eod`/`eod_tick`)과 발주 잡(`run_execution`)을 직접 돌렸다.

| 항목 | 결과 | 근거 |
|---|---|---|
| 발굴 잡이 `pending` 의도를 적재 | PASS | `run_eod` → `"ran"`, 의도 3건(`trade_date=2024-03-29`, status=pending) |
| **발굴 잡은 주문을 내지 않는다** | PASS | `FakeTradeClient.orders == []` (defer_orders 분리가 실제로 작동) |
| 거래일 처리됨 마킹 | PASS | `is_trade_day_processed(2024-03-29) == True` |
| **멱등 (같은 날 두 번)** | PASS | 2회차 → `already_processed`, 의도 수 3 → 3 불변 |
| 발주 잡이 의도를 집행 | PASS | 3건 제출, 전부 매수, **D+1 시가로 수량 재계산**(`시가 110900 재계산` 등) |
| 발주 재실행 멱등 | PASS | `nothing_pending` |
| 발주 창 밖 | PASS | 16:30 → `outside_session`, **의도 보존**(소각 안 함), 주문 0 |
| 주말 | PASS | `not_business_day` |
| **만료 (3일)** | PASS | 4일 묵음 → `expired` 1건 + 주문 0 / 3일 묵음(경계) → 정상 집행 |
| **스펙 교체 시 의도 만료** | PASS | `PUT /autotrade/active-spec` 재활성 → 미집행 의도 전부 만료 (옛 전략 주문 방지) |
| 활성 스펙 해제 시 만료 | PASS | `DELETE /autotrade/active-spec` → 의도 0 |
| 중지 상태 | PASS | 발굴 `stopped` / 발주 `stopped` / 재활성 시 중지 해제 |
| 실행 실패 → 전역 중지 | PASS | `stopped_on_error` + `get_stopped()` 기록 |
| KIS 거부 → 원장 기록 | PASS | fake 거부 → `submit_status=rejected` 행 |
| `trade_client` 미배선 | PASS | `no_trade_client` + 의도 보존(조용히 넘기지 않음) |

### 활성 스펙 가드 4겹 (`PUT /autotrade/active-spec`)

| 가드 | 시도 | 결과 |
|---|---|---|
| ① 실테스트 Trade 노드 ≥1 | 백테스트 스펙 | 422 PASS |
| ② 우회(bypass) 노드 0 | `disabled:true` 필터 포함 | 422 PASS |
| ③ 미실행 역할 배선 0 | `positions_source → liquidation_signal → (청산 포트)` | 422 PASS — "발굴 역할만 실행합니다" |
| ④ 실테스트 파라미터 계약 | 청산 규칙 없는 Trade | 422 PASS — "사기만 하고 팔지 않는 봇" |
| 정상 스펙 | 4겹 통과 | 200 + `status.active=true` PASS |

## E. 데이터 소스

| 항목 | 결과 | 근거 |
|---|---|---|
| 캐시 miss → base 위임 | PASS | 첫 호출만 base 1회 |
| 캐시 hit → base 미호출 | PASS | 동일 요청 재호출 시 base 호출 수 불변, 결과 동일 |
| 범위 확장·미캐시 종목 = miss | PASS | 각각 base 1회 추가 |
| `ohlcv_coverage` 사전점검 | PASS | `{total:3, missing:1}` (KIS 호출 0) |
| **확정 경계 18:00 KST** | PASS | 17:59 → 전날까지 / 18:00 → 당일까지 |
| 미확정 봉 디스크 미기록 | PASS | 장중(15:00) 호출에서 응답엔 오늘 봉이 있지만 parquet max=전날, 메타 end도 전날로 잘림 |
| 미확정 꼬리 재조회 | PASS | 같은 요청 반복 시 꼬리만 매번 base 재조회(캐시 서빙 안 함) |
| **자가치유** | PASS | 장중 mtime 메타(`~2024-03-29`)를 읽을 때 `2024-03-28`로 절단 → miss → base 재조회 |
| 빈 캐시 히트의 컬럼 계약 | **FAIL** | **F-1** |
| `CutoffDataSource` look-ahead 차단 | PASS | OHLCV·수급·영업일 전부 cutoff 이하로 클립 |
| 노드 look-ahead 동등성 | PASS (16종) | 전체 base 결과 == cutoff 결과 (box/volume_surge/ma_aligned/n_day_high/price_vs_ma/rsi/golden_cross/bollinger/overheat/volume·momentum·volatility·size_weight score/trading_value/listed_period/market_cap_range) |
| 지수 기반 노드 look-ahead | **검증불가** | **F-2** — `market_trend_filter`·`relative_strength_score`·`regime_weight_score`·`sector_trend_filter`·`sector_momentum_filter` |

## 검증불가로 남긴 것

| 항목 | 이유 |
|---|---|
| `/ws/chat` 실제 LLM 턴 | Claude 실호출 회피. 연결·인증·이물 처리까지만 확인 |
| `POST /chat/claude-auth/verify`, `open-login` | 각각 Claude 실호출 / 서버 데스크톱 콘솔 창 실행 |
| `trade` 노드의 `mode=실테스트`·`실운영` 실행 경로 | 실 계좌 접근 금지. 거부 가드만 검증 |
| 지수 기반 노드 5개의 look-ahead | F-2 (하네스 자체가 지원하지 않음) |
| KOSDAQ 지수(`1001`) 경로 | 캐시에 없음 — 실호출이 필요해 미실행 |
| 자동매매 APScheduler 실제 cron 발화 | `SWING_TRADER_SCHEDULER` 미설정으로 기동하지 않음. 틱 함수는 직접 호출로 검증 |

## 재현 방법

```
# 노드 43개
backend/.venv/Scripts/python.exe C:/Users/ecLim/AppData/Local/Temp/claude/C--Users-ecLim-Desktop-ToyProject-swing-trader/65d6324a-6183-4662-8171-af02541cde34/scratchpad/harness/test_nodes.py
# 라우트 100케이스
backend/.venv/Scripts/python.exe C:/Users/ecLim/AppData/Local/Temp/claude/C--Users-ecLim-Desktop-ToyProject-swing-trader/65d6324a-6183-4662-8171-af02541cde34/scratchpad/harness/test_api.py
# WS 3종 + 백테스트 엔진
backend/.venv/Scripts/python.exe C:/Users/ecLim/AppData/Local/Temp/claude/C--Users-ecLim-Desktop-ToyProject-swing-trader/65d6324a-6183-4662-8171-af02541cde34/scratchpad/harness/test_ws_backtest.py
# 자동매매(fake)
backend/.venv/Scripts/python.exe C:/Users/ecLim/AppData/Local/Temp/claude/C--Users-ecLim-Desktop-ToyProject-swing-trader/65d6324a-6183-4662-8171-af02541cde34/scratchpad/harness/test_autotrade.py
# 데이터 소스
backend/.venv/Scripts/python.exe C:/Users/ecLim/AppData/Local/Temp/claude/C--Users-ecLim-Desktop-ToyProject-swing-trader/65d6324a-6183-4662-8171-af02541cde34/scratchpad/harness/test_datasource.py
```
