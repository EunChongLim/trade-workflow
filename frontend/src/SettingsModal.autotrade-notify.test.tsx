/** 설정 → 자동매매 알림 (이슈 D).
 *
 *  이 이슈의 실제 증상은 "설정 파일에도 .env에도 chat_id가 없어서 **모든 알림이
 *  조용히 생략되고 있었다**"였다. 그러니 여기서 잠그는 것도 그 증상 그대로다.
 *
 *  - 대상 chat_id를 화면에서 넣고 저장할 수 있는가 (마스킹 없이 — 비밀이 아니다).
 *  - 꺼져 있으면 **꺼져 있다고 말하는가** (조용한 실패의 반대말).
 *  - [테스트 전송]이 실제 전송을 **명시 클릭에서만** 하는가, 실패 사유가 사람이
 *    읽는 말로 뜨는가.
 *  - 봇 토큰은 화면 어디에도 나오지 않는가.
 *  - 거래 평면이라 멤버에게는 섹션 자체가 없는가.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AuthContext } from "./auth-context";
import type { AuthUser } from "./auth";

const getSettings = vi.fn();
const putSettings = vi.fn();
const testAutotradeNotify = vi.fn();

vi.mock("./api", () => ({
  ApiCallError: class extends Error {
    status = 0;
  },
  // EnvKeysSection(런타임 API 키 표) — 이 파일들의 관심사 밖이라 빈 목록 고정
  listEnvKeys: () => Promise.resolve([]),
  putEnvKey: () => Promise.resolve([]),
  deleteEnvKey: () => Promise.resolve([]),
  getSettings: () => getSettings(),
  putSettings: (p: unknown) => putSettings(p),
  testAutotradeNotify: () => testAutotradeNotify(),
}));

vi.mock("./chat", async () => {
  const actual = await vi.importActual<typeof import("./chat")>("./chat");
  return {
    ...actual,
    getClaudeAuthStatus: () => Promise.resolve(null),
    verifyClaudeConnection: () => Promise.resolve(null),
    openClaudeLogin: () => Promise.resolve(),
    saveClaudeToken: () => Promise.resolve(null),
    deleteClaudeToken: () => Promise.resolve(),
  };
});

const { SettingsModal } = await import("./SettingsModal");

const OWNER: AuthUser = {
  id: "test",
  username: "test",
  role: "owner",
  created_at: "2026-08-01T00:00:00Z",
  disabled: false,
};
const MEMBER: AuthUser = { ...OWNER, id: "mate", username: "mate", role: "member" };

const OFF = {
  chat_id: "",
  env_chat_id: "",
  effective_chat_id: "",
  source: null,
  bot_token_set: false,
  env_var: "TELEGRAM_NOTIFY_CHAT_ID",
};

function settings(notify: unknown) {
  return {
    max_inflight: 2,
    chat_model: "",
    chat_turn_timeout_sec: 600,
    max_inflight_editable: true,
    autotrade_notify: notify,
  };
}

function open(user: AuthUser = OWNER) {
  return render(
    <AuthContext.Provider value={{ user, onLogout: vi.fn() }}>
      <SettingsModal open onClose={vi.fn()} />
    </AuthContext.Provider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  getSettings.mockResolvedValue(settings(OFF));
  putSettings.mockImplementation(() => Promise.resolve(settings(OFF)));
  testAutotradeNotify.mockResolvedValue({
    ok: true,
    reason: "sent",
    detail: "전송했습니다.",
    chat_id: "123456",
  });
});

describe("알림이 꺼져 있으면 꺼져 있다고 말한다", () => {
  it("대상도 토큰도 없으면 둘 다 짚어 준다", async () => {
    open();
    const warn = await screen.findByText(/알림이 꺼져 있습니다/);
    expect(warn.textContent).toMatch(/chat_id.*봇 토큰|봇 토큰.*chat_id/);
    // 조용한 실패가 이 이슈의 본질 — 결과를 말해 준다.
    expect(warn.textContent).toContain("아무 메시지도 가지 않습니다");
  });

  it("토큰만 없으면 토큰만 짚는다 (env는 무엇을 채울지까지)", async () => {
    getSettings.mockResolvedValue(
      settings({ ...OFF, chat_id: "123456", effective_chat_id: "123456", source: "setting" }),
    );
    open();
    const warn = await screen.findByText(/알림이 꺼져 있습니다/);
    expect(warn.textContent).toContain("TELEGRAM_BOT_TOKEN");
  });

  it("대상·토큰이 다 있으면 어디로 가는지 보여 준다", async () => {
    getSettings.mockResolvedValue(
      settings({
        ...OFF,
        chat_id: "-1001234567890",
        effective_chat_id: "-1001234567890",
        source: "setting",
        bot_token_set: true,
      }),
    );
    open();
    // 안내문에도 예시로 같은 숫자가 나오므로 **상태 문구 안에서** 확인한다.
    expect((await screen.findByText(/알림 켜짐/)).textContent).toContain("-1001234567890");
    expect(screen.queryByText(/알림이 꺼져 있습니다/)).toBeNull();
  });
});

describe("chat_id 입력", () => {
  it("비밀이 아니라 값이 그대로 보인다 (password 입력이 아니다)", async () => {
    getSettings.mockResolvedValue(settings({ ...OFF, chat_id: "424242" }));
    open();
    const input = (await screen.findByLabelText("알림 chat_id")) as HTMLInputElement;
    expect(input.type).toBe("text");
    expect(input.value).toBe("424242");
  });

  it("저장하면 전역 설정으로 올라간다 (앞뒤 공백은 다듬어서)", async () => {
    open();
    const input = await screen.findByLabelText("알림 chat_id");
    await userEvent.type(input, "  123456  ");
    await userEvent.click(screen.getByRole("button", { name: "저장" }));
    await waitFor(() => expect(putSettings).toHaveBeenCalled());
    expect(putSettings.mock.calls[0][0].autotrade_notify_chat_id).toBe("123456");
  });

  it("빈 값도 그대로 보낸다 — 화면에서 알림을 끌 수 있어야 한다", async () => {
    getSettings.mockResolvedValue(settings({ ...OFF, chat_id: "123456", bot_token_set: true }));
    open();
    const input = await screen.findByLabelText("알림 chat_id");
    await userEvent.clear(input);
    await userEvent.click(screen.getByRole("button", { name: "저장" }));
    await waitFor(() => expect(putSettings).toHaveBeenCalled());
    expect(putSettings.mock.calls[0][0].autotrade_notify_chat_id).toBe("");
  });

  it("env 폴백이 있으면 어느 쪽이 이기는지 화면이 말한다", async () => {
    getSettings.mockResolvedValue(
      settings({
        ...OFF,
        env_chat_id: "555",
        effective_chat_id: "555",
        source: "env",
        bot_token_set: true,
      }),
    );
    open();
    expect(await screen.findByText(/항상 이 화면의 값이 이깁니다/)).toBeTruthy();
    expect(screen.getByText(/환경변수 TELEGRAM_NOTIFY_CHAT_ID/)).toBeTruthy();
  });
});

describe("[테스트 전송]", () => {
  it("설정을 열거나 저장하는 것만으로는 아무것도 보내지 않는다", async () => {
    open();
    await screen.findByLabelText("알림 chat_id");
    await userEvent.click(screen.getByRole("button", { name: "저장" }));
    await waitFor(() => expect(putSettings).toHaveBeenCalled());
    // ⚠️ 진짜 텔레그램 전송이다 — 자동 호출 지점이 하나도 없어야 한다.
    expect(testAutotradeNotify).not.toHaveBeenCalled();
  });

  it("버튼을 눌러야 보내고, 성공하면 어디로 갔는지 보여 준다", async () => {
    open();
    await userEvent.click(await screen.findByRole("button", { name: "테스트 전송" }));
    await waitFor(() => expect(testAutotradeNotify).toHaveBeenCalledTimes(1));
    const msg = await screen.findByText(/전송 성공/);
    expect(msg.textContent).toContain("123456");
  });

  it("실패 사유가 사람이 읽는 말로 뜬다", async () => {
    testAutotradeNotify.mockResolvedValue({
      ok: false,
      reason: "no_token",
      detail: "봇 토큰이 없습니다 — backend/.env의 TELEGRAM_BOT_TOKEN을 채우고 …",
      chat_id: "123456",
    });
    open();
    await userEvent.click(await screen.findByRole("button", { name: "테스트 전송" }));
    const msg = await screen.findByText(/전송 실패/);
    expect(msg.textContent).toContain("봇 토큰이 없습니다");
  });

  it("서버 요청 자체가 깨져도 화면이 조용해지지 않는다", async () => {
    testAutotradeNotify.mockRejectedValue(new Error("HTTP 503"));
    open();
    await userEvent.click(await screen.findByRole("button", { name: "테스트 전송" }));
    const msg = await screen.findByText(/전송 실패/);
    expect(msg.textContent).toContain("HTTP 503");
  });

  it("저장하지 않은 편집이 있으면 저장된 값으로 나간다고 미리 말한다", async () => {
    getSettings.mockResolvedValue(settings({ ...OFF, chat_id: "111111", bot_token_set: true }));
    open();
    const input = await screen.findByLabelText("알림 chat_id");
    await userEvent.clear(input);
    await userEvent.type(input, "222222");
    expect(screen.getByText(/저장된 값/)).toBeTruthy();
  });
});

describe("거래 평면 — 소유자 전용", () => {
  it("멤버에게는 섹션 자체가 없다", async () => {
    getSettings.mockResolvedValue(settings(null));
    open(MEMBER);
    // 다른 섹션은 정상적으로 뜬 뒤에 확인한다 (렌더 자체가 안 된 것과 구분).
    await screen.findByLabelText("AI 조수 모델");
    expect(screen.queryByLabelText("알림 chat_id")).toBeNull();
    expect(screen.queryByRole("button", { name: "테스트 전송" })).toBeNull();
  });

  it("멤버 저장은 알림 필드를 아예 보내지 않는다 (403이 개인 설정까지 깬다)", async () => {
    getSettings.mockResolvedValue(settings(null));
    open(MEMBER);
    await screen.findByLabelText("AI 조수 모델");
    await userEvent.click(screen.getByRole("button", { name: "저장" }));
    await waitFor(() => expect(putSettings).toHaveBeenCalled());
    expect(putSettings.mock.calls[0][0].autotrade_notify_chat_id).toBeUndefined();
  });
});
