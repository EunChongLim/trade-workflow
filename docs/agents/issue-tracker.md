# 이슈 트래커: 로컬 마크다운

이 저장소의 이슈/PRD는 `.scratch/` 아래 마크다운 파일로 관리합니다. (1인 프로젝트, git remote 없음)

## 규약

- 기능 단위 1개 = 디렉토리 1개: `.scratch/<feature-slug>/`
- PRD 파일: `.scratch/<feature-slug>/PRD.md`
- 구현 이슈: `.scratch/<feature-slug>/issues/<NN>-<slug>.md` (`01`부터 번호)
- Triage 상태는 각 이슈 파일 상단의 `Status:` 라인에 기록 (라벨 문자열은 `triage-labels.md` 참조)
- 코멘트/대화 이력은 파일 하단 `## Comments` 섹션에 추가

## 스킬이 "이슈 트래커에 publish 해라"라고 하면

`.scratch/<feature-slug>/` 아래 새 파일을 생성 (디렉토리 없으면 함께 생성).

## 스킬이 "관련 티켓을 가져와라"라고 하면

지정된 경로의 파일을 읽기. 사용자는 보통 경로 또는 이슈 번호를 직접 알려줌.

## 참고: superpowers spec/plan과의 관계

기존 `docs/superpowers/{specs,plans}/`는 다른 스킬(superpowers)의 산출물이며 그대로 둡니다. 새 작업은 위 규약대로 `.scratch/` 아래에 만들고, 필요하면 superpowers 산출물을 링크로 참조하세요.
