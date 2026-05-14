# CLAUDE.md

이 저장소에서 작업하는 Claude/AI 에이전트가 지켜야 할 규칙과 진입점.

**도메인 컨텍스트**: [CONTEXT.md](CONTEXT.md)
**구현 계획 / 다음 작업**: [docs/implementation-plan.md](docs/implementation-plan.md)

## Agent skills

### Issue tracker

이 저장소는 이슈/PRD를 `.scratch/<feature-slug>/` 아래 마크다운 파일로 관리합니다. 자세한 규약은 [docs/agents/issue-tracker.md](docs/agents/issue-tracker.md).

### Triage labels

`needs-triage` / `needs-info` / `ready-for-agent` / `ready-for-human` / `wontfix` 다섯 가지 표준 라벨을 그대로 사용합니다. 매핑 표는 [docs/agents/triage-labels.md](docs/agents/triage-labels.md).

### Domain docs

단일 컨텍스트 저장소: 루트의 `CONTEXT.md` + `docs/adr/`. 사용 규칙은 [docs/agents/domain.md](docs/agents/domain.md).
