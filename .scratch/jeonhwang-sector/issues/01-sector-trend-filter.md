> *grill-with-docs 2026-06-04. jeonhwang-sector 슬라이스 1.*

# [Feature] ⑤ 섹터 추세 — 업종지수 60/120 정배열 필터 (섹터 슬라이스 1)

Status: ready-for-agent
Category: feature

Parent: 설계문서 §3.2 (섹터 층) · [ADR 0004](../../../docs/adr/0004-kis-sole-data-source.md)(KIS 데이터·.mst)

## 목표

종목이 속한 **업종지수가 60/120 정배열+우상향**인 종목만 발굴 통과(⑤). 책 2층(섹터) 중 ⑤ 먼저(tracer). ④ 업종 쏠림(상승률 순위)은 후속 슬라이스.

## 확정 결정 (grill-with-docs, probe 실측)

1. **종목 업종** = `.mst` 중분류(≠0000) else 대분류. = **KRX 업종지수 코드**(probe 실측: 0013 전기전자·0008 화학·0011 철강·0015 운수장비 일치 / 금융 0021·전기가스 0017·서비스 0029는 대분류).
2. **업종지수 OHLCV** = `get_index_ohlcv(업종코드)` 재사용 — 코드 변경 0(`FID_COND_MRKT_DIV_CODE="U"`가 이미 업종).
3. **판정** = 60일선 > 120일선 + 120선 우상향(기울기 > 0). 기울기 파라미터(기본 on).
4. **tracer** = ⑤만. ④ 쏠림은 후속.

## 조립

```
발굴: … → SectorTrendFilter(업종지수 60/120 정배열+우상향) → …
  SectorTrendFilter 내부: 입력 종목 → get_industry(.mst) → 고유 업종코드
    → get_index_ohlcv 60/120 정배열+우상향 판정 → 정배열 업종 종목만 통과
```

## 작업 분해 (TDD)

1. **`.mst` industry_code 파싱** — `MasterRow.industry_code`(`중분류[8:12]≠"0000" ? 중분류 : 대분류[4:8]`), `parse_master_lines` + cache bump(v6). (test_master)
2. **`get_industry(tickers)`** — DataSource 메서드, `.mst` 기반 KIS HTTP 0회(`get_market_cap_size` 패턴), kis/cached/cutoff 구현. 컬럼 `ticker`/`industry_code`. (test_*)
3. **`SectorTrendFilterNode`** (Filter) — params `mid`(60)/`long`(120)/`require_slope`(기본 True)/`slope_lookback`. 입력 종목 → get_industry → 고유 업종코드 → get_index_ohlcv 60/120 정배열+우상향 → 통과 업종 종목만. 업종 미상/데이터부족=보수적 탈락. (test_filters)
4. **시드** — 전황 워크플로우 발굴에 SectorTrendFilter 배선.

## 데이터 검증 (라이브)

- `.mst` 업종 오프셋(part2[4:8]=대 / [8:12]=중) — probe 실측 ✓ (`group_code` ST 0종목 미스터리는 industry 파싱과 무관, tdd 중 재확인)
- 업종지수 OHLCV 실제 응답 — 사용자 KIS 인증 필요(tdd 중)

## 범위 밖 (후속)

- ④ 업종 쏠림(업종 상승률 순위 상위 N)
- 업종코드↔업종명 매핑(표시·알림용)
- 업종지수 거래일/결손 엣지
- KOSDAQ 업종 오프셋(probe 후 `_parse_industry` 확장)

## 진행 (2026-06-04)

- [x] 1 `.mst` industry_code 파싱(`MasterRow`+`_parse_industry`+cache v6, KOSPI 1차) — test_master 4건
- [x] 2 `get_industry`(base 기본 NotImplementedError / kis .mst / cached·cutoff 위임) — test_source_universe
- [x] 3 `SectorTrendFilterNode`(Filter, 업종지수 60/120 정배열+우상향, 업종 단위 1회 판정) — test_sector_trend_filter 7건
- [x] 4 시드 `jeonhwang-watchlist-sizing-v1` 발굴에 sector 배선(rs_cut→sector→size_weight) — 5 specs valid

**🎉 섹터 슬라이스 1 완성 — ⑤ 섹터 추세.** 백엔드 668 통과·ruff clean. ADR 0004 업종 절 + CONTEXT "업종" 용어.

## 슬라이스 2 — ④ 업종 쏠림 (2026-06-04)

- [x] `SectorMomentumFilterNode`(Filter) — 전체 시장 업종(`get_all_tickers`→`get_industry` 고유) 업종지수 20일 상승률 순위 상위 3 업종 종목만 통과. 절대 추세(⑤)와 달리 상대 순위(시장 주도 업종). 동률 코드 오름차순 결정적. `_period_return` 재활용. test_sector_momentum_filter 6건.
- [x] 시드 sizing-v1 발굴에 `sector_mom` 배선(sector→sector_mom→size_weight).

**🎉 섹터 ④⑤ 완성 — 책 2층(섹터) 노드화 완료.** 백엔드 674 통과·ruff clean·5 specs valid.

**남은 것**: KOSDAQ 업종 오프셋 · 업종지수 OHLCV 라이브 응답 검증(KIS 인증) · probe의 group_code ST 0종목 미스터리.
