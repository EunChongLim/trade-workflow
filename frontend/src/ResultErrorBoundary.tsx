import { Component, type ErrorInfo, type ReactNode } from "react";

import styles from "./ResultErrorBoundary.module.css";

interface Props {
  /** 값이 바뀌면 에러 상태를 초기화하고 children 재렌더 시도. */
  resetKeys: unknown[];
  /** 렌더 에러 발생 시 1회 호출 — 손상된 캐시/상태 정리용. */
  onError?: () => void;
  /** 기본 문구가 맞지 않는 자리(예: 실행 이력 모달)에서 갈아 끼운다. */
  fallback?: ReactNode;
  children: ReactNode;
}

interface State {
  hasError: boolean;
}

/**
 * 결과 뷰·실행 이력처럼 **신뢰도 낮은 입력을 그리는 영역**의 에러 바운더리.
 *
 * 차트 등 렌더 컴포넌트가 throw해도 앱 전체가 언마운트되지 않도록 그 영역만
 * degrade한다 — 전역 AppErrorBoundary까지 내려가면 캔버스까지 사라진다. ``resetKeys``(예: 결과 객체·선택 노드)가 바뀌면 자동
 * 복구되어 다음 실행/노드 선택 시 다시 렌더를 시도한다.
 */
export class ResultErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false };

  static getDerivedStateFromError(): State {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    // 손상된 결과가 sessionStorage에 남아 새로고침마다 재크래시하는 루프를
    // 끊도록 App이 캐시/상태를 비운다(정리할 게 없는 자리는 넘기지 않는다).
    this.props.onError?.();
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
      if (this.props.fallback !== undefined) return this.props.fallback;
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
