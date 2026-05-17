# Handoff — KOSPI200 폐기→.mst 시총규모 + KIS transient 재시도 (완료)

**작성일**: 2026-05-17
**상태**: 구현·라이브검증·**커밋 완료**. 클린 상태. 사용자가 잔여 한계로 **이슈 1건 올릴 예정** — 다음 세션은 그 이슈 처리가 시작점.
(직전 핸드오프 `2026-05-17-kis-migration-complete.md`는 본 작업으로 해소 — superseded.)

## 권위 출처 (여기 중복 안 함 — 그대로 참조)

- 결정·트레이드오프·라이브검증 전부: **[../adr/0004-kis-sole-data-source.md](../adr/0004-kis-sole-data-source.md)** — 특히 4개 동일자(2026-05-17) 절: "개정"(get_kospi200 철회), "재개정"(시총상위N→.mst 시총규모), "추가"(KIS 클라이언트 backoff), "개정(병렬 부하 검증)"(transient 패밀리+jitter).
- 커밋: `1bd6656`(KOSPI200/pykrx 완전 폐기 + 시총상위N), `684bec2`(시총상위N→.mst 시총규모 + transient backoff 재시도). `git show <sha>`로 전체 diff.
- 메모리: `project_kis_account.md`(현황·how-to-apply·금지사항), `reference_kis_api_docs.md`(KIS 스펙 엑셀·.mst 레시피 위치).
- 구현: `backend/src/swing_trader/data_sources/kis/`(`_client` 재시도, `_master` cap_size, `source` get_market_cap_size), `nodes/library/filters.py`(`MarketCapSizeFilterNode`).
- 노드 카탈로그/구현계획: `../node-catalog.md`, `../implementation-plan.md` 갱신됨.

## 검증된 사실 (재확인 불필요)

- 백엔드 **386 통과**, ruff clean (`cd backend && .venv/Scripts/python.exe -m pytest -q` / `ruff check .`).
- 라이브(실 KIS): `전체 시장`(KOSPI 924) + 필터 **1~2개 병렬** 완주 — `box_breakout+n_day_high`, `market_cap_range+rsi_range`(무캐시 924콜 74.7s 포함), `foreign/institution`(32s), `market_cap_size`(.mst 0콜). EGW00316/OPSQ1002를 backoff+jitter로 타고 넘음.
- `kospi200_source`·`market_cap_top_n_filter` 완전 제거, `market_cap_size_filter` 신규(=KOSPI200 근사 레시피: `전체 시장`+`시가총액 규모[large,mid]`).

## 알려진 한계 (사용자 이슈 후보 — 다음 세션 첫 행동)

ADR 0004 "개정(병렬 부하 검증)" 절에 기록됨. 사용자가 올릴 이슈는 십중팔구 아래 중 하나:

1. **다수 per-ticker 필터를 전체시장에 동시 병렬(예: 13개) = 지원 범위 밖** — KIS 동시성 한도(OPSQ1002). 현재 retry+jitter는 1~2병렬까지만 검증. `_MAX_WORKERS`(현재 4) 조정·동시성 세마포어·UI 가드 도입은 **의도적 보류** 상태.
2. **`market_cap_range_filter`가 전체시장서 매번 느림** — per-ticker `inquire-price`가 **parquet 미캐시**(메모리만), 콜드 924콜 ~75s 매 실행. (`시가총액 규모`로 대체가 원칙이나 노드는 살아있음.) 후보: market_cap 디스크 캐시 / 가드 / deprecate.
3. 콜드 첫 스캔 일반 지연(per-ticker KIS; parquet 웜 이후 빠름).

→ 이슈 들어오면 **이 저장소 이슈 규약**(`.scratch/<slug>/`, `docs/agents/issue-tracker.md`)으로 받고 `triage` 스킬로 분류 후 진행.

## 그 외 메모

- **push 안 함**(로컬 전용 — 기존 norm). `.claude/`만 미추적(도구 상태). `.cache/`는 gitignore(.mst v3·토큰·parquet).
- **백그라운드 서버 떠 있음**: 백엔드 uvicorn `:8000`(작업ID `bl4h5eh1n`, 새 코드), 프론트 vite `:5173`. 다음 세션이 코드 바꾸면 8000 재기동 필요(`cd backend && PYTHONPATH=src .venv/Scripts/python.exe -m uvicorn swing_trader.main:app --port 8000 --host 127.0.0.1`). 프론트는 `/nodes` 동적이라 무변경.
- `.mst` 캐시는 `kis_master_v3.json`(cap_size 포함). 옛 v2는 무시됨(파일명 bump).
- 협력적 중지: backoff 재시도 직전 `raise_if_cancelled` 호출로 단일 채널 유지(긴 대기 중 중지 반응) — 회귀 시 이 줄 확인.

## 다음 세션 추천 스킬

- 이슈 수령·분류: `triage` (저장소 표준 라벨, `docs/agents/triage-labels.md`).
- 한계 #1/#2 수정이 설계 결정(동시성 정책·캐시 정책 = ADR 0004 또 건드림) 동반 시: `grill-with-docs` (ADR 0004 인라인 갱신). 디자인 결정은 **묶음 질문**으로 먼저 확인(메모리 `feedback_bundled_design_questions`).
- 구현: `tdd` (이 저장소 정착 패턴; 클라이언트는 `tests/data_sources/kis/test_client.py` R1~R6가 회귀 시드).
- 새 라이브 실패 보고 시: `diagnose` (피드백 루프 = throwaway 하니스로 전체시장 N병렬, 본 세션 패턴).

## 다음 세션 프롬프트 (그대로 붙여넣기)

```
docs/handoffs/2026-05-17-kis-resilience-complete.md 읽고 이어서 진행해줘.

내가 올린 이슈(.scratch/ 아래)를 triage 스킬로 받아서 분류해줘.
설계 결정이 필요하면 grill-with-docs로 ADR 0004 인라인 갱신 + 묶음
질문으로 먼저 확인하고, 구현은 tdd로. 커밋은 내가 지시할 때만.
```
