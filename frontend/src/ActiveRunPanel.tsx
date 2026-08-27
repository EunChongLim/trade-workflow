/** 지금 도는(혹은 방금 끝난) 백테스트 — `GET /runs/active` 폴링 결과를
 *  그대로 그린다 (Task C2, C1 리뷰 Critical 2건 회신).
 *
 *  배경 실행(Task C1)으로 바뀌면서 채팅 ⏹는 더 이상 도는 계산에 안 닿는다
 *  (agent.py의 턴 취소는 SDK 왕복만 끊을 뿐, 실행은 별도 데몬 스레드다) —
 *  `POST /runs/active/cancel`이 취소의 유일한 경로라 이 패널의 [취소]
 *  버튼이 그리로 직결된다.
 *
 *  과최적화 경고(같은 구간 반복)는 예전엔 `backtest_ran` 행동 카드가
 *  완료와 동시에 들고 왔지만, 지금은 시작(`backtest_started`)과 완료가
 *  갈려 시작 시점엔 `in_sample_repeat` 자체가 아직 존재하지 않는다 —
 *  그래서 여기, 완료 상태(`done`)에서 다시 띄운다. 런 상한이 없는 설계라
 *  이 경고가 유일한 브레이크다 — 조용히 사라지면 안 된다.
 *
 *  상태 3분법(감사 F-5·F-12·F-13): `status="error"`는 실패, 스냅샷이
 *  없거나 `status=null`은 "한 번도 안 돔", 그 사이에 아무것도 못 물어본
 *  적(unknown)을 "안 돈다"로 뭉개지 않는다 — LabView가 폴링 실패를
 *  `LoadFailure`로 넘긴다.
 *
 *  단, `status="error"`인데 마지막으로 알던 스냅샷이 running이면 그 진행
 *  막대(와 [취소] 버튼)를 계속 그린다 — 위에 LoadFailure를 얹어 실패를
 *  숨기지 않을 뿐이다(리뷰 Important 2). 54분짜리 런의 유일한 정지 수단이
 *  일시적 폴링 실패 한 번에 사라지면 안 된다. LabView는 실패해도 마지막
 *  스냅샷을 지우지 않고 들고 있는다 — 그걸 여기서 살려 쓴다.
 */
import { useState } from "react";

import type { ActiveRunSnapshot } from "./api";
import styles from "./ActiveRunPanel.module.css";
import { LoadFailure } from "./LoadFailure";

interface Props {
  /** LabView가 소유한 폴링 조회의 3분법 상태 — "unknown"은 아직 안 물어봄. */
  status: "ok" | "error" | "unknown";
  error?: string;
  snapshot: ActiveRunSnapshot | null;
  /** [취소] 클릭 → `POST /runs/active/cancel`. */
  onCancel: () => Promise<void>;
  /** 종료 바의 ✕ 클릭 → `POST /runs/active/dismiss` — 서버 acknowledge.
   *  running 바에는 절대 안 나온다(그 자리는 [취소]뿐 — 오클릭으로 54분
   *  런의 정지 수단을 가리면 안 된다). */
  onDismiss: () => Promise<void>;
}

/** running 스냅샷 하나를 진행 막대(+[취소])로 그린다 — "ok" 경로와 "폴링은
 *  실패했지만 마지막으로 알던 상태가 running" 경로가 정확히 같은 막대를
 *  그려야 하므로(리뷰 Important 2) 한 곳에 둔다. */
function RunningBar({
  snapshot,
  cancelling,
  onCancel,
}: {
  snapshot: ActiveRunSnapshot;
  cancelling: boolean;
  onCancel: () => void;
}) {
  const p = snapshot.progress;
  const hasCounts = p != null && p.done != null && p.total != null && p.total > 0;
  return (
    // .running 승격(실행현황 UI 스펙) — "얇은 회색 한 줄"이 실행 중을 못
    // 알리던 불만의 절반. accent 틴트+보더는 runItemActive와 같은 시각 언어.
    <div
      className={`${styles.bar} ${styles.running}`}
      role="status"
      aria-label="백테스트 진행"
    >
      <span className={styles.text}>
        <span className={styles.pulseDot} aria-hidden="true" />{" "}
        <code>{snapshot.workspace ?? ""}</code> 백테스트 실행 중
        {p &&
          ` — ${p.phase}${
            p.done != null && p.total != null ? ` (${p.done}/${p.total})` : ""
          } · ${p.elapsed_sec}초`}
        {/* 지금 어느 노드인지 (이슈 06) — 긴 파이프라인에서 "어디까지 왔나"의
            절반은 숫자가 아니라 이 이름이다. */}
        {p?.node_id && ` · ${p.node_id} 노드 처리 중`}
      </span>
      <button
        type="button"
        className={styles.cancelButton}
        onClick={onCancel}
        disabled={cancelling}
      >
        {cancelling ? "취소 중…" : "취소"}
      </button>
      {hasCounts && (
        // 텍스트 숫자와 같은 정보의 시각화(이슈 06) — 한눈에 남은 양을 가늠.
        <div
          className={styles.progressTrack}
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={p.total!}
          aria-valuenow={p.done!}
        >
          <div
            className={styles.progressFill}
            style={{ width: `${(p.done! / p.total!) * 100}%` }}
          />
        </div>
      )}
    </div>
  );
}

/** 종료 바 공용 ✕ — 스타일은 [취소]와 같은 .cancelButton 재사용(새 CSS 0줄).
 *  running 바와는 상호배타라 혼동 여지가 없다(테스트로 고정). */
function DismissX({ onDismiss }: { onDismiss: () => Promise<void> }) {
  return (
    <button
      type="button"
      className={styles.cancelButton}
      onClick={() => void onDismiss()}
      aria-label="닫기"
      title="이 상태 표시 닫기"
    >
      ✕
    </button>
  );
}

export function ActiveRunPanel({
  status,
  error,
  snapshot,
  onCancel,
  onDismiss,
}: Props) {
  const [cancelling, setCancelling] = useState(false);

  // 아직 안 물어봤다 — 대부분의 순간(아무것도 안 돈다)과 시각적으로
  // 구분할 필요가 없다(이 막대 자체가 "볼 것이 있을 때만" 나온다).
  if (status === "unknown") return null;

  function handleCancel(): void {
    setCancelling(true);
    onCancel().finally(() => setCancelling(false));
  }

  if (status === "error") {
    // 마지막으로 알던 스냅샷이 running이면 [취소]를 계속 보여준다 — 폴링
    // 실패 한 번에 54분짜리 런의 유일한 정지 수단이 사라지면 안 된다.
    // 실패 자체는 숨기지 않고 그 위에 얹는다("조회 실패"와 "아무것도 안
    // 돈다"는 여전히 다른 말이어야 한다).
    if (snapshot?.status === "running") {
      return (
        <>
          <LoadFailure what="실행 상태" message={error ?? ""} />
          <RunningBar snapshot={snapshot} cancelling={cancelling} onCancel={handleCancel} />
        </>
      );
    }
    return <LoadFailure what="실행 상태" message={error ?? ""} />;
  }

  // status === "ok"인데 스냅샷이 없거나 한 번도 안 돌았다 — 조용히 빈다.
  if (!snapshot || snapshot.status === null) return null;

  if (snapshot.status === "running") {
    return <RunningBar snapshot={snapshot} cancelling={cancelling} onCancel={handleCancel} />;
  }

  // 종료 스냅샷을 사용자가 ✕로 확인했다 — 화면만 접는다. 사실(에러·결과)은
  // 서버 슬롯에 남아 AI read_run_status가 계속 본다. 새 런이 시작되면
  // acknowledged=False인 새 슬롯이 와 자연히 다시 그린다.
  if (snapshot.acknowledged) return null;

  if (snapshot.status === "done") {
    const repeat = snapshot.result?.in_sample_repeat ?? 0;
    return (
      <div className={styles.bar}>
        <span className={`${styles.text} ${styles.done}`}>
          ✅ <code>{snapshot.workspace ?? ""}</code> 백테스트 완료 — 연구실
          결과가 갱신됐습니다
        </span>
        {repeat >= 2 && (
          // 같은 구간을 반복해 맞추는 것이 AI 자율 실행의 가장 큰 위험이다.
          // 막지 않고 보이게 한다 (연구실 설계 §4) — 런 상한이 없어 이 경고가
          // 유일한 브레이크. 자동 소멸은 없지만 명시적 ✕ 확인으로는 닫힌다.
          <strong className={styles.warnBadge}>
            같은 구간 {repeat}회째 — 과최적화 경고
          </strong>
        )}
        <DismissX onDismiss={onDismiss} />
      </div>
    );
  }

  if (snapshot.status === "error") {
    return (
      <div className={styles.bar}>
        <span className={`${styles.text} ${styles.failed}`}>
          ⚠ <code>{snapshot.workspace ?? ""}</code> 백테스트 실패 —{" "}
          {snapshot.error ?? "원인 미상"}
        </span>
        <DismissX onDismiss={onDismiss} />
      </div>
    );
  }

  // status === "cancelled"
  return (
    <div className={styles.bar}>
      <span className={styles.text}>
        ⏹ <code>{snapshot.workspace ?? ""}</code> 백테스트를 취소했습니다
      </span>
      <DismissX onDismiss={onDismiss} />
    </div>
  );
}
