/** 앱 전역 에러 바운더리 (.scratch/product-benchmark/issues/05 C).
 *
 *  기존 ``ResultErrorBoundary``는 **결과 패널만** 감싼다. 그래서 캔버스나
 *  헤더가 죽으면 화면이 통째로 하얘지고 사용자가 할 수 있는 게 없었다.
 *  이 바운더리는 App 바깥에서 그 경우를 받아 다음 행동을 알린다.
 *
 *  중첩은 의도적이다: 결과 패널만 죽었을 땐 안쪽(ResultErrorBoundary)이 먼저
 *  잡아 앱 전체를 내리지 않는다.
 *
 *  ## 왜 [캔버스 초기화]가 있는가 (기능검증 D1 — soft-lock)
 *
 *  크래시 원인이 **로컬에 영속된 드래프트 캔버스 자신**일 수 있다. 그러면
 *  새로고침은 같은 화면을 무한 반복하고, 탈출구는 개발자도구로 localStorage를
 *  지우는 것뿐이었다 — 일반 사용자에게는 앱이 죽은 것과 같다. 게다가 예전
 *  문구는 "새로고침하면 파이프라인이 그대로 돌아온다"고 **약속**했는데, 정확히
 *  그 약속이 깨지는 상황이었다. 그래서 인앱 탈출구를 두고 문구를 사실에 맞췄다.
 *
 *  파괴적 동작이라 확인 단계를 거치며, 지워지는 범위(이 브라우저의 편집 중
 *  캔버스만 · 저장된 워크스페이스는 서버에 그대로)를 그 자리에 명시한다.
 */

import { Component, type ErrorInfo, type ReactNode } from "react";

import styles from "./AppErrorBoundary.module.css";
import { clearDraftCanvas } from "./draft-canvas";

interface Props {
  children: ReactNode;
}

interface State {
  error: Error | null;
  stack: string | null;
  /** [캔버스 초기화] 확인 단계 노출 여부 — 되돌릴 수 없는 동작이라 2단. */
  confirmingReset: boolean;
  /** [에러 상세 복사]의 결과 — 눌렀는데 아무 일도 안 일어나는 것처럼 보이지
   *  않게 (감사 F-10). 클립보드는 브라우저·컨텍스트에 따라 그냥 없거나
   *  거부하는데, 그때 침묵하면 사용자는 복사된 줄 알고 붙여넣기를 시도한다.
   *  SettingsModal의 [복사]가 이미 문구를 띄우는 것과 동작을 맞춘다. */
  copyState: "ok" | "fail" | null;
}

export class AppErrorBoundary extends Component<Props, State> {
  state: State = {
    error: null,
    stack: null,
    confirmingReset: false,
    copyState: null,
  };

  static getDerivedStateFromError(error: Error): Partial<State> {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    this.setState({ stack: info.componentStack ?? null });
    console.error("[AppErrorBoundary]", error, info.componentStack);
  }

  private details(): string {
    const { error, stack } = this.state;
    return [
      `swing-trader 앱 오류`,
      `시각: ${new Date().toISOString()}`,
      `메시지: ${error?.message ?? "(없음)"}`,
      ``,
      error?.stack ?? "(스택 없음)",
      ``,
      `--- 컴포넌트 트리 ---`,
      stack ?? "(없음)",
    ].join("\n");
  }

  private copy = () => {
    const write = navigator.clipboard?.writeText(this.details());
    // 클립보드 API 자체가 없는 환경(비보안 컨텍스트·구형)에서는 undefined다 —
    // 그 경우도 "실패"로 말해 준다. 침묵이 가장 나쁜 결과다.
    if (!write) {
      this.setState({ copyState: "fail" });
      return;
    }
    write.then(
      () => this.setState({ copyState: "ok" }),
      () => this.setState({ copyState: "fail" }),
    );
  };

  /** 확인까지 받은 뒤에만 — 드래프트를 비우고 빈 캔버스로 재기동한다. */
  private resetCanvas = () => {
    clearDraftCanvas();
    window.location.reload();
  };

  render() {
    const { error, stack, confirmingReset, copyState } = this.state;
    if (!error) return this.props.children;

    return (
      <div className={styles.wrap} role="alert">
        <div className={styles.card}>
          <h1 className={styles.title}>앱에 문제가 생겼습니다</h1>
          <p className={styles.lead}>
            먼저 <strong>새로고침</strong>을 눌러 보세요. 편집 중이던 캔버스는 이
            브라우저에 임시 저장돼 있어 <strong>대개는</strong> 복구됩니다.
            <br />
            <strong>같은 화면이 다시 나온다면</strong> 그 임시 캔버스 자체가
            원인입니다 — <strong>[캔버스 초기화]</strong>로 비우면 앱이 다시
            뜹니다.
          </p>
          <p className={styles.message}>{error.message}</p>
          <div className={styles.actions}>
            <button
              type="button"
              className={styles.primary}
              onClick={() => window.location.reload()}
            >
              새로고침
            </button>
            <button
              type="button"
              className={styles.danger}
              onClick={() => this.setState({ confirmingReset: true })}
            >
              캔버스 초기화
            </button>
            <button type="button" className={styles.secondary} onClick={this.copy}>
              에러 상세 복사
            </button>
          </div>

          {copyState !== null && (
            <p
              className={
                copyState === "ok" ? styles.copyOk : styles.copyFail
              }
              role="status"
            >
              {copyState === "ok"
                ? "에러 내용을 복사했어요 — 이슈나 대화에 붙여넣으세요"
                : "복사에 실패했어요 — 아래 [에러 상세]를 펼쳐 직접 선택해 복사하세요"}
            </p>
          )}

          {confirmingReset && (
            <div className={styles.confirm} role="alertdialog" aria-label="캔버스 초기화 확인">
              <p className={styles.confirmLead}>
                <strong>편집 중이던 캔버스를 지웁니다.</strong> 되돌릴 수 없습니다.
              </p>
              <ul className={styles.confirmList}>
                <li>
                  지워짐 — 이 브라우저에 임시 저장된 <strong>편집 중 캔버스</strong>
                  (마지막 저장 이후의 미저장 편집)
                </li>
                <li>
                  안전함 — <strong>저장된 워크스페이스</strong>·실행 이력·설정은
                  서버에 있어 그대로입니다
                </li>
              </ul>
              <div className={styles.actions}>
                <button
                  type="button"
                  className={styles.danger}
                  onClick={this.resetCanvas}
                >
                  초기화하고 새로고침
                </button>
                <button
                  type="button"
                  className={styles.secondary}
                  onClick={() => this.setState({ confirmingReset: false })}
                >
                  취소
                </button>
              </div>
            </div>
          )}
          <details className={styles.details}>
            <summary className={styles.summary}>에러 상세</summary>
            <pre className={styles.stack}>
              {error.stack ?? error.message}
              {stack ? `\n\n--- 컴포넌트 트리 ---${stack}` : ""}
            </pre>
          </details>
        </div>
      </div>
    );
  }
}
