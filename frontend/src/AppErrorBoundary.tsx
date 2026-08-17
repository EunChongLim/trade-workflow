/** 앱 전역 에러 바운더리 (.scratch/product-benchmark/issues/05 C).
 *
 *  기존 ``ResultErrorBoundary``는 **결과 패널만** 감싼다. 그래서 캔버스나
 *  헤더가 죽으면 화면이 통째로 하얘지고 사용자가 할 수 있는 게 없었다.
 *  이 바운더리는 App 바깥에서 그 경우를 받아 "캔버스는 로컬에 남아 있다"는
 *  사실부터 알린다 — 겁먹고 브라우저 데이터를 지우는 게 최악의 시나리오라서.
 *
 *  중첩은 의도적이다: 결과 패널만 죽었을 땐 안쪽(ResultErrorBoundary)이 먼저
 *  잡아 앱 전체를 내리지 않는다.
 */

import { Component, type ErrorInfo, type ReactNode } from "react";

import styles from "./AppErrorBoundary.module.css";

interface Props {
  children: ReactNode;
}

interface State {
  error: Error | null;
  stack: string | null;
}

export class AppErrorBoundary extends Component<Props, State> {
  state: State = { error: null, stack: null };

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
    void navigator.clipboard?.writeText(this.details());
  };

  render() {
    const { error, stack } = this.state;
    if (!error) return this.props.children;

    return (
      <div className={styles.wrap} role="alert">
        <div className={styles.card}>
          <h1 className={styles.title}>앱에 문제가 생겼습니다</h1>
          <p className={styles.lead}>
            <strong>캔버스는 로컬에 저장돼 있습니다.</strong> 새로고침하면
            작업하던 파이프라인은 그대로 돌아옵니다.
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
            <button type="button" className={styles.secondary} onClick={this.copy}>
              에러 상세 복사
            </button>
          </div>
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
