"""가설 3 (과매도 반등) 워크플로우 깊은 분석.

다운로드받은 PipelineResult JSON을 파싱해 메트릭 외 추가 통계 추출:
- 종목별 빈도
- exit_reason별 평균 score_volume / hold_days / return
- score_volume × return_pct 상관 (시그널 효과 검증)
- 연도별 (2024 vs 2025) 성과 분리
- equity_curve MDD trough 시점
- 가장 큰 win / loss

재실행 가능 — 가설 4·5번도 같은 형식으로 받아 비교.
"""

from __future__ import annotations

import json
import statistics
import sys
from collections import Counter
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: analyze_h3.py <path-to-result-json>")
        sys.exit(1)
    json_path = Path(sys.argv[1])
    with json_path.open(encoding="utf-8") as f:
        data = json.load(f)

    trades = data["node_results"]["bt"]
    print(f"=== 파일 ===")
    print(f"  {json_path.name}")
    print(f"\n=== 기본 ===")
    print(f"  총 거래: {len(trades)}건")
    print(f"  terminal_node_ids: {data['terminal_node_ids']}")
    print(f"  node_results keys: {list(data['node_results'].keys())}")

    metrics = trades[0]["metrics"]
    print(f"\n=== 메트릭 ===")
    for k, v in metrics.items():
        if isinstance(v, float):
            print(f"  {k}: {v:.4f}")
        else:
            print(f"  {k}: {v}")

    # 종목별 빈도
    ticker_counts = Counter(t["ticker"] for t in trades)
    name_by_ticker = {t["ticker"]: t["name"] for t in trades}
    print(f"\n=== 종목 빈도 (top 10, 중복 진입) ===")
    for ticker, count in ticker_counts.most_common(10):
        print(f"  {ticker} {name_by_ticker[ticker]}: {count}회")
    print(f"  고유 종목 수: {len(ticker_counts)}개 / 총 {len(trades)}건")

    # 동적 score 컬럼 감지 (가설별로 score_volume / score_momentum / score_demand 등 다름)
    score_col = next(
        (k for k in trades[0].keys() if k.startswith("score_")),
        None,
    )

    # Exit reason 분리 통계
    print(f"\n=== Exit reason별 통계 (score_col={score_col}) ===")
    for reason in ["stop_loss", "take_profit", "time"]:
        subset = [t for t in trades if t["exit_reason"] == reason]
        if not subset:
            continue
        avg_score = (
            statistics.mean(t[score_col] for t in subset) if score_col else float("nan")
        )
        avg_hold = statistics.mean(t["hold_days"] for t in subset)
        avg_ret = statistics.mean(t["return_pct"] for t in subset)
        print(
            f"  {reason} ({len(subset)}건): "
            f"avg_score={avg_score:.1f} avg_hold={avg_hold:.2f}일 "
            f"avg_return={avg_ret*100:.3f}%"
        )

    # Score vs return 상관 (시그널 효과 검증)
    scores = [t[score_col] for t in trades] if score_col else []
    returns = [t["return_pct"] for t in trades]
    mean_s = statistics.mean(scores)
    mean_r = statistics.mean(returns)
    cov = sum((s - mean_s) * (r - mean_r) for s, r in zip(scores, returns)) / len(scores)
    var_s = statistics.variance(scores)
    var_r = statistics.variance(returns)
    if score_col and var_s > 0 and var_r > 0:
        corr = cov / (var_s**0.5 * var_r**0.5)
        print(f"\n=== {score_col} × return_pct (시그널 효과) ===")
        print(f"  Pearson correlation: {corr:.4f}")
        print(f"  {score_col} 범위: {min(scores):.1f} ~ {max(scores):.1f} (평균 {mean_s:.1f})")
        # score 분위수별 평균 수익률
        sorted_by_score = sorted(trades, key=lambda t: t[score_col])
        n = len(sorted_by_score)
        quartiles = [sorted_by_score[i * n // 4 : (i + 1) * n // 4] for i in range(4)]
        for i, q in enumerate(quartiles):
            if q:
                qs = statistics.mean(t[score_col] for t in q)
                qr = statistics.mean(t["return_pct"] for t in q)
                print(f"  Q{i+1} (score 평균 {qs:.1f}): avg_return {qr*100:.3f}% ({len(q)}건)")

    # 연도별 성과
    trades_2024 = [t for t in trades if t["entry_date"].startswith("2024")]
    trades_2025 = [t for t in trades if t["entry_date"].startswith("2025")]
    print(f"\n=== 연도별 성과 ===")
    for year, ts in [("2024", trades_2024), ("2025", trades_2025)]:
        if not ts:
            continue
        wins = [t for t in ts if t["return_pct"] > 0]
        win_rate = len(wins) / len(ts)
        avg_ret = statistics.mean(t["return_pct"] for t in ts)
        sl = sum(1 for t in ts if t["exit_reason"] == "stop_loss")
        tp = sum(1 for t in ts if t["exit_reason"] == "take_profit")
        tm = sum(1 for t in ts if t["exit_reason"] == "time")
        print(
            f"  {year} ({len(ts)}건): "
            f"win_rate {win_rate*100:.1f}% avg_return {avg_ret*100:.3f}% "
            f"손절 {sl}/익절 {tp}/time {tm}"
        )

    # Equity curve MDD trough
    equity_curve = trades[0]["capital_curve"]
    mdd_trough = min(equity_curve, key=lambda p: p["drawdown"])
    final_equity = equity_curve[-1]["equity"]
    peak_equity = max(p["equity"] for p in equity_curve)
    print(f"\n=== Equity curve ===")
    print(f"  첫 거래일(첫 entry): {trades[0]['entry_date']}")
    print(f"  마지막 거래일(last exit): {trades[-1]['exit_date']}")
    print(f"  Peak equity: {peak_equity:.0f}원")
    print(f"  최저 drawdown: {mdd_trough['date']} drawdown={mdd_trough['drawdown']*100:.2f}% equity={mdd_trough['equity']:.0f}원")
    print(f"  Final equity: {final_equity:.0f}원 (시작 1,000,000원)")

    # 가장 큰 win / loss
    sorted_by_ret = sorted(trades, key=lambda t: t["return_pct"])
    print(f"\n=== 극단치 ===")
    print(f"  Worst loss:")
    for t in sorted_by_ret[:3]:
        print(
            f"    {t['ticker']} {t['name']} {t['entry_date']}→{t['exit_date']}: "
            f"{t['return_pct']*100:.2f}% ({t['exit_reason']}) pnl={t['pnl']:.0f}원"
        )
    print(f"  Best win:")
    for t in sorted_by_ret[-3:]:
        print(
            f"    {t['ticker']} {t['name']} {t['entry_date']}→{t['exit_date']}: "
            f"{t['return_pct']*100:.2f}% ({t['exit_reason']}) pnl={t['pnl']:.0f}원"
        )


if __name__ == "__main__":
    main()
