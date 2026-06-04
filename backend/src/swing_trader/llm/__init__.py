"""LLM 판단 어댑터 — claude -p 기반 (ADR 0009).

판단기(``ClaudeIssueJudge``)는 데이터소스가 아닌 별 관심사라 별도 패키지.
"""

from .judge import ClaudeIssueJudge

__all__ = ["ClaudeIssueJudge"]
