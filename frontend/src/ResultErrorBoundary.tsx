import { Component, type ErrorInfo, type ReactNode } from "react";

import styles from "./ResultErrorBoundary.module.css";

interface Props {
  /** 값이 바뀌면 에러 상태를 초기화하고 children 재렌더 시도. */
  resetKeys: unknown[];
  /** 렌더 에러 발생 시 1회 호출 — 손상된 캐시/상태 정리용. */
  onError: () => void;
  children: ReactNode;
}

interface State {
  hasError: boolean;
}

/**
 * 결과 뷰 전용 에러 바운더리.
 *
 * 차트 등 결과 렌더 컴포넌트가 throw해도 앱 전체가 언마운트되지 않도록 결과
 * 영역만 degrade한다. ``resetKeys``(예: 결과 객체·선택 노드)가 바뀌면 자동
 * 복구되어 다음 실행/노드 선택 시 다시 렌더를 시도한다.
 */
export class ResultErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false };

  static getDerivedStateFromError(): State {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    // 손상된 결과가 sessionStorage에 남아 새로고침마다 재크래시하는 루프를
    // 끊도록 App이 캐시/상태를 비운다.
    this.props.onError();
    console.error("ResultErrorBoundary caught:", error, info.componentStack);
  }

  componentDidUpdate(prev: Props): void {
    if (
      this.state.hasError &&
      !shallowArrayEqual(prev.resetKeys, this.props.resetKeys)
    ) {
      this.setState({ hasError: false });
    }
  }

  render(): ReactNode {
    if (this.state.hasError) {
      return (
        <p className={styles.fallback}>
          결과를 표시하는 중 오류가 발생했습니다. 캐시를 비웠으니 다시 “실행”하거나
          다른 노드를 선택해 주세요.
        </p>
      );
    }
    return this.props.children;
  }
}

function shallowArrayEqual(a: unknown[], b: unknown[]): boolean {
  if (a.length !== b.length) return false;
  return a.every((v, i) => Object.is(v, b[i]));
}
