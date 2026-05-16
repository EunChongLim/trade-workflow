import { useMemo, useState } from "react";

import styles from "./StockDetailCardView.module.css";

interface CardRow {
  ticker: string;
  name?: string;
  card: Record<string, Record<string, unknown>>;
}

function toRows(raw: Record<string, unknown>[]): CardRow[] {
  return raw
    .filter((r) => r.card !== null && typeof r.card === "object")
    .map((r) => ({
      ticker: String(r.ticker),
      name: r.name ? String(r.name) : undefined,
      card: r.card as Record<string, Record<string, unknown>>,
    }));
}

const GROUP_LABELS: Record<string, string> = {
  price: "가격",
  fundamental: "기본",
  indicators: "보조지표",
  demand: "수급",
};

const METRIC_LABELS: Record<string, string> = {
  price: "현재가",
  change_pct: "등락률",
  week52_high: "52주 최고",
  week52_low: "52주 최저",
  market_cap: "시가총액",
  volume: "거래량",
  rsi: "RSI",
  foreign_net_buy: "외국인 순매수",
  institution_net_buy: "기관 순매수",
};

const PCT_KEYS = new Set(["change_pct", "rsi"]);
const WON_KEYS = new Set([
  "market_cap",
  "foreign_net_buy",
  "institution_net_buy",
]);

function formatValue(key: string, value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value !== "number") return String(value);
  if (PCT_KEYS.has(key)) {
    const sign = key === "change_pct" && value > 0 ? "+" : "";
    return `${sign}${value.toFixed(2)}${key === "change_pct" ? "%" : ""}`;
  }
  if (WON_KEYS.has(key)) return `${Math.round(value).toLocaleString()}원`;
  return value.toLocaleString(undefined, { maximumFractionDigits: 2 });
}

function metricClass(key: string, value: unknown): string {
  if (typeof value !== "number") return styles.metricValue;
  if (key === "change_pct" || WON_KEYS.has(key)) {
    if (value > 0) return `${styles.metricValue} ${styles.up}`;
    if (value < 0) return `${styles.metricValue} ${styles.down}`;
  }
  return styles.metricValue;
}

function labelFor(key: string): string {
  if (METRIC_LABELS[key]) return METRIC_LABELS[key];
  if (key.startsWith("ma_")) return `${key.slice(3)}일 이평`;
  return key;
}

export function StockDetailCardView({
  rows: rawRows,
}: {
  rows: Record<string, unknown>[];
}) {
  const rows = useMemo(() => toRows(rawRows), [rawRows]);
  // 명시적 선택만 state에 보관. 미선택이거나 결과 갱신으로 ticker가 사라지면
  // 렌더 중 첫 행으로 폴백 — effect 동기화 불필요 ("you might not need an effect").
  const [selectedTicker, setSelectedTicker] = useState<string | null>(null);

  const selected = useMemo(
    () =>
      rows.find((r) => r.ticker === selectedTicker) ?? rows[0] ?? null,
    [rows, selectedTicker],
  );

  if (rows.length === 0) {
    return <p className={styles.message}>(카드 데이터 없음)</p>;
  }

  return (
    <div className={styles.wrap}>
      {rows.length > 1 ? (
        <div className={styles.tickerBar}>
          {rows.map((r) => (
            <button
              key={r.ticker}
              className={
                r.ticker === selected?.ticker
                  ? `${styles.tickerButton} ${styles.tickerButtonActive}`
                  : styles.tickerButton
              }
              onClick={() => setSelectedTicker(r.ticker)}
            >
              {r.name ? `${r.name} (${r.ticker})` : r.ticker}
            </button>
          ))}
        </div>
      ) : null}
      {selected ? <CardBody row={selected} /> : null}
    </div>
  );
}

function CardBody({ row }: { row: CardRow }) {
  const groups = Object.keys(row.card);
  return (
    <div className={styles.card}>
      <div className={styles.cardHeader}>
        <span className={styles.cardTitle}>
          {row.name ? `${row.name} (${row.ticker})` : row.ticker}
        </span>
      </div>
      <div className={styles.groups}>
        {groups.map((g) => {
          const metrics = row.card[g];
          if (metrics === null || typeof metrics !== "object") return null;
          return (
            <section key={g} className={styles.group}>
              <h4 className={styles.groupLabel}>{GROUP_LABELS[g] ?? g}</h4>
              <dl className={styles.metricList}>
                {Object.entries(metrics).map(([k, v]) => (
                  <div key={k} className={styles.metricRow}>
                    <dt className={styles.metricLabel}>{labelFor(k)}</dt>
                    <dd className={metricClass(k, v)}>{formatValue(k, v)}</dd>
                  </div>
                ))}
              </dl>
            </section>
          );
        })}
      </div>
    </div>
  );
}
