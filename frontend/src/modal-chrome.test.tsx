/** 모달 공용 크롬 — 접근성 계약 (프론트 전수 테스트 F-2·F-3·F-4).
 *
 *  실조작 감사에서 나온 셋을 그대로 잠근다:
 *
 *  - F-2: `RunHistoryModal`만 `role=dialog`·`aria-modal`·`aria-label`이 **전부**
 *    없어 스크린리더가 모달로 인지하지 못했다 (실측 `[role=dialog]` 0개).
 *  - F-3: 포커스 트랩이 2개 모달에만 있어 나머지는 Tab으로 라이브러리 패널까지
 *    빠져나갔다. 고침은 "네 벌 복사"가 아니라 **한 벌 공유**여야 한다.
 *  - F-4: `LibraryPanel`이 소유한 `NodeInfoModal`이 App의 `modalOpen` 계산에
 *    없어, 열어 둔 채 `?`를 누르면 단축키 모달이 위에 겹쳤다.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { NodeMeta } from "./types";

const listRunHistory = vi.fn();
const getRunRecord = vi.fn();
const getSettings = vi.fn();
const putSettings = vi.fn();
const testAutotradeNotify = vi.fn();
const getAutotradeStatus = vi.fn();
const getActiveSpec = vi.fn();
const getRecentOrders = vi.fn();
const getRecentFills = vi.fn();
const getPaperBalance = vi.fn();
const putActiveSpec = vi.fn();
const deleteActiveSpec = vi.fn();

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
  getAutotradeStatus: () => getAutotradeStatus(),
  getActiveSpec: () => getActiveSpec(),
  getRecentOrders: () => getRecentOrders(),
  getRecentFills: () => getRecentFills(),
  getPaperBalance: () => getPaperBalance(),
  putActiveSpec: (s: unknown) => putActiveSpec(s),
  deleteActiveSpec: () => deleteActiveSpec(),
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

const { AutotradeModal } = await import("./AutotradeModal");
const { NodeInfoModal } = await import("./NodeInfoModal");
const { RunHistoryModal } = await import("./RunHistoryModal");
const { SettingsModal } = await import("./SettingsModal");
const { ShortcutsModal } = await import("./ShortcutsModal");
const { useAnyModalOpen } = await import("./modal-chrome");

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

const NODE: NodeMeta = {
  type: "box_breakout_filter",
  category: "filter",
  display_name: "박스 돌파",
  description: "설명",
  params_schema: { properties: { lookback: { type: "integer", default: 20 } } },
};

/** 모달 밖에도 포커스 대상이 있어야 "밖으로 새는가"를 물어볼 수 있다 —
 *  실제 앱에서 새어 나간 곳이 라이브러리 패널의 버튼이었다. */
function Outside() {
  return <button type="button">라이브러리 카드</button>;
}

beforeEach(() => {
  vi.clearAllMocks();
  listRunHistory.mockResolvedValue([]);
  getSettings.mockResolvedValue({
    max_inflight: 2,
    chat_model: "",
    chat_turn_timeout_sec: 600,
    max_inflight_editable: true,
    autotrade_notify: null,
  });
  getAutotradeStatus.mockResolvedValue({
    enabled: false,
    has_active_spec: false,
    stopped: false,
    stopped_reason: null,
    last_processed_trade_day: null,
  });
  getActiveSpec.mockResolvedValue(null);
  getRecentOrders.mockResolvedValue({ items: [] });
});

describe("F-2 — 모든 모달이 모달이라고 말한다", () => {
  it("RunHistoryModal에 role=dialog·aria-modal·aria-label이 있다", async () => {
    render(<RunHistoryModal {...HISTORY_PROPS} />);
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(dialog).toHaveAccessibleName("실행 이력 · 모니터");
  });
});

describe("F-3 — 포커스 트랩 한 벌을 모든 모달이 공유한다", () => {
  /** Tab을 여러 번 눌러도 포커스가 dialog 밖으로 나가지 않는다. */
  async function expectTrapped(dialog: HTMLElement) {
    const user = userEvent.setup();
    for (let i = 0; i < 12; i += 1) {
      await user.tab();
      expect(dialog.contains(document.activeElement)).toBe(true);
    }
    // 되감기(Shift+Tab)도 같은 경계를 지킨다.
    for (let i = 0; i < 3; i += 1) {
      await user.tab({ shift: true });
      expect(dialog.contains(document.activeElement)).toBe(true);
    }
  }

  it("SettingsModal", async () => {
    render(
      <>
        <SettingsModal open onClose={() => {}} />
        <Outside />
      </>,
    );
    await expectTrapped(await screen.findByRole("dialog"));
  });

  it("AutotradeModal", async () => {
    render(
      <>
        <AutotradeModal
          open
          onClose={() => {}}
          buildActivationSpec={() => ({ issues: [] })}
        />
        <Outside />
      </>,
    );
    await expectTrapped(await screen.findByRole("dialog"));
  });

  it("NodeInfoModal", async () => {
    render(
      <>
        <NodeInfoModal node={NODE} onClose={() => {}} />
        <Outside />
      </>,
    );
    await expectTrapped(await screen.findByRole("dialog"));
  });

  it("RunHistoryModal", async () => {
    render(
      <>
        <RunHistoryModal {...HISTORY_PROPS} />
        <Outside />
      </>,
    );
    await expectTrapped(await screen.findByRole("dialog"));
  });

  it("ShortcutsModal (참고 구현 — 공유 후에도 그대로)", async () => {
    render(
      <>
        <ShortcutsModal open onClose={() => {}} />
        <Outside />
      </>,
    );
    await expectTrapped(await screen.findByRole("dialog"));
  });

  it("Esc는 여전히 닫는다", async () => {
    const onClose = vi.fn();
    render(<NodeInfoModal node={NODE} onClose={onClose} />);
    await userEvent.setup().keyboard("{Escape}");
    expect(onClose).toHaveBeenCalled();
  });
});

describe("F-4 — 열린 모달은 소유자가 누구든 전역에 등록된다", () => {
  function Probe() {
    return <span data-testid="probe">{useAnyModalOpen() ? "잠김" : "열림"}</span>;
  }

  it("NodeInfoModal이 열리면 App이 단축키를 잠글 수 있다", async () => {
    // App은 이 모달을 `LibraryPanel`이 소유해서 알지 못했다 — 그래도 잠긴다.
    const { rerender } = render(
      <>
        <Probe />
        <NodeInfoModal node={NODE} onClose={() => {}} />
      </>,
    );
    await waitFor(() =>
      expect(screen.getByTestId("probe")).toHaveTextContent("잠김"),
    );

    rerender(
      <>
        <Probe />
        <NodeInfoModal node={null} onClose={() => {}} />
      </>,
    );
    await waitFor(() =>
      expect(screen.getByTestId("probe")).toHaveTextContent("열림"),
    );
  });

  it("모달이 하나도 없으면 잠기지 않는다", () => {
    render(<Probe />);
    expect(screen.getByTestId("probe")).toHaveTextContent("열림");
  });
});
