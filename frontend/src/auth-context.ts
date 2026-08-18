/** 현재 사용자 컨텍스트 — 헤더 표시·소유자 전용 UI 판정에 쓴다 (이슈 13 E항).
 *
 *  컴포넌트 파일이 아니라 여기에 두는 이유는 react-refresh 규칙 —
 *  컴포넌트 모듈은 컴포넌트만 export해야 HMR이 상태를 보존한다.
 */

import { createContext, useContext } from "react";

import type { AuthUser } from "./auth";

export interface AuthContextValue {
  user: AuthUser | null;
  onLogout: () => void;
}

export const AuthContext = createContext<AuthContextValue>({
  user: null,
  onLogout: () => {},
});

export function useAuth(): AuthContextValue {
  return useContext(AuthContext);
}

/** 소유자 전용 기능의 단일 판정점 — 이슈 15가 이 함수를 확장한다. */
export function isOwner(user: AuthUser | null): boolean {
  return user?.role === "owner";
}
