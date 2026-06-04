"""슬라이스 4 후속 — 가설 in-process 백테스트 실행 + 메트릭 출력.

용법:
    .venv/Scripts/python.exe scripts/run_hypothesis_backtest.py [--name claude/h1-breakout-momentum] [--start 2024-01-01] [--end 2024-03-31]

기본: 가설 1(돌파 모멘텀), 2024-01-01 ~ 2024-03-31 (3개월 시범).
캐시 콜드 시 KIS rate-limit 준수하며 OHLCV 수집 — 수 분~수십 분 소요 가능.
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)

from swing_trader.data_sources import CachedDataSource, KisDataSource  # noqa: E402
from swing_trader.data_sources.dart import DartDisclosureSource  # noqa: E402
from swing_trader.llm import ClaudeIssueJudge  # noqa: E402
from swing_trader.nodes import ExecutionContext, Pipeline  # noqa: E402
from swing_trader.nodes.library import register_all_nodes  # noqa: E402
from swing_trader.workspaces import WorkspaceStore  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", default="claude/h1-breakout-momentum")
    parser.add_argument("--start", default="2024-01-01")
    parser.add_argument("--end", default="2024-03-31")
    args = parser.parse_args()

    namespace, name = args.name.split("/", 1)

    register_all_nodes()
    cache_dir = Path(".cache")
    base = KisDataSource.from_env(cache_dir)
    data_source = CachedDataSource(base, cache_dir=cache_dir)

    store = WorkspaceStore(cache_dir / "workspaces")
    ws = store.get(namespace, name)
    if ws is None:
        print(f"워크스페이스 부재: {args.name}", file=sys.stderr)
        return 1

    # 시범 기간으로 override
    spec = ws.spec.model_copy(deep=True)
    for n in spec.nodes:
        if n.type == "trade":
            n.params["start_date"] = args.start
            n.params["end_date"] = args.end

    print(f"▶ 백테스트 시작: {args.name} ({args.start} ~ {args.end})")
    print(f"  spec: {len(spec.nodes)} nodes, {len(spec.edges)} edges")
    print()

    context = ExecutionContext(
        data_source=data_source,
        disclosure_source=DartDisclosureSource(cache_dir),
        issue_judge=ClaudeIssueJudge(cache_dir / "issue_judge"),
    )
    try:
        result = Pipeline(spec).run(context)
    except Exception as e:
        print(f"\n✗ 실행 실패: {type(e).__name__}: {e}", file=sys.stderr)
        traceback.print_exc()
        return 1

    print("\n=== 노드별 결과 행 수 ===")
    for nid, rows in result.node_results.items():
        print(f"  {nid:15s} → {len(rows)} rows")

    print("\n=== Terminal 노드 (백테스트 출력) ===")
    for term_id in result.terminal_node_ids:
        rows = result.node_results.get(term_id, [])
        print(f"\n▶ {term_id} — {len(rows)} 거래")
        if not rows:
            print("  (거래 없음 — 발굴 기간/조건 재검토)")
            continue
        first = rows[0]
        if "metrics" in first and isinstance(first["metrics"], dict):
            print("\n  📊 메트릭:")
            for k, v in first["metrics"].items():
                if isinstance(v, float):
                    print(f"    {k:18s}: {v:.4f}")
                else:
                    print(f"    {k:18s}: {v}")
        print("\n  거래 샘플 (첫 5건):")
        for r in rows[:5]:
            # entry/exit 핵심 필드만
            sample = {
                k: r.get(k)
                for k in [
                    "ticker",
                    "name",
                    "entry_date",
                    "entry_price",
                    "exit_date",
                    "exit_price",
                    "exit_reason",
                    "return_pct",
                ]
                if k in r
            }
            print(f"    {json.dumps(sample, ensure_ascii=False, default=str)}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
