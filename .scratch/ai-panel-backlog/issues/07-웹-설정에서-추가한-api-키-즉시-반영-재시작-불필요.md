# 웹 설정에서 추가한 API 키 즉시 반영 (재시작 불필요)

Status: resolved
Source: 앱 내 AI 패널 (ADR 0010)

## 문제
웹 설정 UI에서 API 키(NAVER_CLIENT_ID 등)를 추가해도 실행 중인 서버 프로세스에 반영되지 않음.
현재 구조는 앱 시작 시 `.env`를 한 번 읽고 끝이라 웹 설정 변경이 무효화됨.
→ 사용자가 재시작 없이 키를 추가했는데 401이 계속 발생.

## 기대 동작
- 웹 설정에서 API 키를 저장하는 순간 서버 측 런타임에 즉시 반영
- 이후 백테스트/자동매매 실행 시 새 키로 API 호출
- 재시작 불필요

## 구현 힌트
- 설정 저장 API(`POST /api/settings`) 핸들러에서 `os.environ`에 직접 업데이트
- 또는 키를 별도 DB/스토어에 저장하고 ExecutionContext 생성 시마다 최신값을 읽는 구조로 전환
- 민감 키는 메모리에만 보관하고 로그·응답에 노출 금지

## 관련 맥락
- Naver 뉴스 API(NAVER_CLIENT_ID/SECRET), Anthropic API 키 모두 동일 문제 대상
- 이슈 #04~#06과 함께 연구실 UX 개선 흐름의 일부

---

**Resolved (2026-08-27)**: 본체는 `cfe5518`(설정 모달 런타임 키 표)에서 이미 구현 — `EnvKeyStore`가 저장 즉시 `os.environ`에 핫 반영하고, Naver 뉴스·DART·Telegram 어댑터는 모두 **호출 시점**에 `os.environ.get`을 읽으므로 저장→다음 실행부터 새 키가 쓰인다(재시작 불필요, 401 해소). 값은 마스킹 미리보기(`****뒤4자`)만 노출·전문 반환 없음·로그 미기록.

이번(`e5b4ad6`)에 남은 실버그 마감: **키 삭제 시 .env 폴백 미복원** — 예전엔 os.environ에서 빼기만 해서 같은 이름의 .env 값이 재시작까지 죽어 있었다. EnvKeyStore가 dotenv_path를 받아 삭제 즉시 .env 값을 복원한다.

의도된 예외 1건(이슈 요구와 다르게 동작하는 지점):
- `ANTHROPIC_API_KEY`: 등록 자체를 거부 — 이 앱은 채팅·LLM 판단 모두 Claude OAuth(키 0원) 경로라 키가 필요 없고, 등록 허용 시 과금 경로가 열리며 채팅 어댑터의 키 제거 가드(ADR 0010)와 충돌.

**KIS 핫리로드 마감 (2026-08-27)**: 마지막 간극이던 `KIS_DATA_*`/`KIS_TRADE_*`(기동 시 `from_env()` 1회 조립이 자격증명 캡처)도 해소 — env-keys PUT/DELETE 성공 시 `kis_reload.maybe_reload_kis`가 살아있는 클라이언트를 현재 os.environ으로 재조립한다(재시작 불필요).
- 데이터(`KIS_DATA_APP_KEY/SECRET/ENV`): `KisDataSource.reload_client_from_env`로 내부 클라이언트 **제자리 교체** — CachedDataSource·사용자 스토어·스케줄러가 같은 인스턴스를 감싸므로 전 경로에 즉시 전파. 공유 참조(`app.state.kis_client`)와 설정 max_inflight도 재적용. 재조립 실패(키 삭제·.env 폴백 부재)는 마지막 유효 클라이언트 유지 + 경고 로그(재시작 시 기동이 명확한 에러로 거부).
- 거래(`KIS_TRADE_APP_KEY/SECRET/ACCOUNT`): 전 소비자가 호출 시점에 `app.state.trade_client`를 읽으므로 통째 재조립. 미완비면 None(기동과 같은 의미 — 사용 시 명확한 안내).
- 토큰 캐시(`kis_token.json`/`kis_trade_token.json`)는 발급한 `app_key`를 함께 기록해 소유 키에 바인딩 — 키 교체 시 옛 토큰 재사용(새 appkey 헤더 + 옛 토큰 = KIS 거부) 차단, 같은 키 복귀 시 재사용(1일 1회 발급 원칙 유지). 구 포맷(app_key 미기록) 캐시는 1회 재발급으로 자연 이행.
- 진행 중(in-flight) 요청은 옛 클라이언트로 완주 — 참조 교체는 다음 호출부터.

