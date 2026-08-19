/** 전역 에러 바운더리의 **탈출구** (기능검증 D1 — soft-lock).
 *
 *  재현하는 사고: 로컬에 영속된 드래프트 캔버스가 깨지면 앱이 매 로드마다
 *  죽는다. 크래시 원인이 그 영속 데이터라 새로고침은 같은 화면만 반복하고,
 *  탈출은 개발자도구로 localStorage를 지우는 것뿐이었다.
 *
 *  그래서 여기서 고정하는 것:
 *  1. 깨진 드래프트로 마운트하면 바운더리가 뜬다
 *  2. [캔버스 초기화]는 **확인 단계**를 거친다 (파괴적 동작)
 *  3. 확인하면 드래프트가 비워지고 → 같은 앱이 정상 마운트된다
 *  4. 문구가 "새로고침하면 그대로 돌아온다"고 **약속하지 않는다**
 */

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AppErrorBoundary } from "./AppErrorBoundary";
import { loadDraftCanvas, persistDraftCanvas } from "./draft-canvas";

const DRAFT_KEY = "swing-trader.draftCanvas";

/** 앱 대역 — 드래프트를 읽어 노드 좌표를 쓴다. 깨진 드래프트면 죽는다.
 *  (실제 사고 재현: `position: null` 인 노드 → `Cannot read properties of null`) */
function FakeApp() {
  const draft = loadDraftCanvas();
  const nodes = draft?.nodes ?? [];
  return (
    <div>
      <h1>파이프라인 캔버스</h1>
      {nodes.map((n) => (
        <span key={n.id}>
          {n.id}@{(n.position as { x: number }).x}
        </span>
      ))}
    </div>
  );
}

function writeBrokenDraft() {
  localStorage.setItem(
    DRAFT_KEY,
    JSON.stringify({ nodes: [{ id: "n1", type: "src", position: null, data: {} }], edges: [] }),
  );
}

let reload: ReturnType<typeof vi.fn>;

beforeEach(() => {
  localStorage.clear();
  reload = vi.fn();
  Object.defineProperty(window, "location", {
    configurable: true,
    value: { ...window.location, reload },
  });
  // 바운더리가 콘솔에 찍는 스택으로 테스트 출력이 뒤덮이지 않게
  vi.spyOn(console, "error").mockImplementation(() => {});
});

describe("AppErrorBoundary — 깨진 드래프트에서 빠져나오기", () => {
  it("깨진 드래프트로 마운트하면 바운더리가 뜬다", () => {
    writeBrokenDraft();
    render(
      <AppErrorBoundary>
        <FakeApp />
      </AppErrorBoundary>,
    );
    expect(screen.getByText("앱에 문제가 생겼습니다")).toBeTruthy();
    expect(screen.queryByText("파이프라인 캔버스")).toBeNull();
  });

  it("초기화 → 확인 → 드래프트가 비고 앱이 정상 마운트된다", async () => {
    writeBrokenDraft();
    const { unmount } = render(
      <AppErrorBoundary>
        <FakeApp />
      </AppErrorBoundary>,
    );
    await screen.findByText("앱에 문제가 생겼습니다");

    // 파괴적 동작이라 한 번에 실행되지 않는다 — 확인 단계를 거친다
    await userEvent.click(screen.getByRole("button", { name: "캔버스 초기화" }));
    expect(
      screen.getByRole("alertdialog", { name: "캔버스 초기화 확인" }),
    ).toBeTruthy();
    expect(localStorage.getItem(DRAFT_KEY)).not.toBeNull(); // 아직 안 지움

    await userEvent.click(
      screen.getByRole("button", { name: "초기화하고 새로고침" }),
    );
    expect(localStorage.getItem(DRAFT_KEY)).toBeNull();
    expect(reload).toHaveBeenCalledTimes(1); // 실제 앱은 여기서 다시 뜬다

    // 새로고침 후와 같은 상태 — 이번엔 크래시 없이 마운트된다
    unmount();
    render(
      <AppErrorBoundary>
        <FakeApp />
      </AppErrorBoundary>,
    );
    expect(screen.getByText("파이프라인 캔버스")).toBeTruthy();
    expect(screen.queryByText("앱에 문제가 생겼습니다")).toBeNull();
  });

  it("[취소]하면 아무것도 지우지 않는다", async () => {
    writeBrokenDraft();
    render(
      <AppErrorBoundary>
        <FakeApp />
      </AppErrorBoundary>,
    );
    await screen.findByText("앱에 문제가 생겼습니다");
    await userEvent.click(screen.getByRole("button", { name: "캔버스 초기화" }));
    await userEvent.click(screen.getByRole("button", { name: "취소" }));

    expect(
      screen.queryByRole("alertdialog", { name: "캔버스 초기화 확인" }),
    ).toBeNull();
    expect(localStorage.getItem(DRAFT_KEY)).not.toBeNull();
    expect(reload).not.toHaveBeenCalled();
  });

  it("확인 단계가 지워지는 것과 안전한 것을 명시한다", async () => {
    writeBrokenDraft();
    render(
      <AppErrorBoundary>
        <FakeApp />
      </AppErrorBoundary>,
    );
    await screen.findByText("앱에 문제가 생겼습니다");
    await userEvent.click(screen.getByRole("button", { name: "캔버스 초기화" }));

    const dialog = screen.getByRole("alertdialog", { name: "캔버스 초기화 확인" });
    expect(dialog.textContent).toMatch(/편집 중 캔버스/);
    expect(dialog.textContent).toMatch(/저장된 워크스페이스/);
    expect(dialog.textContent).toMatch(/되돌릴 수 없습니다/);
  });

  it("새로고침이 복구를 보장한다고 약속하지 않는다", () => {
    writeBrokenDraft();
    render(
      <AppErrorBoundary>
        <FakeApp />
      </AppErrorBoundary>,
    );
    // 옛 문구: "새로고침하면 작업하던 파이프라인은 그대로 돌아옵니다" —
    // 정확히 그 약속이 깨지는 상황에서 뜨는 화면이라 거짓말이었다.
    expect(screen.queryByText(/그대로 돌아옵니다/)).toBeNull();
    expect(screen.getByText(/같은 화면이 다시 나온다면/)).toBeTruthy();
  });
});

describe("clearDraftCanvas — 지우는 범위", () => {
  it("드래프트만 지운다 (다른 로컬 키는 건드리지 않는다)", async () => {
    persistDraftCanvas({ nodes: [], edges: [] });
    localStorage.setItem("swing-trader.theme", "dark");
    localStorage.setItem("swing-trader.panelLayout", "{}");

    writeBrokenDraft();
    render(
      <AppErrorBoundary>
        <FakeApp />
      </AppErrorBoundary>,
    );
    await userEvent.click(screen.getByRole("button", { name: "캔버스 초기화" }));
    await userEvent.click(
      screen.getByRole("button", { name: "초기화하고 새로고침" }),
    );

    expect(loadDraftCanvas()).toBeNull();
    expect(localStorage.getItem("swing-trader.theme")).toBe("dark");
    expect(localStorage.getItem("swing-trader.panelLayout")).toBe("{}");
  });
});

// ── [에러 상세 복사]의 피드백 (감사 F-10) ──────────────────────────────────
//
// 클립보드는 있을 수도 없을 수도, 거부할 수도 있다. 어느 쪽이든 **말은 해야
// 한다** — 침묵하면 사용자는 복사된 줄 알고 빈 클립보드를 붙여넣는다.
// SettingsModal의 [복사]가 이미 문구를 띄우는 것과 동작을 맞춘다.

describe("AppErrorBoundary — [에러 상세 복사] 피드백", () => {
  function renderBoundary() {
    writeBrokenDraft();
    render(
      <AppErrorBoundary>
        <FakeApp />
      </AppErrorBoundary>,
    );
  }

  function setClipboard(value: unknown) {
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value,
    });
  }

  it("성공하면 복사했다고 말한다 — 그리고 내용은 에러 메시지를 담는다", async () => {
    const writeText = vi.fn((text: string) => Promise.resolve(void text));
    setClipboard({ writeText });
    renderBoundary();

    await userEvent.click(screen.getByRole("button", { name: "에러 상세 복사" }));

    expect(await screen.findByText(/복사했어요/)).toBeTruthy();
    expect(writeText).toHaveBeenCalledTimes(1);
    expect(writeText.mock.calls[0][0]).toContain("swing-trader 앱 오류");
  });

  it("거부되면 직접 복사하라고 안내한다 (무반응 금지)", async () => {
    setClipboard({ writeText: () => Promise.reject(new Error("denied")) });
    renderBoundary();

    await userEvent.click(screen.getByRole("button", { name: "에러 상세 복사" }));

    expect(await screen.findByText(/복사에 실패했어요/)).toBeTruthy();
  });

  it("클립보드 API 자체가 없어도 침묵하지 않는다", async () => {
    setClipboard(undefined);
    renderBoundary();

    await userEvent.click(screen.getByRole("button", { name: "에러 상세 복사" }));

    expect(await screen.findByText(/복사에 실패했어요/)).toBeTruthy();
  });

  it("누르기 전에는 아무 문구도 없다", async () => {
    setClipboard({ writeText: () => Promise.resolve() });
    renderBoundary();
    await screen.findByText("앱에 문제가 생겼습니다");

    expect(screen.queryByText(/복사했어요/)).toBeNull();
    expect(screen.queryByText(/복사에 실패했어요/)).toBeNull();
  });
});
