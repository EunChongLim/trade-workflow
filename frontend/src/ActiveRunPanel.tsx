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
}

export function ActiveRunPanel({ status, error, snapshot, onCancel }: Props) {
  const [cancelling, setCancelling] = useState(false);

  // 아직 안 물어봤다 — 대부분의 순간(아무것도 안 돈다)과 시각적으로
  // 구분할 필요가 없다(이 막대 자체가 "볼 것이 있을 때만" 나온다).
  if (status === "unknown") return null;

  if (status === "error") {
    return <LoadFailure what="실행 상태" message={error ?? ""} />;
  }

  // status === "ok"인데 스냅샷이 없거나 한 번도 안 돌았다 — 조용히 빈다.
  if (!snapshot || snapshot.status === null) return null;

  function handleCancel(): void {
    setCancelling(true);
    onCancel().finally(() => setCancelling(false));
  }

  if (snapshot.status === "running") {
    const p = snapshot.progress;
    return (
      <div className={styles.bar} role="status" aria-label="백테스트 진행">
        <span className={styles.text}>
          🔄 <code>{snapshot.workspace ?? ""}</code> 백테스트 실행 중
          {p &&
            ` — ${p.phase}${
              p.done != null && p.total != null ? ` (${p.done}/${p.total})` : ""
            } · ${p.elapsed_sec}초`}
        </span>
        <button
          type="button"
          className={styles.cancelButton}
          onClick={handleCancel}
          disabled={cancelling}
        >
          {cancelling ? "취소 중…" : "취소"}
        </button>
      </div>
    );
  }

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
          // 유일한 브레이크.
          <strong className={styles.warnBadge}>
            같은 구간 {repeat}회째 — 과최적화 경고
          </strong>
        )}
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
      </div>
    );
  }

  // status === "cancelled"
  return (
    <div className={styles.bar}>
      <span className={styles.text}>
        ⏹ <code>{snapshot.workspace ?? ""}</code> 백테스트를 취소했습니다
      </span>
    </div>
  );
}
