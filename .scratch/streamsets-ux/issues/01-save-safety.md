# 01 — 저장 안전망: 비파괴 덮어쓰기 + 저장 UX 기본값

Status: ready-for-agent

StreamSets에서 이식하는 속성은 "저장이 파괴적이지 않다" 하나. 버전 시스템은 비도입.
현재 위험: 저장 prompt 기본값이 고정 `'h1'`이라 오타 한 번이면 기존 워크스페이스(검증 시드 등)가
무경고 upsert로 복구 불가 소멸. AI 실수=스냅샷 20단계 undo vs 사용자 실수=복구 0의 비대칭.

## 작업 항목

- [ ] 백엔드: `api/workspaces.py` `put_workspace` — 대상 워크스페이스가 **이미 존재하면** `store.put` 직전
      스냅샷 저장(신규 생성은 기존 계약대로 백업 제외). `chat/snapshots.py`의 `WorkspaceSnapshotStore`를
      chat 전용에서 공통 인프라로 승격, `dependencies.py` DI로 양쪽 주입. 기존 restore API·keep·pop-undo 의미론 유지
- [ ] 프론트: `WorkspaceMenu.tsx` 저장 prompt 기본값 고정 `"h1"` → `currentWorkspace?.name` (열린 워크스페이스 없으면 기존 동작)
- [ ] 프론트: 입력 이름이 "현재 열린 워크스페이스가 아닌 기존 user/* 이름"과 충돌하면 confirm 1회
      (userEntries가 이미 컴포넌트에 있음 — 추가 fetch 불필요)
- [ ] 테스트: 덮어쓰기 시 스냅샷 생성 / 신규 생성 시 미생성 / 스냅샷 회전(keep)에 사용자 저장이 끼는 시나리오 pytest,
      프론트 로직 vitest
- [ ] ChatPanel [되돌리기] 문구가 "AI 수정 취소"로 좁게 읽히면 "직전 저장 상태 복원"으로 넓힘 여부 확인
      (스냅샷 공유로 undo 의미가 넓어짐) — ADR 0010 개정은 이슈 05에서 일괄

## 제약 (중재 판정)

- keep=20 회전에 사용자 저장이 끼어 AI 편집 이전 백업이 밀릴 수 있음 → keep 상향 검토(파일 몇 KB라 비용 무시 가능)
- confirm은 충돌 시에만 (평상시 저장 마찰 증가 금지)

## Decision log

(루프가 채운다)

## Comments
