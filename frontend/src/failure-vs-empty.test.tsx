/** "조회 실패"와 "없음"은 다른 말이다 (프론트 전수 테스트 F-5·F-12·F-13).
 *
 *  세 결함의 뿌리가 하나였다 — 백엔드가 죽었을 때 화면이 **못 물어봤다는 사실을
 *  없다는 사실로 옮겨 적었다**:
 *
 *  - F-5 `SettingsModal`: 소유자 전용 `자동매매 알림` 섹션과 Claude 상태줄이
 *    통째로 사라져 **멤버 화면과 구분되지 않았다**(멤버는 원래 그 섹션이 없다).
 *  - F-12 `RunHistoryModal`: `이력 로드 실패`와 `실행 기록이 없습니다`를 동시에.
 *  - F-13 `AuthGate`: 서버가 죽은 채 콜드 진입하면 그냥 평범한 로그인 화면.
 *
 *  `AutotradeModal`이 이미 쓰던 문장(`⚠ … 조회 실패 — 값을 알 수 없습니다
 *  (없다는 뜻이 아닙니다).`)으로 세 화면을 통일했고, 여기서 그 말을 잠근다.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AuthContext } from "./auth-context";
import type { AuthUser } from "./auth";

const listRunHistory = vi.fn();
const getRunRecord = vi.fn();
const getSettings = vi.fn();
const putSettings = vi.fn();
const testAutotradeNotify = vi.fn();
const getClaudeAuthStatus = vi.fn();

vi.mock("./api", () => ({
  ApiCallError: class extends Error {
    status = 0;
  },
  // EnvKeysSection(런타임 API 키 표) — 이 파일들의 관심사 밖이라 빈 목록 고정
  listEnvKeys: () => Promise.resolve([]),
  putEnvKey: () => Promise.resolve([]),
  deleteEnvKey: () => Promise.resolve([]),
  listRunHistory: (...a: unknown[]) => listRunHistory(...a),
  getRunRecord: (...a: unknown[]) => getRunRecord(...a),
  getSettings: () => getSettings(),
  putSettings: (p: unknown) => putSettings(p),
  testAutotradeNotify: () => testAutotradeNotify(),
}));

vi.mock("./chat", async () => {
  const actual = await vi.importActual<typeof import("./chat")>("./chat");
  return {
    ...actual,
    getClaudeAuthStatus: () => getClaudeAuthStatus(),
    verifyClaudeConnection: () => Promise.resolve(null),
    openClaudeLogin: () => Promise.resolve(),
    saveClaudeToken: () => Promise.resolve(null),
    deleteClaudeToken: () => Promise.resolve(),
  };
});

const { AuthGate } = await import("./AuthGate");
const { RunHistoryModal } = await import("./RunHistoryModal");
const { SettingsModal } = await import("./SettingsModal");

const OWNER: AuthUser = {
  id: "test",
  username: "test",
  role: "owner",
  created_at: "2026-08-01T00:00:00Z",
  disabled: false,
};
const MEMBER: AuthUser = { ...OWNER, id: "mate", username: "mate", role: "member" };

const SETTINGS = {
  max_inflight: 2,
  chat_model: "",
  chat_turn_timeout_sec: 600,
  max_inflight_editable: true,
  autotrade_notify: {
    chat_id: "",
    env_chat_id: "",
    effective_chat_id: "",
    source: null,
    bot_token_set: false,
    env_var: "TELEGRAM_NOTIFY_CHAT_ID",
  },
};

function openSettings(user: AuthUser = OWNER) {
  return render(
    <AuthContext.Provider value={{ user, onLogout: vi.fn() }}>
      <SettingsModal open onClose={vi.fn()} />
    </AuthContext.Provider>,
  );
}

const HISTORY_PROPS = {
  open: true,
  onClose: () => {},
  workspaceKey: "user/x",
  running: false,
  lastRunAt: null,
  partialTrades: {},
  dailyNodeCounts: {},
  canvasNodes: [],
  canvasEdges: [],
  library: [],
};

beforeEach(() => {
  vi.clearAllMocks();
  getSettings.mockResolvedValue(SETTINGS);
  getClaudeAuthStatus.mockResolvedValue(null);
  listRunHistory.mockResolvedValue([]);
});

describe("F-5 — 설정: 실패가 '기능 없음'으로 위장하지 않는다", () => {
  it("소유자 화면이 멤버 화면처럼 보이지 않는다 (섹션 자리와 제목이 남는다)", async () => {
    getSettings.mockRejectedValue(new Error("HTTP 502"));
    openSettings(OWNER);

    // 섹션은 사라지지 않는다 — 자리에 "모른다"가 적힌다.
    expect(await screen.findByText("자동매매 알림 (텔레그램)")).toBeInTheDocument();
    const failures = await screen.findAllByText(
      /조회 실패 — 값을 알 수 없습니다 \(없다는 뜻이 아닙니다\)/,
    );
    expect(failures.length).toBeGreaterThanOrEqual(2); // 설정 전체 + 알림 섹션
    expect(screen.getByText(/없어진 것이 아니라/)).toBeInTheDocument();
    expect(screen.getAllByText(/HTTP 502/).length).toBeGreaterThan(0);
  });

  it("멤버는 실패해도 있지도 않은 소유자 섹션을 보지 않는다", async () => {
    getSettings.mockRejectedValue(new Error("HTTP 502"));
    openSettings(MEMBER);
    await screen.findByText(/설정 조회 실패/);
    expect(screen.queryByText("자동매매 알림 (텔레그램)")).toBeNull();
  });

  it("못 읽은 값을 빈 값으로 덮지 않도록 [저장]을 잠근다", async () => {
    getSettings.mockRejectedValue(new Error("HTTP 502"));
    openSettings(OWNER);
    // 소유자 화면에는 실패 블록이 둘(설정 전체 + 알림 섹션)이라 All로 받는다.
    await screen.findAllByText(/조회 실패 — 값을 알 수 없습니다/);
    expect(screen.getByRole("button", { name: "저장" })).toBeDisabled();
  });

  it("정상 응답에서는 실패 문구가 없다", async () => {
    openSettings(OWNER);
    await screen.findByText("자동매매 알림 (텔레그램)");
    expect(screen.queryByText(/조회 실패 — 값을 알 수 없습니다/)).toBeNull();
    expect(screen.getByRole("button", { name: "저장" })).toBeEnabled();
  });

  it("Claude 상태줄은 조용히 사라지지 않는다", async () => {
    getClaudeAuthStatus.mockRejectedValue(new Error("HTTP 502"));
    openSettings(OWNER);
    const line = await screen.findByText(/Claude 연결 상태 조회 실패/);
    expect(line.textContent).toContain("값을 알 수 없습니다");
    expect(screen.getByText(/연결이 끊겼다는 뜻이 아닙니다/)).toBeInTheDocument();
  });
});

describe("F-12 — 이력: 실패와 '기록 없음'을 동시에 말하지 않는다", () => {
  it("조회 실패면 '기록 없음'을 띄우지 않는다", async () => {
    listRunHistory.mockRejectedValue(new Error("HTTP 502"));
    render(<RunHistoryModal {...HISTORY_PROPS} />);
    const failure = await screen.findByText(/실행 이력 조회 실패/);
    expect(failure.textContent).toContain("없다는 뜻이 아닙니다");
    expect(screen.queryByText(/이 캔버스의 실행 기록이 없습니다/)).toBeNull();
  });

  it("진짜로 0건이면 '기록 없음'만 말한다", async () => {
    render(<RunHistoryModal {...HISTORY_PROPS} />);
    expect(
      await screen.findByText(/이 캔버스의 실행 기록이 없습니다/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/조회 실패/)).toBeNull();
  });
});

describe("F-13 — 콜드 진입: 서버가 죽었으면 죽었다고 말한다", () => {
  function backendDown() {
    const spy = vi.fn(() => Promise.reject(new TypeError("Failed to fetch")));
    globalThis.fetch = spy as unknown as typeof fetch;
    return spy;
  }

  it("서버 미응답이면 로그인 화면에 그 사실을 적는다", async () => {
    backendDown();
    render(
      <AuthGate>
        <div data-testid="app">앱</div>
      </AuthGate>,
    );
    const failure = await screen.findByText(/서버 상태 조회 실패/);
    expect(failure.textContent).toContain("없다는 뜻이 아닙니다");
    expect(
      screen.getByText(/소유자 계정 만들기\)인지조차 알 수 없습니다/),
    ).toBeInTheDocument();
    // 로그인 화면 자체는 그대로 — 서버가 돌아오면 그냥 쓰면 된다.
    expect(screen.getByRole("button", { name: "로그인" })).toBeInTheDocument();
    expect(screen.queryByTestId("app")).toBeNull();
  });

  it("[다시 시도]로 재조회하고, 살아나면 안내가 사라진다", async () => {
    const spy = backendDown();
    render(
      <AuthGate>
        <div data-testid="app">앱</div>
      </AuthGate>,
    );
    await screen.findByText(/서버 상태 조회 실패/);

    spy.mockImplementation(
      () =>
        Promise.resolve(
          new Response(
            JSON.stringify({
              bootstrap_required: true,
              authenticated: false,
              user: null,
              locked_reason: null,
            }),
            { status: 200, headers: { "content-type": "application/json" } },
          ),
        ) as unknown as Promise<never>,
    );
    await userEvent.setup().click(screen.getByRole("button", { name: "다시 시도" }));

    await waitFor(() =>
      expect(screen.queryByText(/서버 상태 조회 실패/)).toBeNull(),
    );
    // 그제서야 "최초 실행"인지 알게 된다.
    expect(
      screen.getByRole("heading", { name: "소유자 계정 만들기" }),
    ).toBeInTheDocument();
  });
});
