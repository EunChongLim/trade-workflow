import { useEffect, useMemo, useRef, useState } from "react";
import {
  CandlestickSeries,
  HistogramSeries,
  LineSeries,
  createChart,
  createSeriesMarkers,
  type IChartApi,
  type ISeriesApi,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";

import styles from "./CandleChartView.module.css";

export interface OhlcvPoint {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  [maKey: string]: string | number | null;
}

interface TickerRow {
  ticker: string;
  name?: string;
  ohlcv: OhlcvPoint[];
  entry_date?: string | null;
  exit_date?: string | null;
  entry_price?: number | null;
  exit_price?: number | null;
}

const MA_COLORS = ["#2962ff", "#ff6d00", "#9c27b0", "#00897b", "#c2185b"];

function toRows(raw: Record<string, unknown>[]): TickerRow[] {
  return raw
    .filter((r) => Array.isArray(r.ohlcv))
    .map((r) => ({
      ticker: String(r.ticker),
      name: r.name ? String(r.name) : undefined,
      ohlcv: r.ohlcv as OhlcvPoint[],
      entry_date: typeof r.entry_date === "string" ? r.entry_date : null,
      exit_date: typeof r.exit_date === "string" ? r.exit_date : null,
      entry_price: typeof r.entry_price === "number" ? r.entry_price : null,
      exit_price: typeof r.exit_price === "number" ? r.exit_price : null,
    }));
}

function dateToTime(d: string): UTCTimestamp {
  return (new Date(d + "T00:00:00Z").getTime() / 1000) as UTCTimestamp;
}

function maKeysFromSeries(ohlcv: OhlcvPoint[]): string[] {
  if (ohlcv.length === 0) return [];
  return Object.keys(ohlcv[0])
    .filter((k) => k.startsWith("ma_"))
    .sort((a, b) => Number(a.slice(3)) - Number(b.slice(3)));
}

export function CandleChartView({ rows: rawRows }: { rows: Record<string, unknown>[] }) {
  const rows = useMemo(() => toRows(rawRows), [rawRows]);
  const [selectedTicker, setSelectedTicker] = useState<string | null>(
    rows[0]?.ticker ?? null,
  );

  // 명시 선택이 없으면(목록이 마운트 후 채워진 경우 등) 첫 종목으로 폴백.
  // effect+setState 대신 렌더 중 파생 — 동작은 기존과 동일.
  const effectiveTicker = selectedTicker ?? rows[0]?.ticker ?? null;

  const selected = useMemo(
    () => rows.find((r) => r.ticker === effectiveTicker) ?? null,
    [rows, effectiveTicker],
  );

  if (rows.length === 0) {
    return <p className={styles.message}>(차트 데이터 없음)</p>;
  }

  return (
    <div className={styles.wrap}>
      {rows.length > 1 ? (
        <div className={styles.tickerBar}>
          {rows.map((r) => (
            <button
              key={r.ticker}
              className={
                r.ticker === effectiveTicker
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
      {selected ? (
        <ChartCanvas key={selected.ticker} row={selected} />
      ) : null}
    </div>
  );
}

function ChartCanvas({ row }: { row: TickerRow }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const chart = createChart(container, {
      autoSize: true,
      layout: {
        background: { color: "#ffffff" },
        textColor: "#1a1a1a",
      },
      grid: {
        vertLines: { color: "#f0f0f2" },
        horzLines: { color: "#f0f0f2" },
      },
      rightPriceScale: { borderColor: "#e5e5e7" },
      timeScale: { borderColor: "#e5e5e7", timeVisible: false },
    });
    chartRef.current = chart;

    const candle = chart.addSeries(CandlestickSeries, {
      upColor: "#d32f2f",
      downColor: "#1976d2",
      borderUpColor: "#d32f2f",
      borderDownColor: "#1976d2",
      wickUpColor: "#d32f2f",
      wickDownColor: "#1976d2",
      priceScaleId: "right",
    });
    candle.setData(
      row.ohlcv.map((p) => ({
        time: dateToTime(p.date),
        open: p.open,
        high: p.high,
        low: p.low,
        close: p.close,
      })),
    );

    // 이평선
    const maKeys = maKeysFromSeries(row.ohlcv);
    maKeys.forEach((key, idx) => {
      const line: ISeriesApi<"Line"> = chart.addSeries(LineSeries, {
        color: MA_COLORS[idx % MA_COLORS.length],
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: true,
        title: key.toUpperCase(),
      });
      line.setData(
        row.ohlcv
          .filter((p) => typeof p[key] === "number")
          .map((p) => ({
            time: dateToTime(p.date),
            value: p[key] as number,
          })),
      );
    });

    // 거래량 (별도 pane: pane index 1)
    const volume = chart.addSeries(
      HistogramSeries,
      {
        priceFormat: { type: "volume" },
        priceScaleId: "",
      },
      1,
    );
    volume.setData(
      row.ohlcv.map((p) => ({
        time: dateToTime(p.date),
        value: p.volume,
        color: p.close >= p.open ? "#d32f2f44" : "#1976d244",
      })),
    );

    // 거래 마커 (entry/exit)
    const markers: {
      time: Time;
      position: "aboveBar" | "belowBar";
      color: string;
      shape: "arrowUp" | "arrowDown";
      text: string;
    }[] = [];
    if (row.entry_date) {
      markers.push({
        time: dateToTime(row.entry_date),
        position: "belowBar",
        color: "#d32f2f",
        shape: "arrowUp",
        text: row.entry_price !== null ? `매수 ${row.entry_price}` : "매수",
      });
    }
    if (row.exit_date) {
      markers.push({
        time: dateToTime(row.exit_date),
        position: "aboveBar",
        color: "#1976d2",
        shape: "arrowDown",
        text: row.exit_price !== null ? `청산 ${row.exit_price}` : "청산",
      });
    }
    if (markers.length > 0) {
      createSeriesMarkers(candle, markers);
    }

    chart.timeScale().fitContent();

    return () => {
      chart.remove();
      chartRef.current = null;
    };
  }, [row]);

  return (
    <div className={styles.chartWrap}>
      <div className={styles.chartHeader}>
        <span className={styles.chartTitle}>
          {row.name ? `${row.name} (${row.ticker})` : row.ticker}
        </span>
        {row.entry_date && row.exit_date ? (
          <span className={styles.tradeBadge}>
            {row.entry_date} → {row.exit_date}
          </span>
        ) : null}
      </div>
      <div ref={containerRef} className={styles.chart} />
    </div>
  );
}
