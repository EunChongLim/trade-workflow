/** 인증 API 클라이언트 (이슈 13 E항).
 *
 *  세션 토큰은 **HttpOnly 쿠키**로만 오간다 — JS는 토큰을 볼 수 없고, 봐서도
 *  안 된다. 그래서 여기엔 토큰을 담는 변수가 하나도 없다. 브라우저가 쿠키를
 *  자동으로 실어 보내고(같은 오리진: Vite dev 프록시), 서버가 판정한다.
 */

const API_BASE = "/api";

export type Role = "owner" | "member";

export interface AuthUser {
  id: string;
  username: string;
  role: Role;
  created_at: string;
  disabled: boolean;
}

export interface AuthState {
  /** 소유자 계정이 아직 없다 → 최초 1회 부트스트랩 화면 */
  bootstrap_required: boolean;
  authenticated: boolean;
  user: AuthUser | null;
  /** 저장소 손상 등으로 앱이 잠긴 사유 (있으면 로그인도 부트스트랩도 불가) */
  locked_reason: string | null;
}

export class AuthError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** 세션이 끊겼음을 앱 전체에 알리는 이벤트 이름.
 *
 *  api.ts의 어떤 호출이든 401을 받으면 이걸 쏘고, AuthGate가 받아 로그인
 *  오버레이를 띄운다. **앱을 언마운트하지 않는다** — 작업 중이던 캔버스를
 *  메모리에 그대로 두기 위해서다(이슈 13 E항 "캔버스를 잃지 않게"). */
export const UNAUTHORIZED_EVENT = "swing-trader:unauthorized";

export function notifyUnauthorized(): void {
  window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT));
}

async function readDetail(res: Response, fallback: string): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: string };
    return body.detail || fallback;
  } catch {
    return fallback;
  }
}

export async function getAuthState(): Promise<AuthState> {
  const res = await fetch(`${API_BASE}/auth/state`);
  if (!res.ok) throw new AuthError(res.status, await readDetail(res, "상태를 확인할 수 없습니다."));
  return res.json();
}

async function postCredentials(path: string, username: string, password: string): Promise<AuthUser> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  if (!res.ok) {
    throw new AuthError(res.status, await readDetail(res, `HTTP ${res.status}`));
  }
  return res.json();
}

export function login(username: string, password: string): Promise<AuthUser> {
  return postCredentials("/auth/login", username, password);
}

export function bootstrapOwner(username: string, password: string): Promise<AuthUser> {
  return postCredentials("/auth/bootstrap", username, password);
}

export async function logout(): Promise<void> {
  // 실패해도 화면은 로그아웃으로 넘어간다 — 서버 세션이 이미 죽은 경우가 401이다.
  await fetch(`${API_BASE}/auth/logout`, { method: "POST" }).catch(() => undefined);
}
