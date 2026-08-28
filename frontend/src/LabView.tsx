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
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import {
  cancelActiveRun,
  dismissActiveRun,
  getActiveRun,
  getRunRecord,
  type ActiveRunSnapshot,
  type RunHistoryItem,
  type RunRecordDetail,
} from "./api";
import { ActiveRunPanel } from "./ActiveRunPanel";
import { BacktestMetricsView } from "./BacktestMetricsView";
import { DiagnosticsView } from "./DiagnosticsView";
import { LoadFailure } from "./LoadFailure";
import styles from "./LabView.module.css";

// 실행 상태 폴링 주기 — 완료 확인이 몇 초 늦어도 무해하고(Task C1 진행
// 콜백 자체가 2초 스로틀), 1인용 로컬 앱에 부담 없는 간격.
const ACTIVE_RUN_POLL_MS = 2000;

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
  /** `GET /runs/active`를 조회·폴링할지 — App이 `tab === "lab"`일 때만 true로
   *  준다. 안 보이는 탭에서까지 폴링하면 1인용 로컬 앱이 서버를 계속
   *  두드리게 된다(설계 제약). */
  showActiveRun?: boolean;
  /** 폴링이 running → 종료(done/error/cancelled) 전환을 실제로 목격했을 때만
   *  한 번 호출된다(재진입 시 이미 끝나 있던 상태는 "새로 끝남"이 아니다).
   *  App은 이걸로 실험 목록을 새로고침(+done이면 그 런을 선택)한다. */
  onRunCompleted?: (snapshot: ActiveRunSnapshot) => void;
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
  showActiveRun = false,
  onRunCompleted,
}: Props) {
  const [pane, setPane] = useState<Pane>("metrics");
  const [detailState, setDetailState] = useState<DetailState>(DETAIL_UNKNOWN);
  // 폰 폭에서 어느 열을 보여줄지 (모바일 원격 접속 스펙) — CSS가 루트의
  // data-mobile-pane으로 반대쪽 열을 숨긴다. 데스크톱에선 탭바가 CSS로
  // 숨고 두 열이 모두 렌더되므로 이 상태는 화면에 영향이 없다 — 컴포넌트가
  // 뷰포트 폭을 알 필요가 없는 이유.
  const [mobilePane, setMobilePane] = useState<"chat" | "mirror">("chat");

  // ── 지금 도는 백테스트 (Task C1/C2) ──────────────────────────────────────
  // 채팅 액션(backtest_started)은 시작만 알린다 — 진행·완료·과최적화 경고는
  // 여기, GET /runs/active 폴링에서 나온다(ADR: 결과가 턴 밖에서 나오므로
  // 조회도 턴 밖에서 한다). showActiveRun이 꺼지면(연구실 탭 밖) 즉시 멈춘다.
  const [activeRun, setActiveRun] = useState<ActiveRunSnapshot | null>(null);
  const [activeRunStatus, setActiveRunStatus] = useState<SectionStatus>(
    "unknown",
  );
  const [activeRunError, setActiveRunError] = useState<string | undefined>(
    undefined,
  );
  // 취소 결과를 화면에 드러낸다(리뷰 Minor) — cancelActiveRun()의 반환은
  // true(취소함)/false(취소할 게 없음=이미 끝났거나 애초에 안 돎)뿐이라,
  // 아무 말도 안 하면 "취소했다"와 "이미 끝나서 취소할 게 없었다"가 화면에서
  // 똑같아 보인다. 재조회가 결국 진짜 상태를 보여주므로 해롭진 않지만,
  // 그 사이 사용자가 헷갈리지 않도록 한 줄 남긴다.
  const [cancelNotice, setCancelNotice] = useState<string | null>(null);
  const onRunCompletedRef = useRef(onRunCompleted);
  useEffect(() => {
    onRunCompletedRef.current = onRunCompleted;
  });
  // 마지막으로 "완료를 이미 알린" job_id — 폴링 이펙트 자신(아래)이
  // showActiveRun/runCountThisSession이 바뀔 때마다 통째로 다시 돌아 지역
  // sawRunning이 매번 false로 리셋되므로, 빠른 런(첫 폴링이 이미 done인
  // 경우)은 sawRunning만으로는 "새로 끝남"을 못 잡는다(리뷰 sweep 4) —
  // 이 ref는 컴포넌트 스코프라 이펙트가 다시 돌아도 살아남는다. undefined는
  // "이 컴포넌트가 아직 한 번도 관찰한 적 없음"이라 재진입 시 이미 끝나
  // 있던 상태를 "방금 끝남"으로 잘못 알리지 않는다(기존 계약 유지).
  const lastTerminalJobIdRef = useRef<string | null | undefined>(undefined);
  // handleCancelActiveRun(아래)이 쓰는 가드 — 폴링 이펙트의 지역 `cancelled`와
  // 같은 목적이지만, 그건 이펙트 클로저 안에만 있어 이펙트 밖의 콜백에서
  // 쓸 수 없다. 탭을 벗어나면(showActiveRun이 꺼지면) true가 된다(리뷰
  // sweep 5) — [취소] 클릭 직후 탭을 떠나도 뒤늦게 도착하는
  // getActiveRun() 응답이 이미 버려둔 상태 위에 다시 쓰지 않는다.
  const leftTabRef = useRef(!showActiveRun);
  useEffect(() => {
    leftTabRef.current = !showActiveRun;
  }, [showActiveRun]);

  // showActiveRun이 꺼지면(연구실을 벗어남) 들고 있던 상태를 버린다 — 다음에
  // 켜지면 새로 물어본다. 렌더 중 조정(useState로 이전 값과 비교 — set-state-
  // in-effect 규칙 회피, 위 selectedRunIdSeen과 같은 관례) — effect 안에서
  // 동기 setState를 부르지 않는다.
  const [showActiveRunSeen, setShowActiveRunSeen] = useState(showActiveRun);
  if (showActiveRunSeen !== showActiveRun) {
    setShowActiveRunSeen(showActiveRun);
    if (!showActiveRun) {
      setActiveRunStatus("unknown");
      setActiveRun(null);
      setActiveRunError(undefined);
      setCancelNotice(null);
    }
  }

  // 새 실행이 시작되면(runCountThisSession 증가) 이전 취소 안내를 지운다
  // (이슈 05) — "취소할 백테스트가 없습니다"가 새 실행에 대한 말처럼 남으면
  // 안 된다. 렌더 중 조정(위 showActiveRunSeen과 같은 관례).
  const [runCountSeen, setRunCountSeen] = useState(runCountThisSession);
  if (runCountSeen !== runCountThisSession) {
    setRunCountSeen(runCountThisSession);
    setCancelNotice(null);
  }

  // runCountThisSession을 deps에 넣는 이유(리뷰 Important 회신): 이 effect의
  // deps가 showActiveRun뿐이면, **이미 연구실 탭에 있는 상태에서 시작된 런**은
  // 폴링이 재개되지 않는다 — 첫 조회가 status:null을 받은 뒤로는 재예약이
  // 없어 타이머가 죽어 있고, backtest_started(App의 handleBacktestStarted)는
  // 이 카운터만 올릴 뿐 폴링을 직접 깨우지 않기 때문이다. 채팅이 연구실 탭
  // 안에 붙어 있어 "AI에게 시켜 놓고 지켜본다"가 오히려 주 흐름이라, 이
  // 카운터가 오르는 매 순간을 폴링 재시작 신호로 겸용한다(App이 이미
  // backtest_started마다 올려 주던 값 — 전용 nudge를 새로 만들 필요가 없다).
  useEffect(() => {
    if (!showActiveRun) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    // 이번 마운트 동안 실제로 running을 목격했는가 — 그래야 다음 종료
    // 전환이 "방금 끝남"이다. 탭 재진입 때 이미 끝나 있던 상태(예: 다른
    // 탭에서 완료됨)까지 "완료 콜백"으로 다시 부르면 실험 목록을 쓸데없이
    // 새로고침한다.
    let sawRunning = false;

    const poll = (): void => {
      getActiveRun()
        .then((snap) => {
          if (cancelled) return;
          setActiveRun(snap);
          setActiveRunStatus("ok");
          setActiveRunError(undefined);
          if (snap.status === "running") {
            sawRunning = true;
            timer = setTimeout(poll, ACTIVE_RUN_POLL_MS);
            return;
          }
          // 종료(done/error/cancelled) 또는 애초에 안 돎(status=null) —
          // 재조회를 예약하지 않는다("아무것도 안 돌 때 폴링을 멈춘다").
          // "새로 끝남"인지는 두 신호 중 하나로 판단한다: 이번 이펙트
          // 인스턴스 안에서 running을 실제로 목격했거나(sawRunning),
          // job_id가 지금까지 관찰해 온 것과 달라졌을 때(리뷰 sweep 4 —
          // backtest_started 직후 첫 폴링이 이미 done인 빠른 런은 running을
          // 한 번도 못 보므로 sawRunning만으론 못 잡는다). 이 컴포넌트가
          // 아직 한 번도 관찰한 적 없으면(undefined) 재진입 때 이미 끝나
          // 있던 상태를 "방금 끝남"으로 잘못 부르지 않는다(기존 계약).
          const firstObservationEver = lastTerminalJobIdRef.current === undefined;
          const isNewCompletion =
            sawRunning ||
            (!firstObservationEver && snap.job_id !== lastTerminalJobIdRef.current);
          lastTerminalJobIdRef.current = snap.job_id;
          sawRunning = false;
          if (isNewCompletion) {
            onRunCompletedRef.current?.(snap);
          }
        })
        .catch((e: Error) => {
          if (cancelled) return;
          setActiveRunStatus("error");
          setActiveRunError(e.message);
          // 폴링 실패는 재시도하지 않는다 — 명시적 재진입(탭을 다시 봄)이
          // 다음 기회다(가치 약한 자동 재시도 거부, 이 저장소 관례).
        });
    };
    poll();

    return () => {
      cancelled = true;
      if (timer !== null) clearTimeout(timer);
    };
    // runCountThisSession — 이미 탭에 있는 채로 새 backtest_started가 와도
    // (카운터가 오르면) effect를 다시 돌려 즉시 재조회한다(위 주석).
  }, [showActiveRun, runCountThisSession]);

  const handleCancelActiveRun = useCallback((): Promise<void> => {
    setCancelNotice(null);
    return cancelActiveRun()
      .then((cancelled) => {
        // 폴링 이펙트의 지역 `cancelled`와 같은 목적의 가드 — [취소]를 누른
        // 직후 탭을 떠나면(showActiveRun이 꺼지면) 뒤늦게 도착하는
        // getActiveRun() 응답이 이미 "탭을 벗어남"으로 되돌려 둔 상태 위에
        // 다시 쓰면 안 된다(리뷰 sweep 5).
        if (leftTabRef.current) return undefined;
        if (!cancelled) {
          setCancelNotice(
            "취소할 백테스트가 없습니다 — 이미 끝났을 수 있어요.",
          );
        }
        return getActiveRun();
      })
      .then((snap) => {
        if (leftTabRef.current || !snap) return;
        setActiveRun(snap);
        setActiveRunStatus("ok");
        setActiveRunError(undefined);
      })
      .catch(() => {
        // 재조회 실패(취소 자체가 아니라)는 조용히 무시 — 다음 폴링이 실제
        // 상태를 보여준다.
      });
  }, []);

  // 종료 바의 ✕(닫기) — 서버 acknowledge 후 재조회 1회. 낙관적 로컬 갱신을
  // 하지 않는 이유: 새 런 시작과 경합해 404였을 수 있고, 그때 재조회는
  // running 스냅샷을 돌려줘 진행 막대가 그대로 남는다(경합 안전).
  // leftTabRef 가드는 handleCancelActiveRun과 동일(리뷰 sweep 5 재발 방지).
  const handleDismissActiveRun = useCallback((): Promise<void> => {
    return dismissActiveRun()
      .then(() => {
        if (leftTabRef.current) return undefined;
        return getActiveRun();
      })
      .then((snap) => {
        if (leftTabRef.current || !snap) return;
        setActiveRun(snap);
        setActiveRunStatus("ok");
        setActiveRunError(undefined);
      })
      .catch(() => {
        // dismiss/재조회 실패는 조용히 무시 — 바가 남아 있을 뿐이고, 다음
        // 명시적 재진입이 기회다(cancel과 같은 관례).
      });
  }, []);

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
    <div
      className={styles.lab}
      role="region"
      aria-label="연구실"
      data-mobile-pane={mobilePane}
    >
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
        <ActiveRunPanel
          status={activeRunStatus}
          error={activeRunError}
          snapshot={activeRun}
          onCancel={handleCancelActiveRun}
          onDismiss={handleDismissActiveRun}
        />
        {cancelNotice && <p className={styles.cancelNotice}>{cancelNotice}</p>}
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
          {/* 실행 중 안내 (실행현황 UI 스펙) — 사용자가 pane을 보는 바로 그
              자리에서 위 진행 막대를 가리킨다. 데이터는 지우지 않는다: 이전
              런 결과는 실행 중 비교 대상으로 정당하고, 비우면 "없음"과 "새
              게 오는 중"을 뭉갠다(3분법). */}
          {activeRun?.status === "running" && (
            <p className={styles.runningNotice}>
              ● 백테스트 실행 중 — 진행은 위 진행 막대에서. 아래는 이전 런의
              결과입니다.
            </p>
          )}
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
          {/* 첫 런이 도는 중에 "없다"고 단정하지 않는다(3분법 보정) — 곧
              생길 실험을 위 안내 줄이 이미 말하고 있다. */}
          {runsStatus === "ok" &&
            runs.length === 0 &&
            activeRun?.status !== "running" && (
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
                    {/* workspace ≠ origin = 이 캔버스의 대화에서 시켜 다른
                        캔버스(ai/*)에서 돈 대리 실행 (이슈 09). 순번은 그
                        캔버스의 것이라 여기선 오해를 부른다 — 출처를 말한다. */}
                    {r.origin != null && r.origin !== r.workspace
                      ? `AI 실행 · ${r.workspace ?? "?"} · ${r.at}`
                      : `${r.experiment_index}번째 · ${r.at}`}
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
      {/* 폰 전용 하단 탭 — 데스크톱에선 CSS가 통째로 숨긴다(2열이 이미 다
          보이므로). 채팅 입력창을 온전히 쓰는 메신저 UX가 목적이라 [대화]가
          기본이다 (모바일 원격 접속 스펙). */}
      <nav className={styles.mobileNav} aria-label="모바일 화면 전환">
        <button
          type="button"
          className={`${styles.mobileNavTab}${
            mobilePane === "chat" ? ` ${styles.mobileNavTabActive}` : ""
          }`}
          onClick={() => setMobilePane("chat")}
          aria-current={mobilePane === "chat" ? "page" : undefined}
        >
          대화
        </button>
        <button
          type="button"
          className={`${styles.mobileNavTab}${
            mobilePane === "mirror" ? ` ${styles.mobileNavTabActive}` : ""
          }`}
          onClick={() => setMobilePane("mirror")}
          aria-current={mobilePane === "mirror" ? "page" : undefined}
        >
          결과
        </button>
      </nav>
    </div>
  );
}
