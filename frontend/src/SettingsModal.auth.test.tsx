/** 설정 → Claude 연결 (.scratch/product-benchmark/issues/12 A·B).
 *
 *  검증 지점:
 *  - 열자마자 **싼** 상태 조회로 "누구로 연결됐는지"를 보여준다(모델 호출 없음).
 *  - 실제 호출 가능 여부는 [호출 테스트]라는 **별도 동작**이다.
 *  - 콘솔 창 없이 브라우저만으로 재연결이 된다 — 복사 가능한 명령어 + 단계 안내.
 *  - 콘솔 창 열기는 보조 수단이라 미지원 환경에서는 버튼 자체가 없다.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const getClaudeAuthStatus = vi.fn();
const verifyClaudeConnection = vi.fn();
const openClaudeLogin = vi.fn();

vi.mock("./chat", async () => {
  const actual = await vi.importActual<typeof import("./chat")>("./chat");
  return {
    ...actual,
    getClaudeAuthStatus: () => getClaudeAuthStatus(),
    verifyClaudeConnection: () => verifyClaudeConnection(),
    openClaudeLogin: (mode: string) => openClaudeLogin(mode),
    saveClaudeToken: () => Promise.resolve(LOGGED_IN),
    deleteClaudeToken: () => Promise.resolve(),
  };
});

vi.mock("./api", () => ({
  ApiCallError: class extends Error {
    status = 0;
  },
  getSettings: () =>
    Promise.resolve({
      max_inflight: 4,
      chat_model: "",
      chat_turn_timeout_sec: 600,
    }),
  putSettings: (s: unknown) => Promise.resolve(s),
}));

const { SettingsModal } = await import("./SettingsModal");

const LOGGED_IN = {
  connected: true,
  detail: "로그인됨 — 실제 호출 가능 여부는 [호출 테스트]로 확인",
  token_saved: false,
  logged_in: true,
  verified: null,
  account: {
    email: "me@example.com",
    org_name: "org",
    subscription_type: "max",
    auth_method: "claude.ai",
  },
  console_supported: true,
};

describe("SettingsModal — Claude 연결", () => {
  beforeEach(() => {
    getClaudeAuthStatus.mockReset();
    verifyClaudeConnection.mockReset();
    openClaudeLogin.mockReset();
    getClaudeAuthStatus.mockResolvedValue(LOGGED_IN);
    verifyClaudeConnection.mockResolvedValue({
      ...LOGGED_IN,
      verified: true,
      detail: "연결됨 — 실제 호출 확인 ✓",
    });
  });

  it("열면 즉시 계정 식별을 보여준다 — 모델 호출은 없다", async () => {
    render(<SettingsModal open onClose={() => {}} />);
    expect(await screen.findByText(/me@example.com/)).toBeTruthy();
    expect(screen.getByText(/max/)).toBeTruthy();
    expect(verifyClaudeConnection).not.toHaveBeenCalled();
  });

  it("[호출 테스트]는 별도 동작 — 눌러야만 비싼 검증이 돈다", async () => {
    render(<SettingsModal open onClose={() => {}} />);
    await screen.findByText(/me@example.com/);
    await userEvent.click(screen.getByRole("button", { name: "호출 테스트" }));
    await waitFor(() => expect(verifyClaudeConnection).toHaveBeenCalledTimes(1));
    expect(await screen.findByText(/실제 호출 확인/)).toBeTruthy();
  });

  it("콘솔 창 없이 끝내도록 복사 가능한 명령어를 준다", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });
    render(<SettingsModal open onClose={() => {}} />);
    await screen.findByText(/me@example.com/);
    expect(screen.getByText("claude setup-token")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "명령어 복사" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("claude setup-token"));
  });

  it("콘솔 창 열기는 보조 수단 — 미지원 환경에서는 버튼이 없다", async () => {
    getClaudeAuthStatus.mockResolvedValue({
      ...LOGGED_IN,
      console_supported: false,
    });
    render(<SettingsModal open onClose={() => {}} />);
    await screen.findByText(/me@example.com/);
    expect(screen.queryByRole("button", { name: /콘솔 창/ })).toBeNull();
    // 웹만으로 끝낼 수 있는 안내는 그대로 살아 있다
    expect(screen.getByText("claude setup-token")).toBeTruthy();
  });

  it("지원 환경에서는 콘솔 창 열기가 보조로 남는다", async () => {
    render(<SettingsModal open onClose={() => {}} />);
    await screen.findByText(/me@example.com/);
    await userEvent.click(
      screen.getByRole("button", { name: "콘솔 창에서 실행" }),
    );
    await waitFor(() =>
      expect(openClaudeLogin).toHaveBeenCalledWith("setup-token"),
    );
  });

  it("로그아웃 상태면 재연결이 필요하다고 알린다", async () => {
    getClaudeAuthStatus.mockResolvedValue({
      ...LOGGED_IN,
      connected: false,
      logged_in: false,
      account: null,
      detail: "로그인 필요 — 아래 안내로 재연결하세요",
    });
    render(<SettingsModal open onClose={() => {}} />);
    expect(await screen.findByText(/로그인 필요/)).toBeTruthy();
  });
});
