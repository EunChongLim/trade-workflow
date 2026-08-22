/** 런 A/B 비교 뷰 (.scratch/product-benchmark/issues/08 B).
 *
 *  "A35 on/off", "시황게이트 on/off", "손절 3 vs 5" — 이 저장소의 모든 결론이
 *  두 런의 대조였는데, 그 대조는 전부 사람 머릿속과 메모리 파일에서 이뤄졌다.
 *  이 화면이 그 자리를 데이터로 옮긴다:
 *
 *    ① 지표 3열(A·B·차이)  ② 자본곡선 오버레이  ③ 진단 나란히
 *    ④ 거래 종목 diff       ⑤ **스펙 diff**
 *
 *  ⑤가 핵심이다 — "이 두 런이 정확히 무엇이 달랐나"에 기억이 아니라 스냅샷이
 *  답하는 것이 재현성의 실체이고, "6개월 뒤의 자신" 문제의 진짜 답이다.
 *
 *  계산은 전부 `run-detail.ts` · `spec-diff.ts`(순수 함수, 테스트로 고정)에
 *  있고 여기서는 렌더만 한다. 진단 블록은 이슈 04의 `DiagnosticsView`를
 *  **그대로 재사용**한다(좌우 2단 배치만 이 파일 몫).
 */

import { useMemo, type ReactNode } from "react";

import type { RunRecordDetail } from "./api";
import {
  asExperiment,
  formatNumber,
  formatPct,
  formatPeriod,
  formatPoints,
  isLegacyMetrics,
  type EquityPoint,
} from "./backtest-metrics";
import { DiagnosticsView } from "./DiagnosticsView";
import {
  buildEquityOverlay,
  buildMetricComparison,
  diffTradeTickers,
  type MetricComparisonRow,
  type OverlayPoint,
  type TickerDiffRow,
} from "./run-detail";
import styles from "./RunCompareView.module.css";
import { diffPipelineSpecs, type SpecDiffEntry, type SpecSnapshot } from "./spec-diff";
import type { NodeMeta } from "./types";

export interface RunCompareViewProps {
  a: RunRecordDetail;
  b: RunRecordDetail;
  /** 노드 표시명·파라미터 라벨 출처 (백엔드 등록 정보). */
  library: NodeMeta[];
}

type Summary = Record<string, unknown>;

function summaryOf(detail: RunRecordDetail): Summary | null {
  return detail.trade_summaries[0] ?? null;
}

function metricsOf(detail: RunRecordDetail): Record<string, unknown> | null {
  const m = summaryOf(detail)?.metrics;
  return m && typeof m === "object" ? (m as Record<string, unknown>) : null;
}

function tradesOf(detail: RunRecordDetail): Array<Record<string, unknown>> {
  const t = summaryOf(detail)?.trades;
  return Array.isArray(t) ? (t as Array<Record<string, unknown>>) : [];
}

function curveOf(detail: RunRecordDetail): EquityPoint[] {
  const c = summaryOf(detail)?.equity_curve;
  return Array.isArray(c) ? (c as EquityPoint[]) : [];
}

function hasDiagnostics(detail: RunRecordDetail): boolean {
  const d = summaryOf(detail)?.diagnostics;
  return !!d && typeof d === "object" && Object.keys(d).length > 0;
}

function snapshotOf(detail: RunRecordDetail): SpecSnapshot {
  return { nodes: detail.spec_nodes, edges: detail.spec_edges };
}

/** 이 런의 백테스트 구간 — 백엔드 `backtest_period`와 같은 규칙(trade 노드 params). */
function periodOf(detail: RunRecordDetail): string {
  for (const n of detail.spec_nodes) {
    if (n.type !== "trade") continue;
    const p = (n.params ?? {}) as Record<string, unknown>;
    const start = typeof p.start_date === "string" ? p.start_date : null;
    const end = typeof p.end_date === "string" ? p.end_date : null;
    if (start && end) return formatPeriod(start, end);
  }
  return "—";
}

function fmtAt(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

// ── 값 표기 ────────────────────────────────────────────────────────────────

function formatValue(v: number | null, format: MetricComparisonRow["format"]): string {
  if (v === null) return "—";
  switch (format) {
    case "pct":
      return formatPct(v);
    case "points":
      return formatPoints(v, 2);
    case "count":
      return v.toLocaleString();
    case "days":
      return formatNumber(v, 1);
    default:
      return formatNumber(v, 2);
  }
}

/** 차이 열 — 부호를 **항상** 명시한다(무엇이 늘고 줄었는지가 이 열의 전부). */
function formatDiff(v: number | null, format: MetricComparisonRow["format"]): string {
  if (v === null) return "—";
  const sign = v > 0 ? "+" : "";
  switch (format) {
    case "pct":
    case "points":
      return formatPoints(v, 2);
    case "count":
      return `${sign}${v.toLocaleString()}`;
    case "days":
      return `${sign}${v.toFixed(1)}`;
    default:
      return `${sign}${v.toFixed(2)}`;
  }
}

function signClass(v: number | null): string {
  if (v === null || v === 0) return "";
  return v > 0 ? styles.up : styles.down;
}

// ── 블록 ───────────────────────────────────────────────────────────────────

export function RunCompareView({ a, b, library }: RunCompareViewProps) {
  const metricRows = useMemo(
    () => buildMetricComparison(metricsOf(a), metricsOf(b)),
    [a, b],
  );
  // 곡선도 지표와 같은 자를 쓴다 — v1은 이벤트축 실현 곡선, v2는 일별 MTM.
  // 표가 뺄셈을 거부하는 조합을 차트가 겹쳐 그리면 정직성이 그림에서 새어나간다.
  const aLegacy = useMemo(() => isLegacyMetrics(metricsOf(a)), [a]);
  const bLegacy = useMemo(() => isLegacyMetrics(metricsOf(b)), [b]);
  const mixedLegacy = aLegacy !== bLegacy;
  const overlay = useMemo(
    () => buildEquityOverlay(curveOf(a), curveOf(b), { aLegacy, bLegacy }),
    [a, b, aLegacy, bLegacy],
  );
  const tickerRows = useMemo(
    () => diffTradeTickers(tradesOf(a), tradesOf(b)),
    [a, b],
  );
  const specDiff = useMemo(
    () => diffPipelineSpecs(snapshotOf(a), snapshotOf(b)),
    [a, b],
  );

  return (
    <div className={styles.compare}>
      <div className={styles.identity}>
        <RunCard detail={a} side="A" />
        <RunCard detail={b} side="B" />
      </div>

      <Block title="지표" note="차이 = B − A">
        <MetricTable rows={metricRows} />
      </Block>

      <Block title="자본곡선 오버레이" note="누적수익률(%) · 공통 날짜 축">
        {mixedLegacy && (
          <p className={styles.blockedNote}>
            ⚠ 다른 자로 잰 곡선이라 겹쳐 그리지 않습니다 —{" "}
            <strong>{aLegacy ? "A" : "B"}는 구버전 지표(이벤트축 실현 곡선)</strong>,{" "}
            <strong>{aLegacy ? "B" : "A"}는 일별 MTM 곡선</strong>입니다. 아래
            차트에는 <strong>{aLegacy ? "B" : "A"}만</strong> 그렸습니다. 두 곡선을
            나란히 보려면 구버전 런을 다시 실행하세요.
          </p>
        )}
        {overlay ? (
          <EquityOverlayChart
            a={overlay.a}
            b={overlay.b}
            benchmark={overlay.benchmark}
            benchmarkFrom={overlay.benchmarkFrom}
            minY={overlay.minY}
            maxY={overlay.maxY}
            startDate={overlay.startDate}
            endDate={overlay.endDate}
            excluded={overlay.excluded}
          />
        ) : (
          <p className={styles.empty}>
            자산곡선이 기록되지 않은 런입니다 (일별 곡선 도입 이전 기록이거나
            체결 거래가 없는 런) — 다시 실행하면 곡선이 붙습니다.
          </p>
        )}
      </Block>

      <Block title="진단 나란히" note="퍼널 · 청산 사유 · 손익비 · 분기별">
        <div className={styles.sideBySide}>
          <DiagnosticsPane detail={a} side="A" />
          <DiagnosticsPane detail={b} side="B" />
        </div>
      </Block>

      <Block
        title="거래 종목 diff"
        note={`A만 · B만 · 공통 ${tickerRows.length}종목`}
      >
        <TickerDiffTable rows={tickerRows} />
      </Block>

      <Block title="스펙 diff" note="이 두 런이 정확히 무엇이 달랐나">
        <SpecDiffList
          entries={specDiff.entries}
          identical={specDiff.identical}
          a={a}
          b={b}
          library={library}
        />
      </Block>
    </div>
  );
}

function Block({
  title,
  note,
  children,
}: {
  title: string;
  note?: string;
  children: ReactNode;
}) {
  return (
    <details className={styles.block} open>
      <summary className={styles.blockHeader}>
        {title}
        {note && <span className={styles.headerNote}>{note}</span>}
      </summary>
      <div className={styles.blockBody}>{children}</div>
    </details>
  );
}

function RunCard({ detail, side }: { detail: RunRecordDetail; side: "A" | "B" }) {
  const metrics = metricsOf(detail);
  const experiment = asExperiment(metrics);
  return (
    <div
      className={`${styles.card} ${side === "A" ? styles.cardA : styles.cardB}`}
    >
      <span className={styles.cardTitle}>
        {side} · {fmtAt(detail.at)}
      </span>
      <span className={styles.cardMeta}>기간 {periodOf(detail)}</span>
      <span className={styles.cardMeta}>
        {experiment
          ? `이 캔버스에서 ${experiment.index}번째 백테스트`
          : `run ${detail.run_id}`}
      </span>
      {isLegacyMetrics(metrics) && (
        <span
          className={styles.legacyBadge}
          title="이 런의 지표는 옛 정의(청산일 산술합·실현 기준 MDD·기간 미정규화 샤프)로 계산됐습니다. 새 지표와 섞어 비교하지 마세요."
        >
          구버전 지표
        </span>
      )}
    </div>
  );
}

const BLOCKED_HINT =
  "한쪽이 구버전(metrics v1) 런이라 이 지표는 나란히 놓을 수 없습니다 — v1은 청산 이벤트 산술합, v2는 일별 MTM 곡선 기준이라 같은 이름이어도 다른 자로 잰 값입니다. 비교하려면 그 런을 다시 실행하세요.";

function MetricTable({ rows }: { rows: MetricComparisonRow[] }) {
  return (
    <>
      <table className={styles.table}>
        <thead>
          <tr>
            <th>지표</th>
            <th className={styles.colA}>A</th>
            <th className={styles.colB}>B</th>
            <th>차이 (B − A)</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key} className={r.incomparable ? styles.blocked : undefined}>
              <td>
                {r.hint ? (
                  <span className={styles.hint} title={r.hint}>
                    {r.label}
                  </span>
                ) : (
                  r.label
                )}
              </td>
              <td>{formatValue(r.a, r.format)}</td>
              <td>{formatValue(r.b, r.format)}</td>
              {r.incomparable ? (
                <td>
                  <span className={styles.blockedMark} title={BLOCKED_HINT}>
                    비교 불가
                  </span>
                </td>
              ) : (
                <td className={signClass(r.diff)}>{formatDiff(r.diff, r.format)}</td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
      <p className={styles.note}>
        차이 열의 색은 <strong>부호</strong>만 뜻한다 — 늘어난 게 좋은 지표인지는
        지표마다 다르다(MDD는 0에 가까울수록 낫다). 기간이 다른 두 런은 총수익률
        대신 <strong>CAGR·초과 CAGR</strong>로 읽어야 같은 자가 된다.
      </p>
    </>
  );
}

// 차트 좌표계 — viewBox 100×100에 그리고 CSS로 늘린다(선 굵기는 non-scaling-stroke).
const CHART_W = 100;
const CHART_H = 100;
const CHART_PAD = 2;

function pathOf(
  points: OverlayPoint[],
  minY: number,
  maxY: number,
): string {
  if (points.length === 0) return "";
  const span = maxY - minY;
  const yPix = (y: number) =>
    span > 0
      ? CHART_H - CHART_PAD - ((y - minY) / span) * (CHART_H - 2 * CHART_PAD)
      : CHART_H / 2;
  return points
    .map((p, i) => `${i === 0 ? "M" : "L"}${(p.x * CHART_W).toFixed(2)},${yPix(p.y).toFixed(2)}`)
    .join(" ");
}

function EquityOverlayChart({
  a,
  b,
  benchmark,
  benchmarkFrom,
  minY,
  maxY,
  startDate,
  endDate,
  excluded,
}: {
  a: OverlayPoint[];
  b: OverlayPoint[];
  benchmark: OverlayPoint[];
  benchmarkFrom: "A" | "B" | null;
  minY: number;
  maxY: number;
  startDate: string;
  endDate: string;
  /** 신·구 혼재로 빠진 쪽 — 범례가 없는 선을 있다고 말하지 않게. */
  excluded: "A" | "B" | null;
}) {
  const span = maxY - minY;
  const zeroY =
    span > 0 && minY < 0 && maxY > 0
      ? CHART_H - CHART_PAD - ((0 - minY) / span) * (CHART_H - 2 * CHART_PAD)
      : null;
  return (
    <>
      <div className={styles.legend}>
        {excluded !== "A" && (
          <span className={styles.legendItem}>
            <span className={`${styles.swatch} ${styles.swatchA}`} /> A 자산곡선
          </span>
        )}
        {excluded !== "B" && (
          <span className={styles.legendItem}>
            <span className={`${styles.swatch} ${styles.swatchB}`} /> B 자산곡선
          </span>
        )}
        {benchmark.length > 0 && (
          <span className={styles.legendItem}>
            <span className={`${styles.swatch} ${styles.swatchBenchmark}`} /> 코스피
            (벤치마크 · {benchmarkFrom} 기간)
          </span>
        )}
      </div>
      <svg
        className={styles.chart}
        viewBox={`0 0 ${CHART_W} ${CHART_H}`}
        preserveAspectRatio="none"
        role="img"
        aria-label="A·B 자산곡선 오버레이"
      >
        {zeroY !== null && (
          <line className={styles.zeroLine} x1={0} y1={zeroY} x2={CHART_W} y2={zeroY} />
        )}
        {benchmark.length > 0 && (
          <path className={styles.lineBenchmark} d={pathOf(benchmark, minY, maxY)} />
        )}
        {a.length > 0 && <path className={styles.lineA} d={pathOf(a, minY, maxY)} />}
        {b.length > 0 && <path className={styles.lineB} d={pathOf(b, minY, maxY)} />}
      </svg>
      <div className={styles.axisLabels}>
        <span>{startDate}</span>
        <span>
          {formatPct(minY, 1)} ~ {formatPct(maxY, 1)}
        </span>
        <span>{endDate}</span>
      </div>
    </>
  );
}

function DiagnosticsPane({
  detail,
  side,
}: {
  detail: RunRecordDetail;
  side: "A" | "B";
}) {
  const summary = summaryOf(detail);
  return (
    <div className={styles.sidePane}>
      <div
        className={`${styles.sideTitle} ${
          side === "A" ? styles.sideTitleA : styles.sideTitleB
        }`}
      >
        {side}
      </div>
      {hasDiagnostics(detail) && summary ? (
        <DiagnosticsView rows={[summary]} />
      ) : (
        <p className={styles.empty}>
          진단 데이터가 없는 런입니다 (진단 계측 도입 이전 기록).
        </p>
      )}
    </div>
  );
}

const SIDE_LABEL = {
  "a-only": "A만",
  "b-only": "B만",
  both: "공통",
} as const;

function TickerDiffTable({ rows }: { rows: TickerDiffRow[] }) {
  if (rows.length === 0) {
    return <p className={styles.empty}>양쪽 다 체결된 거래가 없습니다.</p>;
  }
  return (
    <div className={styles.tickerScroll}>
      <table className={styles.table}>
        <thead>
          <tr>
            <th>종목</th>
            <th>구분</th>
            <th className={styles.colA}>A 수익률</th>
            <th className={styles.colB}>B 수익률</th>
            <th>거래수 (A/B)</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr
              key={r.ticker}
              className={
                r.side === "a-only"
                  ? styles.onlyA
                  : r.side === "b-only"
                    ? styles.onlyB
                    : undefined
              }
            >
              <td title={r.ticker}>{r.name ?? r.ticker}</td>
              <td
                className={
                  r.side === "a-only"
                    ? styles.sideTagA
                    : r.side === "b-only"
                      ? styles.sideTagB
                      : styles.sideTagBoth
                }
              >
                {SIDE_LABEL[r.side]}
              </td>
              <td className={signClass(r.aReturn)}>{formatValue(r.aReturn, "pct")}</td>
              <td className={signClass(r.bReturn)}>{formatValue(r.bReturn, "pct")}</td>
              <td>
                {r.aCount} / {r.bCount}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ── 스펙 diff ──────────────────────────────────────────────────────────────

/** 파라미터 값 표기 — 없던 키는 "(없음)"으로, 지어내지 않는다. */
function formatParam(v: unknown): string {
  if (v === undefined) return "(없음)";
  if (v === null) return "null";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

function SpecDiffList({
  entries,
  identical,
  a,
  b,
  library,
}: {
  entries: SpecDiffEntry[];
  identical: boolean;
  a: RunRecordDetail;
  b: RunRecordDetail;
  library: NodeMeta[];
}) {
  const metaByType = useMemo(
    () => new Map(library.map((m) => [m.type, m])),
    [library],
  );
  // 엣지 항목은 id만 들고 오므로 양쪽 스냅샷을 합친 id→type 지도로 라벨을 찾는다.
  const typeById = useMemo(() => {
    const map = new Map<string, string>();
    for (const n of [...a.spec_nodes, ...b.spec_nodes]) map.set(n.id, n.type);
    return map;
  }, [a, b]);

  const nodeLabel = (type: string) => metaByType.get(type)?.display_name ?? type;
  const labelOfId = (id: string) => {
    const type = typeById.get(id);
    return type ? nodeLabel(type) : id;
  };
  const paramLabel = (type: string, key: string) => {
    const prop = metaByType.get(type)?.params_schema?.properties?.[key];
    return prop?.title ?? key;
  };

  if (a.spec_nodes.length === 0 && b.spec_nodes.length === 0) {
    return (
      <p className={styles.empty}>
        두 런 모두 스펙 스냅샷이 없습니다 (스냅샷 기록 이전 런) — 무엇이 달랐는지
        데이터로 답할 수 없습니다.
      </p>
    );
  }
  if (identical) {
    return (
      <p className={styles.identical}>
        스펙 동일 — 기간 또는 데이터만 다릅니다. (같은 정의를 같은 구간에 두 번
        돌렸다면 결과도 같아야 합니다)
      </p>
    );
  }

  return (
    <ul className={styles.specList}>
      {entries.map((e, i) => (
        <li key={i} className={styles.specItem}>
          {renderEntry(e, { nodeLabel, labelOfId, paramLabel })}
        </li>
      ))}
    </ul>
  );
}

function renderEntry(
  e: SpecDiffEntry,
  fmt: {
    nodeLabel: (type: string) => string;
    labelOfId: (id: string) => string;
    paramLabel: (type: string, key: string) => string;
  },
): ReactNode {
  switch (e.kind) {
    case "node-added":
      return (
        <>
          <span className={styles.specAdded}>{`+ ${fmt.nodeLabel(e.nodeType)}`}</span>
          <span className={styles.specNodeId}>{e.nodeId}</span>
        </>
      );
    case "node-removed":
      return (
        <>
          <span className={styles.specRemoved}>{`− ${fmt.nodeLabel(e.nodeType)}`}</span>
          <span className={styles.specNodeId}>{e.nodeId}</span>
        </>
      );
    case "param-changed":
      return (
        <>
          <span className={styles.specChanged}>
            {`${fmt.nodeLabel(e.nodeType)}.${fmt.paramLabel(e.nodeType, e.param)}: ${formatParam(e.before)} → ${formatParam(e.after)}`}
          </span>
          <span className={styles.specNodeId}>{e.nodeId}</span>
        </>
      );
    case "bypass-changed":
      return (
        <>
          <span className={styles.specBypass}>
            {`${fmt.nodeLabel(e.nodeType)}: ${e.before ? "우회 → 활성" : "활성 → 우회"}`}
          </span>
          <span className={styles.specNodeId}>{e.nodeId}</span>
        </>
      );
    case "edge-added":
      return (
        <span className={styles.specAdded}>
          {`+ 연결 추가: ${fmt.labelOfId(e.source)} → ${fmt.labelOfId(e.target)}${e.target_port ? ` (${e.target_port})` : ""}`}
        </span>
      );
    case "edge-removed":
      return (
        <span className={styles.specRemoved}>
          {`− 연결 삭제: ${fmt.labelOfId(e.source)} → ${fmt.labelOfId(e.target)}${e.target_port ? ` (${e.target_port})` : ""}`}
        </span>
      );
  }
}
