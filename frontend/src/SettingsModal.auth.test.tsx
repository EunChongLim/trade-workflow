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
  // EnvKeysSection(런타임 API 키 표) — 이 파일들의 관심사 밖이라 빈 목록 고정
  listEnvKeys: () => Promise.resolve([]),
  putEnvKey: () => Promise.resolve([]),
  deleteEnvKey: () => Promise.resolve([]),
  getSettings: () =>
    Promise.resolve({
      max_inflight: 4,
      chat_model: "",
      chat_turn_timeout_sec: 600,
    }),
  putSettings: (s: unknown) => Promise.resolve(s),
}));

const { SettingsModal } = await import("./SettingsModal");
const { authTone } = await import("./claude-auth-tone");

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

// ── D5. 성공/실패 표시가 판정과 갈리지 않게 ─────────────────────────────────
//
// 사고: 호출 테스트가 401로 실패한 자리에 이런 줄이 찍혔다 —
//   <p class="_authOk_">✅ 자격 증명 만료·무효 … · 호출 실패 ✗</p>
// 문구는 실패인데 이모지·클래스는 성공. 초록 체크만 보고 "연결 정상"으로
// 오인하기 딱 좋았다. 이모지·색·머리말이 같은 판정을 따라야 한다.

describe("authTone — logged_in과 verified를 구분한다 (D5)", () => {
  const base = { ...LOGGED_IN };

  it("실호출이 401이면 로그인돼 있어도 실패로 표시한다", () => {
    const tone = authTone({
      ...base,
      logged_in: true,
      verified: false,
      connected: false,
      detail: "자격 증명 만료·무효 — 재로그인 또는 장기 토큰 저장 필요",
    });
    expect(tone.className).toBe("authBad");
    expect(tone.icon).toBe("❌");
    expect(tone.headline).toBe("호출 실패");
  });

  it("로그인 자체가 안 됐으면 다른 머리말로 구분한다", () => {
    const tone = authTone({ ...base, logged_in: false, verified: null });
    expect(tone.className).toBe("authBad");
    expect(tone.headline).toBe("로그인 안 됨");
  });

  it("실호출로 확인됐을 때만 성공(✅)이다", () => {
    expect(authTone({ ...base, logged_in: true, verified: true })).toMatchObject({
      className: "authOk",
      icon: "✅",
    });
  });

  it("미검증은 성공도 실패도 아닌 중립이다", () => {
    const tone = authTone({ ...base, logged_in: true, verified: null });
    expect(tone.className).toBe("authUnknown");
    expect(tone.icon).not.toBe("✅");
    expect(tone.headline).toBe("미검증");
  });

  // 감사 우려 2 — 만료 자격은 `auth status`만으로는 영영 안 잡힌다. 겪은 401을
  // 기억한 auth_failed가 그 자리를 중립(🔍)에서 실패(❌)로 되돌린다.
  it("겪은 401의 기억이 있으면 미검증이 아니라 실패로 표시한다", () => {
    const tone = authTone({
      ...base,
      logged_in: true,
      verified: null,
      auth_failed: true,
    });
    expect(tone.className).toBe("authBad");
    expect(tone.icon).toBe("❌");
    expect(tone.headline).toBe("인증 실패");
  });

  it("기억이 없으면(auth_failed:false) 종전대로 중립이다", () => {
    expect(
      authTone({ ...base, logged_in: true, verified: null, auth_failed: false }),
    ).toMatchObject({ className: "authUnknown", headline: "미검증" });
  });
});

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

  it("호출 테스트가 401로 실패하면 화면도 실패로 보인다 (D5)", async () => {
    verifyClaudeConnection.mockResolvedValue({
      ...LOGGED_IN,
      connected: false,
      verified: false,
      detail: "자격 증명 만료·무효 — 재로그인 또는 장기 토큰 저장 필요",
    });
    render(<SettingsModal open onClose={() => {}} />);
    await screen.findByText(/me@example.com/);
    await userEvent.click(screen.getByRole("button", { name: "호출 테스트" }));

    const line = await screen.findByText(/자격 증명 만료·무효/);
    expect(line.textContent).toContain("❌");
    expect(line.textContent).not.toContain("✅");
    expect(line.className).toMatch(/authBad/);
    expect(line.className).not.toMatch(/authOk/);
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
