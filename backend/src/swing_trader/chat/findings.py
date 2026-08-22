"""검증 기록 열람 — ADR + CONTEXT (연구실 설계 §3).

이 저장소의 가장 비싼 실패가 "책·데이터로 결론 난 방법론을 그럴듯한 일반론이
덮었고 사용자가 잡아냈다"(2026-06 '추세화' 사건)였다. AI에게 실험 주도권을
주면 그 사고가 재발할 자리가 여기다. 그래서 AI가 **제안 전에 읽을 수 있는
통로**를 연다.

화이트리스트다 — 저장소의 아무 파일이나 읽는 도구가 아니다. 이름으로만
지목할 수 있고 경로 조작은 거부한다.
"""

from __future__ import annotations

import re
from pathlib import Path

# 문서 이름 — ADR 번호(4자리) 또는 CONTEXT. 경로 구분자·상위 참조가 낄 자리가 없다.
_NAME = re.compile(r"^[A-Za-z0-9_-]+$")


class FindingsReader:
    def __init__(self, *, docs_root: Path, context_file: Path) -> None:
        self._adr_dir = Path(docs_root) / "adr"
        self._context = Path(context_file)

    def _entries(self) -> list[tuple[str, Path]]:
        out: list[tuple[str, Path]] = []
        if self._context.exists():
            out.append(("CONTEXT", self._context))
        if self._adr_dir.is_dir():
            out.extend((p.stem, p) for p in sorted(self._adr_dir.glob("*.md")))
        return out

    @staticmethod
    def _title(path: Path) -> str:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("# "):
                return line[2:].strip()
        return path.stem

    def list(self) -> list[dict]:
        return [{"name": name, "title": self._title(p)} for name, p in self._entries()]

    def read(self, doc: str) -> dict:
        """정확한 이름 우선, 없으면 유일한 접두 일치. 접두가 여럿과 겹치면 거부한다.

        도구의 존재 이유가 "이미 반증된 걸 다시 제안하지 않게 하는 것"인데,
        접두 일치가 임의로 하나를 골라 돌려주면 그럴듯하지만 틀린 ADR을
        진짜인 양 건네는 꼴이다(예: "0"이 0001을 조용히 가리키는 것). 그래서
        모호하면 후보 이름을 그대로 나열해 모델이 다시 정확히 지목하게 한다.
        """
        if not _NAME.fullmatch(doc):
            raise ValueError(f"문서 이름 {doc!r}은 [A-Za-z0-9_-]+ 형식이어야 한다")
        entries = self._entries()
        for name, path in entries:
            if name == doc:
                return {"name": name, "title": self._title(path),
                        "body": path.read_text(encoding="utf-8")}
        candidates = [(name, path) for name, path in entries if name.startswith(doc)]
        if len(candidates) > 1:
            names = ", ".join(name for name, _ in candidates)
            raise ValueError(
                f"문서 이름 {doc!r}이 여럿과 일치한다 — 정확한 이름을 지정하라: {names}"
            )
        if len(candidates) == 1:
            name, path = candidates[0]
            return {"name": name, "title": self._title(path),
                    "body": path.read_text(encoding="utf-8")}
        raise ValueError(f"문서 {doc!r}을 찾을 수 없다")
