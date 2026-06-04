"""6a 라이브 검증 — DartDisclosureSource.get_disclosures 실제 DART 호출.

.env DART_API_KEY로 corpCode 매핑 + 삼성/하이닉스 2024 주요사항보고서 조회.
fake가 아닌 진짜 어댑터 경로(build_corp_index 다운로드·캐시 + list.json 페이지네이션).
"""

from datetime import date
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / "backend" / ".env")

from swing_trader.data_sources.dart.source import DartDisclosureSource  # noqa: E402

cache = Path(__file__).resolve().parents[2] / "backend" / ".cache" / "dart"
src = DartDisclosureSource(cache)
df = src.get_disclosures(
    ["005930", "000660"], date(2024, 1, 1), date(2024, 12, 31)
)
print(f"{len(df)} disclosures (삼성전자·SK하이닉스 2024 주요사항보고서)")
print(df.to_string(max_colwidth=40))
