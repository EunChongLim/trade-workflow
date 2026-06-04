"""DART(전자공시) open API 어댑터 — ⑥ LLM 이슈 노드용 공시 소스 (6a).

KIS(시세)와 별개 외부 소스 (설계문서 §3.3). corpCode 매핑 + 주요사항보고서 조회.
"""

from .source import DartDisclosureSource

__all__ = ["DartDisclosureSource"]
