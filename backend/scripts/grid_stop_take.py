"""손절/익절 % 그리드 백테스트 — 손익비 탐색.

눌림 타점(claude/jeonhwang-watchlist-sizing-v1) 베이스. 청산 노드(liquidation_signal)의
stop/take_profit_pct만 그리드로 바꿔 손익비를 탐색한다. 발굴·타점·퇴출·비중은 동일 —
손절/익절 단일 변수. 베이스 (3%,5%)가 sizing-v1 백테스트(-3.97%)를 재현하면 그리드가
정확하다는 검증이 된다.

용법:
    .venv/Scripts/python.exe scripts/grid_stop_take.py [--start 2023-01-01] [--end 2024-12-31]
"""

from __future__ import annotations

import argparse
import sys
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

# (손절, 익절) — 손절은 책 범위 3~5%, 익절은 책충실 5%부터 확대 7·10%까지.
GRID: list[tuple[float, float]] = [
    (0.03, 0.05),  # 베이스 = sizing-v1 (검증용)
    (0.04, 0.05),
    (0.05, 0.05),
    (0.03, 0.07),
    (0.05, 0.07),
    (0.05, 0.10),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default="2023-01-01")
    parser.add_argument("--end", default="2024-12-31")
    args = parser.parse_args()

    register_all_nodes()
    cache_dir = Path(".cache")
    base = KisDataSource.from_env(cache_dir)
    ds = CachedDataSource(base, cache_dir=cache_dir)
    store = WorkspaceStore(cache_dir / "workspaces")
    ws = store.get("claude", "jeonhwang-watchlist-sizing-v1")
    if ws is None:
        print("시드 부재: claude/jeonhwang-watchlist-sizing-v1", file=sys.stderr)
        return 1

    ctx = ExecutionContext(
        data_source=ds,
        disclosure_source=DartDisclosureSource(cache_dir),
        issue_judge=ClaudeIssueJudge(cache_dir / "issue_judge"),
    )

    print(f"손절/익절 그리드 — sizing-v1 (눌림) · {args.start} ~ {args.end}\n")
    header = (
        f"{'손절':>4} {'익절':>4} | {'capital':>9} {'승률':>6} "
        f"{'거래':>4} {'손절:익절':>9} {'payoff':>6}"
    )
    print(header)
    print("-" * len(header))

    for stop, take in GRID:
        spec = ws.spec.model_copy(deep=True)
        for n in spec.nodes:
            if n.type == "liquidation_signal":
                n.params["stop_loss_pct"] = stop
                n.params["take_profit_pct"] = take
            if n.type == "trade":
                n.params["stop_loss_pct"] = stop
                n.params["take_profit_pct"] = take
                n.params["start_date"] = args.start
                n.params["end_date"] = args.end

        result = Pipeline(spec).run(ctx)
        rows = (
            result.node_results.get(result.terminal_node_ids[0], [])
            if result.terminal_node_ids
            else []
        )
        if not rows:
            print(f"{stop:>4.0%} {take:>4.0%} | (거래 없음)")
            continue

        m = rows[0].get("metrics", {})
        diag = rows[0].get("diagnostics", {})
        eb = diag.get("exit_breakdown", {})
        sl = eb.get("stop_loss", {}).get("count", 0)
        tp = eb.get("take_profit", {}).get("count", 0)
        payoff = diag.get("payoff", {}).get("payoff_ratio", 0.0)
        cap = m.get("capital_return", 0.0)
        win = m.get("win_rate", 0.0)
        tc = m.get("trade_count", 0)
        print(
            f"{stop:>4.0%} {take:>4.0%} | {cap:>+8.2%} {win:>6.1%} "
            f"{tc:>4} {sl:>4}:{tp:<4} {payoff:>6.2f}"
        )

    return 0


if __name__ == "__main__":
    sys.exit(main())
