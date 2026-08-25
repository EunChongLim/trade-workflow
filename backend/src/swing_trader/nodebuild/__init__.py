"""노드 빌드 잡 — AI 패널이 요청한 새 노드를 헤드리스 개발 에이전트로 구현하는
파이프라인 (스펙 2026-08-25-ai-node-build-design, ADR 0015).

컴포넌트: boundary(diff 경계 검사) · registry(승인 상태기계·이력) ·
worktree(git 격리) · gates(테스트·린트) · builder(claude -p) · job(오케스트레이션).
"""
