/** 연구실 — 대화가 주인공이고, 그래프와 결과가 대화를 따라 붙는다.
 *
 *  오른쪽은 "거울"이다: [실험 목록]에서 런을 고르면 여기가 그 대상으로
 *  바뀐다. `LabView` 자신은 채팅 상태도, 지금 캔버스가 뭘 들고 있는지도
 *  모른다 — 왼쪽(대화)과 그래프는 슬롯으로만 받는다 (Task 8 설계).
 *
 *  실험 목록은 새 엔드포인트가 아니라 `GET /run-history` — `RunHistoryModal`과
 *  같은 소스를 App이 그대로 물려준다(R1). 런 선택 시 지표·진단에 필요한
 *  상세는 `getRunRecord`로 여기서 직접 읽는다 — `RunHistoryModal.openDetail`과
 *  같은 API, 새 백엔드 코드 없음.
 */
import { useEffect, useMemo, useState, type ReactNode } from "react";

import { getRunRecord, type RunHistoryItem, type RunRecordDetail } from "./api";
import { BacktestMetricsView } from "./BacktestMetricsView";
import { DiagnosticsView } from "./DiagnosticsView";
import { LoadFailure } from "./LoadFailure";
import styles from "./LabView.module.css";

/** 조회 상태 3분법 — 조종석과 같은 규약(감사 F-5·F-12·F-13). "실패"·"없음"·
 *  "아직 조회한 적 없음"을 한 값으로 뭉개지 않는다. */
export type SectionStatus = "ok" | "error" | "unknown";

/** 실험 목록 한 줄 — `GET /run-history` 응답과 완전히 같은 모양(R1). */
export type LabRun = RunHistoryItem;

type DetailState =
  | { status: "unknown" }
  | { status: "ok"; detail: RunRecordDetail }
  | { status: "error"; message: string };

const DETAIL_UNKNOWN: DetailState = { status: "unknown" };

type Pane = "metrics" | "diagnostics" | "runs";

interface Props {
  /** 이 캔버스의 실험 목록 — App이 `GET /run-history`로 채운다. */
  runs: LabRun[];
  runsStatus: SectionStatus;
  runsError?: string;
  /** 지금 오른쪽 거울이 가리키는 런. */
  selectedRun: LabRun | null;
  runCountThisSession?: number;
  /** 대화 — 내용은 App(캔버스 키 스레드)이 결정한다. */
  chatSlot?: ReactNode;
  /** 지금 캔버스의 그래프(읽기전용 PipelineCanvas 등) — 내용은 App이 결정한다. */
  graphSlot?: ReactNode;
  onSelectRun?: (runId: string) => void;
}

export function LabView({
  runs,
  runsStatus,
  runsError,
  selectedRun,
  runCountThisSession = 0,
  chatSlot,
  graphSlot,
  onSelectRun,
}: Props) {
  const [pane, setPane] = useState<Pane>("metrics");
  const [detailState, setDetailState] = useState<DetailState>(DETAIL_UNKNOWN);

  // 선택된 런이 바뀌면 상세를 "아직 모름"으로 되돌린다 — 렌더 중 조정
  // (useState로 이전 값과 비교; ref는 렌더 중 못 읽는다, react-hooks/refs)
  // 이라 useEffect 본문에서 동기 setState를 호출하지 않는다
  // (set-state-in-effect 규칙, App.tsx의 같은 관례). 실제 fetch는 아래
  // effect가 맡는다.
  const [selectedRunIdSeen, setSelectedRunIdSeen] = useState<string | null>(
    selectedRun?.run_id ?? null,
  );
  if (selectedRunIdSeen !== (selectedRun?.run_id ?? null)) {
    setSelectedRunIdSeen(selectedRun?.run_id ?? null);
    setDetailState(DETAIL_UNKNOWN);
  }

  // 선택된 런이 바뀌면 상세(거래 요약·진단)를 새로 읽는다 — 스레드 전환 시
  // stale 응답을 버리는 관례는 RunHistoryModal·ChatPanel과 동일. setState는
  // .then/.catch 안에서만 — 위 render-time 조정이 이미 "아직 모름"으로
  // 되돌려 둔 뒤라 effect 본문에는 fetch만 남는다.
  useEffect(() => {
    if (!selectedRun) return;
    let cancelled = false;
    getRunRecord(selectedRun.run_id)
      .then((detail) => {
        if (cancelled) return;
        setDetailState({ status: "ok", detail });
      })
      .catch((e: Error) => {
        if (cancelled) return;
        setDetailState({ status: "error", message: e.message });
      });
    return () => {
      cancelled = true;
    };
  }, [selectedRun]);

  // BacktestMetricsView·DiagnosticsView는 `rows: Record<string, unknown>[]`를
  // 받는다(런 상세의 trade_summaries[0] 한 장) — RunHistoryModal의
  // detailMetricsRows와 같은 모양.
  const rows = useMemo(
    () =>
      detailState.status === "ok" && detailState.detail.trade_summaries.length > 0
        ? [detailState.detail.trade_summaries[0]]
        : [],
    [detailState],
  );

  return (
    <div className={styles.lab} role="region" aria-label="연구실">
      <section className={styles.chatColumn} aria-label="대화">
        {chatSlot}
      </section>
      <section className={styles.mirrorColumn} aria-label="지금 논의 중인 워크플로우">
        <header className={styles.mirrorHeader}>
          <span>지금 논의 중인 워크플로우</span>
          {/* 제한이 아니라 관측이다 — 실행 횟수 상한을 두지 않기로 했으므로
              (연구실 설계 §1), 무엇이 벌어지는지 보이기만 한다. */}
          <span className={styles.counter}>이번 대화 실행 {runCountThisSession}회</span>
        </header>
        <div className={styles.graph}>{graphSlot}</div>
        <nav className={styles.paneTabs} aria-label="결과 보기 전환">
          <button
            type="button"
            className={`${styles.paneTab}${pane === "metrics" ? ` ${styles.paneTabActive}` : ""}`}
            onClick={() => setPane("metrics")}
            aria-current={pane === "metrics" ? "page" : undefined}
          >
            지표
          </button>
          <button
            type="button"
            className={`${styles.paneTab}${pane === "diagnostics" ? ` ${styles.paneTabActive}` : ""}`}
            onClick={() => setPane("diagnostics")}
            aria-current={pane === "diagnostics" ? "page" : undefined}
          >
            진단
          </button>
          <button
            type="button"
            className={`${styles.paneTab}${pane === "runs" ? ` ${styles.paneTabActive}` : ""}`}
            onClick={() => setPane("runs")}
            aria-current={pane === "runs" ? "page" : undefined}
          >
            실험 목록
          </button>
        </nav>
        <div className={styles.pane}>
          {/* 상태 3분법 — 조종석과 같은 규약. "실패"와 "없음"과 "아직"을
              화면이 가르지 못하면 조종석 PRD가 잡아낸 결함이 재발한다.
              unknown은 **"아직 조회한 적 없음"**이지 "아직 실행한 적 없음"이
              아니다 — 조회가 진행 중인 동안 "실행한 적 없다"고 말하면 그건
              아직 모르면서 세상에 대한 주장을 하는 것이다(리뷰 Minor 1). */}
          {runsStatus === "unknown" && (
            <p className={styles.empty}>
              아직 불러오지 않았습니다 — 대화로 백테스트를 요청해 보세요.
            </p>
          )}
          {runsStatus === "error" && (
            <LoadFailure what="실험 목록" message={runsError ?? ""} />
          )}
          {runsStatus === "ok" && runs.length === 0 && (
            <p className={styles.empty}>실험이 없습니다.</p>
          )}
          {runsStatus === "ok" && runs.length > 0 && pane === "runs" && (
            <ul className={styles.runList}>
              {runs.map((r) => (
                <li key={r.run_id}>
                  <button
                    type="button"
                    className={`${styles.runItem}${
                      selectedRun?.run_id === r.run_id ? ` ${styles.runItemActive}` : ""
                    }`}
                    onClick={() => onSelectRun?.(r.run_id)}
                  >
                    {r.experiment_index}번째 · {r.at}
                    {r.in_sample_repeat >= 2 && ` · 같은 구간 ${r.in_sample_repeat}회째`}
                  </button>
                </li>
              ))}
            </ul>
          )}
          {runsStatus === "ok" && runs.length > 0 && pane !== "runs" && !selectedRun && (
            <p className={styles.empty}>
              [실험 목록]에서 런을 골라 보세요 — 대화 중 AI가 백테스트를 돌리면
              여기가 그 런을 가리키도록 골라 둘 수 있습니다.
            </p>
          )}
          {runsStatus === "ok" && selectedRun && pane !== "runs" && (
            <>
              {detailState.status === "unknown" && (
                <p className={styles.empty}>런 상세를 불러오는 중…</p>
              )}
              {detailState.status === "error" && (
                <LoadFailure what="런 상세" message={detailState.message} />
              )}
              {detailState.status === "ok" &&
                pane === "metrics" &&
                (rows.length === 0 ? (
                  <p className={styles.empty}>
                    체결된 거래가 없는 런이라 지표가 없습니다.
                  </p>
                ) : (
                  <BacktestMetricsView rows={rows} />
                ))}
              {detailState.status === "ok" && pane === "diagnostics" && (
                <DiagnosticsView rows={rows} />
              )}
            </>
          )}
        </div>
      </section>
    </div>
  );
}
