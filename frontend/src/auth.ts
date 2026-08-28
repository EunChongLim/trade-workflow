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

/** 본인 비밀번호 변경 (`POST /auth/password`) — 전 역할, 현재 비밀번호 확인 필수.
 *  성공 시 서버가 **다른 기기 세션은 전부 폐기**하고(탈취 대응), 본인 기기는
 *  응답의 Set-Cookie 로 새 세션을 받아 로그인이 유지된다. */
export function changeMyPassword(
  currentPassword: string,
  newPassword: string,
): Promise<AuthUser> {
  return authJson<AuthUser>("/auth/password", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      current_password: currentPassword,
      new_password: newPassword,
    }),
  });
}

// ── 사용자 관리 (소유자 전용, 감사 D3) ──────────────────────────────────────
//
// 인가 판정은 **서버**가 한다 (`accounts.py`의 owner_router + require_owner).
// 프론트의 `isOwner(user)`는 화면을 그릴지 말지의 판정일 뿐, 그것만으로
// 안전하다고 여기지 않는다 — 멤버가 이 함수를 직접 불러도 403이다.
//
// 응답에는 비밀번호가 **없다**(`PublicUser`). 여기서도 비밀번호는 요청 본문으로만
// 흐르고, 어떤 상태에도 남기지 않는다.

async function authJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, init);
  if (!res.ok) {
    throw new AuthError(res.status, await readDetail(res, `HTTP ${res.status}`));
  }
  return res.json() as Promise<T>;
}

export function listUsers(): Promise<AuthUser[]> {
  return authJson<AuthUser[]>("/auth/users");
}

export function createMember(username: string, password: string): Promise<AuthUser> {
  return authJson<AuthUser>("/auth/users", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
}

export function setUserDisabled(userId: string, disabled: boolean): Promise<AuthUser> {
  return authJson<AuthUser>(`/auth/users/${encodeURIComponent(userId)}`, {
    method: "PATCH",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ disabled }),
  });
}

export async function deleteUser(userId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/auth/users/${encodeURIComponent(userId)}`, {
    method: "DELETE",
  });
  if (!res.ok) {
    throw new AuthError(res.status, await readDetail(res, `HTTP ${res.status}`));
  }
}

/** WS 핸드셰이크가 ``onopen`` 없이 닫혔을 때 호출 — 미인증이면 로그인 화면을 띄운다.
 *
 *  **close code로 분기하지 않는 이유**: 라이브(uvicorn)에서 게이트는 accept 전에
 *  거부하므로 브라우저 입장에서는 핸드셰이크가 HTTP 403으로 실패한 것이고, 이때
 *  `CloseEvent.code`는 **1006(비정상 종료)** 뿐이다. 게이트가 보내는 1008은
 *  TestClient(ASGI 직결)에서만 관측된다. 그래서 코드를 읽는 대신 "인증 상태를 다시
 *  물어본다". 미인증이 아니면(서버 재기동·일시 장애) 아무 일도 하지 않고 기존
 *  백오프 재연결에 맡긴다.
 *
 *  소켓이 여러 개(채팅 + 워크스페이스 2개)라 재연결 주기마다 호출되므로,
 *  in-flight 1건으로 눌러 ``/auth/state`` 폭주를 막는다. */
let handshakeCheck: Promise<void> | null = null;

export function checkAuthAfterFailedHandshake(): void {
  if (handshakeCheck !== null) return;
  handshakeCheck = getAuthState()
    .then((state) => {
      if (!state.authenticated) notifyUnauthorized();
    })
    .catch(() => undefined)
    .finally(() => {
      handshakeCheck = null;
    });
}
