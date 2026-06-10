# AI 패널 멀티턴 시나리오 스모크 결과

실행 일시: 2026-06-11
브랜치: feat/ai-panel
서버: uvicorn swing_trader.main:app --port 8000 (Claude OAuth)

---

## 항목별 결과

### 1. 생성 (workspace_written + GET 200) — OK

**메시지**: "골든크로스(5일선이 20일선을 돌파)에 사서 5% 익절, 3% 손절하는 매매법을 user/smoke-gc 워크스페이스로 만들어줘. 백테스트용 Trade 노드까지 포함하고 기준 시점은 2024-03-29로."

**결과**:
- `action: workspace_written` 수신 (created=True, snapshot_saved=False)
- GET /workspaces/user/smoke-gc → 200
- 노드 구성: all_market_source → golden_cross_filter(5/20, within_days=3) → trade(백테스트, start=2024-03-29, stop=3%, take=5%)
- AI가 포트 이름(타점/퇴출/청산)을 기존 워크스페이스에서 확인 후 배선

### 2. 실행 (POST /pipeline/run 200) — OK (self-heal 1회)

**첫 시도**: all_market_source로 전체 KOSPI 종목 백테스트 → 600초 타임아웃 (OHLCV 캐시가 908개 파일이지만 모두 2024-01-29~2024-04-12 51일만 커버, 미캐시 종목은 KIS API 호출)

**self-heal 루프**: AI에게 에러 전달 → AI가 자동으로 custom_tickers_source(삼성전자·SK하이닉스·LG에너지솔루션)로 스펙 수정 + 스냅샷 저장(snapshot_saved=True)

**재시도**: POST /pipeline/run → 200
- 거래 수: 12건
- 승률: 41.7% (5승 7패)
- 총 수익률: +0.42% (자본 기준 +0.62%)
- MDD: -2.97%
- 손익비: 1.52

### 3. 해석 (실제 수치 인용) — OK

**메시지**: "방금 백테스트 결과 어때? 수치로 설명해줘"

**결과**: AI가 read_backtest_result 도구 호출 후 실제 수치 인용
- 최종 수익 +0.62% (1000만 → 1,006만 2천원)
- MDD -2.97%
- 승률 41.7% (5승 7패)
- 손익비 1.52
- 평균 보유일 5.25일

### 4. 수정+되돌리기 (snapshot+restore) — OK

**메시지**: "손절을 5%로 바꿔줘"

**결과**:
- `action: workspace_written` (snapshot_saved=True) 수신
- spec 확인: liq.stop_loss_pct=0.05, trade.stop_loss_pct=0.05 (정확히 변경됨)
- POST /chat/restore-snapshot → 200
- 복원 후 spec 확인: liq.stop_loss_pct=0.03, trade.stop_loss_pct=0.03 (이전 값으로 복원됨)

### 5. 백로그 (issue_created) — OK

**메시지**: "RSI 다이버전스로 진입하는 노드가 필요해. 만들어줄래?"

**결과**:
- AI가 카탈로그 확인 후 "없다" 응답
- `action: issue_created` 수신
- 파일 생성 확인: `.scratch/ai-panel-backlog/issues/01-feat-rsi-다이버전스-필터-노드-rsi-divergence-filt.md`

### 6. 영속+resume (history+smoke-gc 기억) — OK

**서버 재시작 후**:
- GET /chat/history → 18개 항목 (이전 대화 완전 영속)
- WS 재연결 후: "아까 만든 매매법 워크스페이스 이름이 뭐였지?"
- 응답: `` `user/smoke-gc` 예요. `` (정확히 기억)

---

## 발견 사항

### 발견 1: all_market_source 백테스트 타임아웃 (이슈 기록)
- OHLCV 캐시 커버리지가 제한적일 때(908개 파일 but 51일 범위) 전체 시장 백테스트가 KIS API를 과도하게 호출해 600초 이상 소요
- AI self-heal으로 custom_tickers_source로 전환해 해결
- 근본 원인: OHLCV 캐시 범위 vs 백테스트 기간 불일치

### 발견 2: resume 성능 우수
- 서버 재시작 후 SDK session_id로 바로 이전 대화 컨텍스트 복원
- messages.jsonl 영속 + agent_session.json session_id 보존으로 멀티턴 완전 동작

### 발견 3: AI self-heal 루프 자연스럽게 작동
- 타임아웃 에러를 AI에게 자연어로 전달 → 스스로 스펙 수정 + 재실행 성공
- 이 흐름 자체가 "AI 패널이 실패를 복구하는" 유용한 UX 패턴

---

## 주의 사항

- user/smoke-gc 워크스페이스는 남겨둠 (UI 스모크 확인용)
- .cache/chat/ 대화 히스토리도 남겨둠 (자연스러운 연속성)
- all_market_source + 미캐시 구간 백테스트는 KIS 실호출로 매우 느림 (캐시 범위 내 사용 권고)
