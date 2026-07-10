# 04 — 편집 중 검증 배지 + Trade 파라미터 그룹 접기

Status: ready-for-agent

중재 4번(검증 2층화 중 "싼 검증은 상시") + 3번(점진적 공개 축소 이식) 영역.
"명시적 실행 선호"와의 모순 해소 근거: 그 선호는 **무거운 작업**의 자동 트리거 거부 —
1ms 순수 인메모리 함수의 상시 실행은 해당 없음(폐기된 것은 자동 '미리보기 실행'이었음).

## 작업 항목

- [ ] 편집 중 디바운스 구조 검증: `App.tsx`에서 nodes/edges/params 변경 시 draft 자동저장 디바운스(400ms)와
      같은 결로 `validatePipelineForRun` 실행. 위반 노드에 **조용한 노랑 배지**(빨간 error와 구분) + hover 사유.
      **자동 카메라 포커스·선택 금지** (포커스는 실행 클릭 시점 검증에만 유지). 실행 클릭 게이트는 그대로
- [ ] 배지 층은 실행 게이트와 분리 구현 (사용자가 소음으로 느끼면 배지 층만 끌 수 있게)
- [ ] `trade.py` TradeParams에 `json_schema_extra={"group": ...}` 부여 — [백테스트] 전용 9개(start_date~tax_pct),
      실험 옵션(block_readd_same_day)에 group="실험". 설명 접두어로만 있던 그룹 구조를 스키마 데이터로 승격
- [ ] `schema-utils.ts`에 group 추출 + `ParameterPanel.tsx` 그룹 접기 섹션: 현재 mode와 무관한 그룹 기본 접힘 +
      dimmed, 접힌 그룹에도 값 보존 표기("백테스트 전용 · 9개 · 설정됨 n"). **CSS 접기로 DOM 유지**
      (remount 시 NumberInput/DictEditor 입력 초기화 회귀 방지 — 기존 이슈 02 계열 회귀 테스트)
- [ ] 접힌 그룹 안 필수 누락 시 그룹 헤더 뱃지 (StreamSets 탭 오류 아이콘의 축소 번역)

## 제약 (중재 판정 — 비도입 명시)

- 하단 대형 패널·탭 UI·Apply 버튼·Show Advanced 전역 설정 비도입
- 미러 드리프트 경고 주석(validate.ts ↔ 백엔드 ClassVar) 상호참조 유지

## Decision log

(루프가 채운다)

## Comments
