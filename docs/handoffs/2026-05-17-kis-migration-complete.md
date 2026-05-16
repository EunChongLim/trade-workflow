# Handoff — KIS 전환 완료, 잔여 확인 1건

**작성일**: 2026-05-17
**상태**: 협력적 중지 개선 + pykrx→KIS 전면 전환 **구현·라이브검증·커밋 완료**.
남은 건 `get_kospi200` 정상-IP 양성 확인 1건뿐.
(이전 핸드오프 `2026-05-16-cooperative-cancel-pending.md`는 본 작업으로 해소 — superseded.)

## 권위 출처 (여기 중복 안 함 — 그대로 참조)

- 결정·트레이드오프·.mst 실측사실·get_kospi200 예외: **[../adr/0004-kis-sole-data-source.md](../adr/0004-kis-sole-data-source.md)**
- 데이터소스 결정 개정: [../../CONTEXT.md](../../CONTEXT.md) (핵심 원칙/해결된 항목)
- 전체 diff: 커밋 `11ab03b` (`git show 11ab03b`)
- 메모리: `project_kis_account.md`(현황·how-to-apply), `reference_kis_api_docs.md`(KIS 스펙 엑셀·.mst 레시피 위치)
- 구현 코드: `backend/src/swing_trader/data_sources/kis/` (`_token`/`_client`/`_master`/`source`)

## 검증된 사실 (재확인 불필요)

- 백엔드 **373 통과**, ruff clean (`cd backend && .venv/Scripts/python.exe -m pytest -q`).
- 라이브(실 KIS 키): 전체시장→거래량급증이 옛 죽음구간(28~51) 통과해 진행, 중지 0.06s 반영. OHLCV/영업일/get_all_tickers(924)/이름 정상.
- 보고된 버그("28/712 멈춤 + 중지 무반응") 해소 확정.

## 다음 세션 첫 행동 — 잔여 확인 1건

**`get_kospi200` 양성 동작 확인**: 이번 세션은 KRX가 테스트 IP를 throttle해
구성종목(~200) 반환을 양성 확인 못 함(코드·단위 35건·graceful 실패는 검증됨;
옛 PyKrxDataSource와 동일한 pykrx `get_index_portfolio_deposit_file("1028")`
호출이라 정상 IP면 동작 예상).

1. 서버 떠있는지 확인, 아니면 재기동:
   `cd backend && .venv/Scripts/python.exe -m uvicorn swing_trader.main:app --port 8000 --host 127.0.0.1`
   (`.env`에 `KIS_DATA_APP_KEY/SECRET`(실전), `KIS_DATA_ENV=live` 이미 채워져 있음)
2. 빠른 확인(서버 불필요):
   ```
   cd backend && .venv/Scripts/python.exe -c "from pathlib import Path; from dotenv import load_dotenv; load_dotenv('.env'); from swing_trader.data_sources import KisDataSource; ds=KisDataSource.from_env(Path('.cache')); k=ds.get_kospi200(); print(len(k))"
   ```
   - **~200 + 이름 채워짐** → 정상. 끝(추가 작업 없음).
   - **DataSourceError(get_kospi200, KRX 비-JSON)** → KRX가 또 throttle. 코드 정상(graceful). 판단 필요: (a) 재시도/대기 후 재확인, 또는 (b) ADR 0004대로 대체안 — '전체시장' 소스 + 시가총액 상위 필터 노드 조합으로 KOSPI200 근사(백엔드 로직 없이 노드로). 사용자와 합의.
3. 정상이면 라이브 UI/WS로 코스피200 소스 노드 1회 스모크.

## 그 외 메모

- **push 안 함**(저장소 전부 로컬 — 기존 norm). 사용자가 원격 원하면 명시 요청 시에만.
- `.claude/`만 미추적(도구 상태 — 커밋 대상 아님). `.cache/`는 gitignore(토큰/마스터/캘린더 캐시·비밀 안전).
- KIS OHLCV는 종목당 1요청 → 전체시장 콜드 스캔은 rate-limiter로 완주(느림). `CachedDataSource` 웜이 핵심. 첫 호출 시 토큰 발급(`.cache/kis_token.json` 영속·재사용)·마스터 다운로드(1일 캐시).
- 후속 후보(별개): get_kospi200 정식화(대체안 채택 시), Phase 2 Trade 노드(모의/실전 키 가드 — 별도 ADR), 프론트는 변경 없음.

## 다음 세션 추천 스킬

- 잔여 확인이 막히거나(KRX throttle 지속) 대체안 설계 필요 시: `grill-with-docs` (ADR 0004 갱신 인라인).
- get_kospi200 대체안 구현 시: `tdd` (이 저장소 정착 패턴).
- 새 작업 단위 진입 시 디자인 결정은 묶음 질문 후 진행(메모리 `feedback_bundled_design_questions`).

## 다음 세션 프롬프트 (그대로 붙여넣기)

```
docs/handoffs/2026-05-17-kis-migration-complete.md 읽고 이어서 진행해줘.

먼저 "다음 세션 첫 행동"의 get_kospi200 양성 확인(빠른 확인 스니펫 실행)을
해줘. ~200 종목+이름이 정상 반환되면 라이브 UI로 코스피200 소스 노드
1회 스모크만 하고 마무리(추가 작업 없음). 만약 KRX throttle로 또 실패하면,
ADR 0004의 대체안(전체시장 소스 + 시가총액 상위 필터 노드 조합으로
KOSPI200 근사)을 grill-with-docs로 설계 확정 후 tdd로 구현하자.
설계 결정은 묶음 질문으로 먼저 확인하고, 커밋은 내가 지시할 때만.
```
