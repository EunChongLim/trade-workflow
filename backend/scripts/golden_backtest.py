"""S3a 골든 픽스처 — 엔진 봉 일반화(S3b)의 회귀 기준선 (설계문서 §③ S3).

시드 2종(sizing-v1 · 6layer-v1, 2024 Q1 전시장)을 **캐시 전용** 결정성
하네스로 실행해 결과 전문을 캡처하고, 리팩터 후 같은 실행이 **비트 단위
동일**한지 검증한다. 골든 없이 S3b 착수 금지.

캐시 전용 = KIS HTTP가 한 번이라도 발생하면 즉시 실패(_RaisingClient) —
콜드 캐시의 라이브 fetch는 실행마다 다른 데이터를 가져올 수 있어(미확정 봉
경계 등) 기준선이 흔들린다. 실패는 "캐시를 먼저 덥히라"는 신호다.

용법 (cd backend):
    uv run python scripts/golden_backtest.py capture   # 기준선 생성 + 즉시 재실행 결정성 검증
    uv run python scripts/golden_backtest.py verify    # 리팩터 후 비트 동일 검증
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from dotenv import load_dotenv  # noqa: E402

_BACKEND = Path(__file__).resolve().parents[1]
load_dotenv(_BACKEND / ".env", override=False)

from swing_trader.data_sources import CachedDataSource, KisDataSource  # noqa: E402
from swing_trader.data_sources.dart import DartDisclosureSource  # noqa: E402
from swing_trader.llm import ClaudeIssueJudge  # noqa: E402
from swing_trader.nodes import ExecutionContext, Pipeline, PipelineSpec  # noqa: E402
from swing_trader.nodes.library import register_all_nodes  # noqa: E402

_SPECS_DIR = _BACKEND / "tests" / "golden" / "specs"
_RESULTS_DIR = _BACKEND / "tests" / "golden" / "results"
_SEEDS = ["sizing-v1", "6layer-v1"]


class _RaisingClient:
    """캐시 전용 가드 — HTTP 시도 = 결정성 위반으로 즉시 실패."""

    def get(self, path: str, tr_id: str, params: dict) -> dict:
        raise RuntimeError(
            f"골든 런은 캐시 전용인데 KIS HTTP가 필요했다: {tr_id} {params} — "
            "해당 구간 캐시를 먼저 덥힌 뒤 다시 실행하라"
        )


class _CachingDartFetcher:
    """DART 공시 목록의 하네스 전용 디스크 캐시.

    제품의 DartDisclosureSource는 공시 *목록*을 캐시하지 않는다(판단 캐시만,
    ADR 0009) — 매 실행 live 호출이라 골든 결정성이 DART 가용성에 묶이고,
    실제로 재실행 중 opendart 타임아웃으로 캡처가 깨졌다(2026-08-25). 골든은
    "같은 입력"이 절대 조건이므로 (corp, 구간) 키로 목록을 굳힌다. 캐시 파일은
    커밋 — 이후 verify는 DART 없이도 돈다. (제품 쪽 목록 캐시 도입은 별도
    백로그 — 하네스가 제품 동작을 바꾸지 않는다.)
    """

    def __init__(self, live, cache_path: Path):
        self._live = live
        self._path = cache_path
        try:
            self._store: dict = json.loads(cache_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, json.JSONDecodeError):
            self._store = {}
        self.misses = 0

    def __call__(self, corp_code: str, start, end) -> list[dict]:
        key = f"{corp_code}:{start.isoformat()}:{end.isoformat()}"
        if key in self._store:
            return self._store[key]
        items = self._live(corp_code, start, end)
        self.misses += 1
        self._store[key] = items
        self._path.write_text(
            json.dumps(self._store, ensure_ascii=False, sort_keys=True),
            encoding="utf-8",
        )
        return items


def _run_one(name: str) -> dict:
    raw = json.loads((_SPECS_DIR / f"{name}.json").read_text(encoding="utf-8"))
    spec = PipelineSpec.model_validate(raw["spec"])
    cache_dir = _BACKEND / ".cache"
    data_source = CachedDataSource(
        KisDataSource(_RaisingClient(), cache_dir=cache_dir), cache_dir=cache_dir
    )
    dart = DartDisclosureSource(cache_dir)
    dart_cache = _CachingDartFetcher(
        dart._fetch_list_live, _BACKEND / "tests" / "golden" / "dart_list_cache.json"
    )
    dart._list_fetcher = dart_cache
    context = ExecutionContext(
        data_source=data_source,
        disclosure_source=dart,
        issue_judge=ClaudeIssueJudge(cache_dir / "issue_judge"),
    )
    t0 = time.monotonic()
    result = Pipeline(spec).run(context)
    elapsed = time.monotonic() - t0
    payload = {
        "terminal_node_ids": result.terminal_node_ids,
        "node_row_counts": {
            nid: len(rows) for nid, rows in sorted(result.node_results.items())
        },
        "terminals": {
            tid: result.node_results.get(tid, [])
            for tid in result.terminal_node_ids
        },
    }
    print(f"  {name}: {elapsed:.1f}s, terminals="
          f"{ {t: len(r) for t, r in payload['terminals'].items()} }")
    return payload


def _canonical(payload: dict) -> str:
    return json.dumps(
        payload, ensure_ascii=False, sort_keys=True, default=str, indent=1
    )


def _first_diff(a: str, b: str) -> str:
    for i, (ca, cb) in enumerate(zip(a, b)):
        if ca != cb:
            lo = max(0, i - 120)
            return f"offset {i}:\n  golden: …{a[lo:i + 120]}…\n  now   : …{b[lo:i + 120]}…"
    return f"길이 차이: golden={len(a)} now={len(b)}"


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "verify"
    selected = sys.argv[2:] or _SEEDS
    register_all_nodes()
    _RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    ok = True
    for name in selected:
        golden_path = _RESULTS_DIR / f"{name}.json"
        if mode == "capture":
            print(f"▶ capture {name}")
            first = _canonical(_run_one(name))
            print(f"▶ capture 재실행 (결정성 검증) {name}")
            second = _canonical(_run_one(name))
            if first != second:
                print(f"✗ {name}: 연속 2회 실행이 서로 다르다 — 결정성 위반\n"
                      f"{_first_diff(first, second)}")
                ok = False
                continue
            golden_path.write_text(first, encoding="utf-8")
            print(f"✓ {name}: 결정성 확인, 골든 저장 ({len(first):,} bytes)")
        else:
            print(f"▶ verify {name}")
            if not golden_path.exists():
                print(f"✗ {name}: 골든 부재 — capture 먼저")
                ok = False
                continue
            golden = golden_path.read_text(encoding="utf-8")
            now = _canonical(_run_one(name))
            if golden == now:
                print(f"✓ {name}: 골든과 비트 단위 동일")
            else:
                print(f"✗ {name}: 골든과 다름!\n{_first_diff(golden, now)}")
                ok = False
    print("\n" + ("✅ PASS" if ok else "❌ FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
