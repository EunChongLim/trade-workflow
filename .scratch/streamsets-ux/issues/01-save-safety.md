# 01 — 저장 안전망: 비파괴 덮어쓰기 + 저장 UX 기본값

Status: resolved — 게이트 그린, 라이브 수용 대기 (2026-07-10 루프 이터레이션 1)

StreamSets에서 이식하는 속성은 "저장이 파괴적이지 않다" 하나. 버전 시스템은 비도입.
현재 위험: 저장 prompt 기본값이 고정 `'h1'`이라 오타 한 번이면 기존 워크스페이스(검증 시드 등)가
무경고 upsert로 복구 불가 소멸. AI 실수=스냅샷 20단계 undo vs 사용자 실수=복구 0의 비대칭.

## 작업 항목

- [x] 백엔드: `put_workspace`가 기존 워크스페이스 존재 시 `store.put` 직전 `snapshots.save(existing)`.
      `get_snapshots` DI 재사용(None 관용 — fake app 격리 테스트 호환). 신규 생성 백업 제외 계약 유지
- [x] 프론트: 저장 prompt 기본값 `"h1"` → 열린 user/* 워크스페이스 이름
- [x] 프론트: `resolveSaveName` 순수 함수 추출(workspaces.ts) — 타 기존 이름 충돌 시 confirm 1회
- [x] 테스트: pytest 3건(덮어쓰기 스냅샷·신규 미생성·snapshots 미배선 관용) + vitest 6건(resolveSaveName) — RED 관찰 후 GREEN
- [x] ChatPanel [되돌리기]: 버튼 문구는 좁은 주장 없음 — 툴팁만 명확화("직전 스냅샷 상태로 복원").
      ADR 0010 개정은 이슈 05에서 일괄

## 제약 (중재 판정)

- keep=20 회전에 사용자 저장이 끼어 AI 편집 이전 백업이 밀릴 수 있음 → keep 상향 검토(파일 몇 KB라 비용 무시 가능)
- confirm은 충돌 시에만 (평상시 저장 마찰 증가 금지)

## Decision log

- **스냅샷 스토어 모듈 위치 유지** (`chat/snapshots.py`): `app.state.snapshots`+`get_snapshots` DI가
  이미 범용이라 워크스페이스 API에서 바로 재사용 가능 — 파일 이동은 import churn 대비 가치 없음.
  "승격"은 배선(양쪽 주입)+주석으로 달성
- **keep 20→50 상향** (main.py): 사용자 저장이 회전을 공유하게 되어 AI 편집 이전 백업 밀림 방지.
  파일 수 KB라 비용 무시 가능
- **저장 기본값은 user/* 열림 시에만 그 이름**: claude/* 열림 시 기본값으로 쓰면 복제 동선과 혼동 +
  user/<이름> 충돌 confirm 유발 — 기본 "h1" 유지
- **confirm 문구에 "직전 상태는 스냅샷으로 백업됩니다" 명시**: 덮어쓰기 공포 완화 + 새 안전망 고지

## Comments
