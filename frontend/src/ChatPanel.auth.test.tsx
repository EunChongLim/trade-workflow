/** AI 패널의 Claude 연결 복구 UX (.scratch/product-benchmark/issues/12 C·D).
 *
 *  검증 지점:
 *  - 로그인 안 된 상태로 채팅에 들어오면 **메시지를 보내기 전에** 막고 안내한다
 *    (빈 채팅에 쳤다가 401을 받는 왕복 제거).
 *  - 턴 중 인증 실패는 원문 대신 구조화된 복구 카드 + [연결 복구] 버튼으로 뜬다.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ChatEvent } from "./chat";

// jsdom에는 scrollIntoView가 없다 — 패널의 자동 스크롤 effect가 죽지 않게 shim.
Element.prototype.scrollIntoView = function scrollIntoView() {};

const captured: { onEvent?: (e: ChatEvent) => void } = {};
const getClaudeAuthStatus = vi.fn();
/** 서버 대화 로그 — done 직후 패널이 재조회하는 그 값 (기본 빈 로그). */
const getChatHistory = vi.fn(() => Promise.resolve([] as unknown[]));

vi.mock("./chat", async () => {
  const actual = await vi.importActual<typeof import("./chat")>("./chat");
  return {
    ...actual,
    getClaudeAuthStatus: () => getClaudeAuthStatus(),
    getChatHistory: () => getChatHistory(),
    listConversations: () =>
      Promise.resolve({ active: null, conversations: [] }),
    createConversation: () => Promise.resolve({ id: "c1" }),
    selectConversation: () => Promise.resolve({ id: "c1" }),
    deleteConversation: () => Promise.resolve(),
    restoreSnapshot: () => Promise.resolve(true),
    connectChat: (onEvent: (e: ChatEvent) => void) => {
      captured.onEvent = onEvent;
      return {
        send: () => {},
        cancel: () => {},
        reconnectNow: () => {},
        close: () => {},
      };
    },
  };
});

const { ChatPanel } = await import("./ChatPanel");

const LOGGED_OUT = {
  connected: false,
  detail: "로그인 필요 — 아래 안내로 재연결하세요",
  token_saved: false,
  logged_in: false,
  verified: null,
  account: null,
  console_supported: true,
};

const LOGGED_IN = {
  ...LOGGED_OUT,
  connected: true,
  detail: "로그인됨",
  logged_in: true,
  account: {
    email: "me@example.com",
    org_name: "org",
    subscription_type: "max",
    auth_method: "claude.ai",
  },
};

function renderPanel(onOpenSettings = vi.fn()) {
  render(
    <ChatPanel
      onOpenWorkspace={() => {}}
      onWorkspaceWritten={() => {}}
      onOpenSettings={onOpenSettings}
    />,
  );
  return onOpenSettings;
}

describe("ChatPanel — Claude 연결 게이트 (D)", () => {
  beforeEach(() => {
    captured.onEvent = undefined;
    getClaudeAuthStatus.mockReset();
  });

  it("로그인 안 된 상태면 입력을 막고 복구 안내를 먼저 보여준다", async () => {
    getClaudeAuthStatus.mockResolvedValue(LOGGED_OUT);
    const onOpenSettings = renderPanel();

    const banner = await screen.findByRole("status", { name: "Claude 연결 안내" });
    expect(banner).toBeTruthy();
    expect(screen.getByPlaceholderText(/Claude 연결/)).toHaveProperty(
      "disabled",
      true,
    );

    await userEvent.click(
      screen.getByRole("button", { name: "Claude 연결 복구" }),
    );
    expect(onOpenSettings).toHaveBeenCalled();
  });

  it("로그인돼 있으면 배너 없이 평소대로 입력할 수 있다", async () => {
    getClaudeAuthStatus.mockResolvedValue(LOGGED_IN);
    renderPanel();
    await waitFor(() => expect(getClaudeAuthStatus).toHaveBeenCalled());
    expect(
      screen.queryByRole("status", { name: "Claude 연결 안내" }),
    ).toBeNull();
    expect(screen.getByPlaceholderText("메시지를 입력하세요…")).toHaveProperty(
      "disabled",
      false,
    );
  });

  it("상태 조회가 실패해도 채팅을 막지 않는다 (안전한 실패)", async () => {
    getClaudeAuthStatus.mockRejectedValue(new Error("네트워크"));
    renderPanel();
    await waitFor(() => expect(getClaudeAuthStatus).toHaveBeenCalled());
    expect(screen.getByPlaceholderText("메시지를 입력하세요…")).toHaveProperty(
      "disabled",
      false,
    );
  });
});

describe("ChatPanel — 401을 만난 자리에서 복구 안내 (C)", () => {
  beforeEach(() => {
    captured.onEvent = undefined;
    getClaudeAuthStatus.mockReset();
    getChatHistory.mockReset();
    getChatHistory.mockResolvedValue([]);
  });

  it("분류 코드가 실린 에러는 원문 대신 복구 카드로 뜬다", async () => {
    getClaudeAuthStatus.mockResolvedValue(LOGGED_IN);
    const onOpenSettings = renderPanel();
    await waitFor(() => expect(getClaudeAuthStatus).toHaveBeenCalled());

    getClaudeAuthStatus.mockResolvedValue({ ...LOGGED_IN, token_saved: false });
    captured.onEvent?.({
      type: "error",
      code: "auth_expired",
      message: "Claude 연결이 만료됐거나 로그인되지 않았습니다",
    });

    expect(
      await screen.findByText("Claude 연결이 만료됐습니다"),
    ).toBeTruthy();
    // 장기 토큰 미저장이면 재발 방지 한 줄이 붙는다
    await waitFor(() =>
      expect(screen.getByText(/장기 토큰을 저장하면 재발을 막습니다/)).toBeTruthy(),
    );

    await userEvent.click(
      screen.getByRole("button", { name: "Claude 연결 복구" }),
    );
    expect(onOpenSettings).toHaveBeenCalled();
  });

  it("장기 토큰이 이미 저장돼 있으면 재발 방지 문구를 붙이지 않는다", async () => {
    getClaudeAuthStatus.mockResolvedValue({ ...LOGGED_IN, token_saved: true });
    renderPanel();
    await waitFor(() => expect(getClaudeAuthStatus).toHaveBeenCalled());

    captured.onEvent?.({ type: "error", code: "auth_expired", message: "x" });
    expect(
      await screen.findByText("Claude 연결이 만료됐습니다"),
    ).toBeTruthy();
    expect(screen.queryByText(/재발을 막습니다/)).toBeNull();
  });

  // ── 실제 401 재현 (기능검증 D6 · UX 리뷰 §3-6) ──────────────────────────
  //
  // 라이브 실측(2026-08-18, 만료 자격)으로 잡은 백엔드 시퀀스는
  //   error(code=auth_expired) → **done**
  // 이었다. 기존 테스트는 error 하나만 쏘고 끝나서 통과했지만, 실제로는 바로
  // 뒤의 done이 히스토리 재동기화를 돌려 방금 띄운 복구 카드를 덮어썼다.
  // 그래서 화면에는 카드 대신 서버 로그의 SDK 원문(영문)만 남았다.
  it("done이 뒤따라도 복구 카드가 재동기화에 덮이지 않는다 (실제 401 시퀀스)", async () => {
    getClaudeAuthStatus.mockResolvedValue(LOGGED_IN);
    renderPanel();
    await waitFor(() => expect(getClaudeAuthStatus).toHaveBeenCalled());

    // 턴이 끝난 뒤 서버 로그에는 사용자 메시지만 남는다(백엔드가 401 원문을
    // 영속하지 않음) — 재동기화가 카드를 지우면 화면이 사실상 비어 버린다.
    getChatHistory.mockResolvedValue([
      { at: "2026-08-18T00:00:00Z", role: "user", text: "안녕", actions: [] },
    ]);

    captured.onEvent?.({
      type: "error",
      code: "auth_expired",
      message: "Claude 연결이 만료됐거나 로그인되지 않았습니다",
    });
    captured.onEvent?.({ type: "done" });

    await waitFor(() =>
      expect(screen.getByText("안녕")).toBeTruthy(),
    ); // 재동기화 완료 확인
    expect(screen.getByText("Claude 연결이 만료됐습니다")).toBeTruthy();
  });

  it("일반 오류 경고도 done 재동기화에 살아남는다", async () => {
    getClaudeAuthStatus.mockResolvedValue(LOGGED_IN);
    renderPanel();
    await waitFor(() => expect(getClaudeAuthStatus).toHaveBeenCalled());
    getChatHistory.mockResolvedValue([
      { at: "2026-08-18T00:00:00Z", role: "user", text: "안녕", actions: [] },
    ]);

    captured.onEvent?.({ type: "error", message: "spec 검증 실패" });
    captured.onEvent?.({ type: "done" });

    await waitFor(() => expect(screen.getByText("안녕")).toBeTruthy());
    expect(screen.getByText(/spec 검증 실패/)).toBeTruthy();
  });

  it("인증과 무관한 에러는 기존대로 원문을 보여준다", async () => {
    getClaudeAuthStatus.mockResolvedValue(LOGGED_IN);
    renderPanel();
    await waitFor(() => expect(getClaudeAuthStatus).toHaveBeenCalled());

    captured.onEvent?.({ type: "error", message: "응답 시간 초과(600초)" });
    expect(await screen.findByText(/응답 시간 초과\(600초\)/)).toBeTruthy();
    expect(screen.queryByText("Claude 연결이 만료됐습니다")).toBeNull();
  });
});

describe("ChatPanel — 소유자 구독 공유 고지 (이슈 14 E항 · PRD 요구)", () => {
  beforeEach(() => {
    captured.onEvent = undefined;
    getClaudeAuthStatus.mockReset();
  });

  it("Claude가 소유자 구독으로 동작한다는 사실이 패널에 상시로 보인다", async () => {
    // 대화는 사용자별로 갈리지만 자격은 하나다 — 모르면 "내 계정으로 쓰는 줄"
    // 알게 되므로, 배너가 아니라 패널에 늘 붙어 있는 각주여야 한다.
    getClaudeAuthStatus.mockResolvedValue(LOGGED_IN);
    renderPanel();
    await waitFor(() => expect(getClaudeAuthStatus).toHaveBeenCalled());
    expect(screen.getByText(/소유자의 Claude 구독/)).toBeInTheDocument();
  });

  it("연결이 끊긴 상태에서도 고지는 사라지지 않는다", async () => {
    getClaudeAuthStatus.mockResolvedValue(LOGGED_OUT);
    renderPanel();
    await screen.findByRole("status", { name: "Claude 연결 안내" });
    expect(screen.getByText(/소유자의 Claude 구독/)).toBeInTheDocument();
  });
});

// ── 만료 토큰에서의 입력 차단 (감사 우려 2) ─────────────────────────────────
//
// 이 머신의 실제 상태: `auth status`는 loggedIn:true, `claude -p`는 401.
// logged_in만 보던 게이트는 그대로 열려 있어서, 사용자는 메시지를 보내 401을
// 받고 나서야 복구 카드를 봤다 — 이슈 12 D항이 없애려던 그 왕복이다.
// 백엔드가 "겪은 실패"를 기억해(auth_failed) 상태 응답에 실어 보낸다.

const EXPIRED = { ...LOGGED_IN, connected: false, auth_failed: true,
  detail: "직전 호출이 인증 실패로 끝났습니다 — 재로그인 또는 장기 토큰 저장이 필요합니다" };

function renderPanelWithKey(authRefreshKey: number, onOpenSettings = vi.fn()) {
  const view = render(
    <ChatPanel
      onOpenWorkspace={() => {}}
      onWorkspaceWritten={() => {}}
      onOpenSettings={onOpenSettings}
      authRefreshKey={authRefreshKey}
    />,
  );
  return view;
}

describe("ChatPanel — 만료 토큰 입력 차단 (감사 우려 2)", () => {
  beforeEach(() => {
    captured.onEvent = undefined;
    getClaudeAuthStatus.mockReset();
    getChatHistory.mockReset();
    getChatHistory.mockResolvedValue([]);
  });

  it("logged_in이 true여도 겪은 인증 실패가 기억돼 있으면 입력을 먼저 막는다", async () => {
    getClaudeAuthStatus.mockResolvedValue(EXPIRED);
    renderPanel();

    await screen.findByRole("status", { name: "Claude 연결 안내" });
    expect(screen.getByText(/연결이 만료된 것 같아요/)).toBeTruthy();
    expect(screen.getByPlaceholderText(/Claude 연결/)).toHaveProperty(
      "disabled",
      true,
    );
  });

  it("401을 겪은 직후부터 입력이 잠긴다 (같은 화면에서 두 번 왕복하지 않는다)", async () => {
    getClaudeAuthStatus.mockResolvedValue(LOGGED_IN);
    renderPanel();
    await waitFor(() => expect(getClaudeAuthStatus).toHaveBeenCalled());
    expect(screen.getByPlaceholderText("메시지를 입력하세요…")).toHaveProperty(
      "disabled",
      false,
    );

    // 상태 재조회가 실패해도(서버 잠깐 이상) 잠금은 유지돼야 한다
    getClaudeAuthStatus.mockRejectedValue(new Error("네트워크"));
    captured.onEvent?.({
      type: "error",
      code: "auth_expired",
      message: "Claude 연결이 만료됐거나 로그인되지 않았습니다",
    });

    await waitFor(() =>
      expect(screen.getByPlaceholderText(/Claude 연결/)).toHaveProperty(
        "disabled",
        true,
      ),
    );
  });

  it("설정에서 재연결을 마치고 돌아오면(auth_failed:false) 차단이 풀린다", async () => {
    getClaudeAuthStatus.mockResolvedValue(EXPIRED);
    const { rerender } = renderPanelWithKey(0);
    await screen.findByRole("status", { name: "Claude 연결 안내" });

    getClaudeAuthStatus.mockResolvedValue({ ...LOGGED_IN, auth_failed: false });
    rerender(
      <ChatPanel
        onOpenWorkspace={() => {}}
        onWorkspaceWritten={() => {}}
        onOpenSettings={() => {}}
        authRefreshKey={1}
      />,
    );

    await waitFor(() =>
      expect(
        screen.queryByRole("status", { name: "Claude 연결 안내" }),
      ).toBeNull(),
    );
    expect(screen.getByPlaceholderText("메시지를 입력하세요…")).toHaveProperty(
      "disabled",
      false,
    );
  });

  it("인증과 무관한 오류로는 입력이 잠기지 않는다 (과잉 차단 금지)", async () => {
    getClaudeAuthStatus.mockResolvedValue(LOGGED_IN);
    renderPanel();
    await waitFor(() => expect(getClaudeAuthStatus).toHaveBeenCalled());

    captured.onEvent?.({ type: "error", message: "응답 시간 초과(600초)" });
    captured.onEvent?.({ type: "done" });

    await waitFor(() => expect(screen.getByText(/응답 시간 초과/)).toBeTruthy());
    expect(screen.getByPlaceholderText("메시지를 입력하세요…")).toHaveProperty(
      "disabled",
      false,
    );
  });
});
