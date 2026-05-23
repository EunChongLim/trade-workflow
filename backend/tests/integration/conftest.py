"""통합 매트릭스 픽스처 — 실 KIS DataSource 의존.

`.scratch/filter-node-e2e/issues/01-filter-lookahead-cutoff-harness.md` 참조.
모집단·캘린더는 session scope로 KIS 콜드 1회 fetch (후속 캐시 hit).
"""

from __future__ import annotations

import os
import random
from datetime import date
from pathlib import Path

import pytest
from dotenv import load_dotenv

# backend/.env 우선 — KIS_DATA_*/KRX_* 비밀 값 로드.
# main.py와 동일 패턴; 이미 셸 env 설정 시 유지(override=False).
load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)


# 통합 매트릭스가 ticker 집합 diff를 수집하는 module-level collector.
# pytest_sessionfinish hook이 이 리스트로 report.md를 생성한다.
_FINDINGS: list[dict] = []


@pytest.fixture(scope="session")
def data_source():
    """main.py와 동일한 KIS+Cached 셋업 — backend/.cache/ 디스크 캐시 공유."""
    from swing_trader.data_sources import CachedDataSource, KisDataSource

    cache_dir = Path(__file__).resolve().parents[2] / ".cache"
    base = KisDataSource.from_env(cache_dir)
    return CachedDataSource(base, cache_dir=cache_dir)


@pytest.fixture(scope="session")
def population_tickers(data_source) -> list[str]:
    """ADR 0004 표준 KOSPI200 근사 레시피 — `전체 시장` + `시가총액 규모(대형+중형)`.

    .mst 마스터 기반(KIS HTTP 호출 0회) — 빠르고 결정적.
    """
    all_t = data_source.get_all_tickers(include_kosdaq=True)
    sizes = data_source.get_market_cap_size(all_t["ticker"].tolist())
    keep = sizes[sizes["cap_size"].isin(["large", "mid"])]["ticker"].tolist()
    return keep


@pytest.fixture(scope="session")
def cutoff_dates(data_source) -> list[date]:
    """2022-01-01 ~ 2022-05-31 영업일에서 시드 고정 무작위 10일자."""
    bdays = data_source.get_business_days(date(2022, 1, 1), date(2022, 5, 31))
    rng = random.Random(42)
    return sorted(rng.sample(bdays, k=10))


@pytest.fixture(scope="session", autouse=True)
def _findings_reset():
    """매 session 시작 시 collector 초기화."""
    _FINDINGS.clear()
    yield


def record_finding(
    filter_type: str,
    cutoff_date: date,
    full_only: set[str],
    cutoff_only: set[str],
) -> None:
    """매트릭스 테스트가 diff 발견 시 호출. session 끝에 report.md로 모음."""
    _FINDINGS.append(
        {
            "filter": filter_type,
            "cutoff_date": cutoff_date.isoformat(),
            "full_only": sorted(full_only),
            "cutoff_only": sorted(cutoff_only),
        }
    )


def krx_auth_available() -> bool:
    return bool(os.getenv("KRX_ID")) and bool(os.getenv("KRX_PW"))


@pytest.fixture(scope="session")
def lookahead_report():
    """매트릭스 테스트가 종료될 때 `.scratch/filter-node-e2e/report.md`를 출력.

    fixture finalize 훅이라 매트릭스 테스트가 *실제로 실행된 경우*에만 동작 —
    일반 unit run은 fixture를 안 쓰니 report.md를 건드리지 않는다.
    """
    yield  # setup: 매트릭스가 record_finding으로 _FINDINGS에 추가

    report_path = (
        Path(__file__).resolve().parents[3]
        / ".scratch"
        / "filter-node-e2e"
        / "report.md"
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)

    if not _FINDINGS:
        body = (
            "# Filter look-ahead 매트릭스 — PASS\n\n"
            "이 세션의 모든 (필터 × cutoff_date) 케이스에서 cutoff DataSource와 "
            "full DataSource의 결과 ticker 집합이 동일했다 — 코드 경로상 look-ahead 누설이 "
            "관측되지 않았다.\n"
        )
    else:
        lines = [
            "# Filter look-ahead 매트릭스 — FAIL\n\n",
            f"총 {len(_FINDINGS)} 건의 (필터 × cutoff_date) 케이스에서 ",
            "ticker 집합 diff가 관측됐다 — 1번 원칙 위반 후보. ",
            "각 항목은 `.scratch/<filter-name>-lookahead/`로 트리아지해 후속.\n\n",
            "| 필터 | cutoff_date | full_only (개수) | cutoff_only (개수) |\n",
            "|---|---|---|---|\n",
        ]
        for f in _FINDINGS:
            lines.append(
                f"| `{f['filter']}` | {f['cutoff_date']} | "
                f"{len(f['full_only'])} | {len(f['cutoff_only'])} |\n"
            )
        lines.append("\n## 상세\n\n")
        for f in _FINDINGS:
            lines.append(
                f"### `{f['filter']}` @ {f['cutoff_date']}\n\n"
                f"- full_only: {f['full_only']}\n"
                f"- cutoff_only: {f['cutoff_only']}\n\n"
            )
        body = "".join(lines)

    report_path.write_text(body, encoding="utf-8")
