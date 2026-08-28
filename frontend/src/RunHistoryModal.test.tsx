/** 실행 이력 목록의 런 선택 → A/B 비교 (.scratch/product-benchmark/issues/08 A).
 *
 *  런 30여 개가 쌓여 있는데 나란히 볼 화면이 없다 = 가설 검증 도구가 자기 핵심
 *  동작을 지원하지 않는다는 뜻이었다. 그 진입점(체크박스 → [비교])의 계약을 고정한다.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { RunHistoryItem, RunRecordDetail } from "./api";
import { RunHistoryModal } from "./RunHistoryModal";

const listRunHistory = vi.fn();
const getRunRecord = vi.fn();

vi.mock("./api", () => ({
  listRunHistory: (...args: unknown[]) => listRunHistory(...args),
  getRunRecord: (...args: unknown[]) => getRunRecord(...args),
}));

function item(
  runId: string,
  index: number,
  overrides: Partial<RunHistoryItem> = {},
): RunHistoryItem {
  return {
    run_id: runId,
    at: `2026-06-0${index}T01:00:00+00:00`,
    workspace: "user/x",
    origin: null,
    reference_time: null,
    start_date: "2023-01-01",
    end_date: "2024-12-31",
    experiment_index: index,
    in_sample_repeat: 1,
    summary: {
      total_return: 0.1,
      cagr: 0.05,
      excess_cagr: 0.01,
      max_drawdown: -0.08,
      sharpe_ratio: 1.1,
      win_rate: 0.5,
      trade_count: 40,
      metrics_version: 2,
    },
    ...overrides,
  };
}

function detail(runId: string): RunRecordDetail {
  return {
    run_id: runId,
    at: "2026-06-01T01:00:00+00:00",
    workspace: "user/x",
    origin: null,
    reference_time: null,
    node_row_counts: {},
    trade_summaries: [
      {
        node_id: "trade",
        metrics: { metrics_version: 2, total_return: 0.1, trade_count: 40 },
        diagnostics: {},
        equity_curve: [],
        trades: [],
      },
    ],
    spec_nodes: [{ id: "trade", type: "trade", params: {} }],
    spec_edges: [],
  };
}

const PROPS = {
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

function checkboxes() {
  return screen.getAllByRole("checkbox");
}

describe("RunHistoryModal — 비교 선택", () => {
  beforeEach(() => {
    listRunHistory.mockReset();
    getRunRecord.mockReset();
    listRunHistory.mockResolvedValue([item("r1", 3), item("r2", 2), item("r3", 1)]);
    getRunRecord.mockImplementation((id: string) => Promise.resolve(detail(id)));
  });

  it("2개를 고르기 전에는 [비교] 버튼이 비활성", async () => {
    const user = userEvent.setup();
    render(<RunHistoryModal {...PROPS} />);
    const button = await screen.findByRole("button", { name: /비교/ });
    expect(button).toBeDisabled();

    await user.click(checkboxes()[0]);
    expect(button).toBeDisabled();

    await user.click(checkboxes()[1]);
    expect(button).toBeEnabled();
  });

  it("3개째를 고르면 가장 먼저 고른 것이 해제된다", async () => {
    const user = userEvent.setup();
    render(<RunHistoryModal {...PROPS} />);
    await screen.findByRole("button", { name: /비교/ });

    await user.click(checkboxes()[0]);
    await user.click(checkboxes()[1]);
    await user.click(checkboxes()[2]);

    expect(checkboxes()[0]).not.toBeChecked();
    expect(checkboxes()[1]).toBeChecked();
    expect(checkboxes()[2]).toBeChecked();
  });

  it("체크박스를 눌러도 그 런의 상세로 들어가지 않는다", async () => {
    const user = userEvent.setup();
    render(<RunHistoryModal {...PROPS} />);
    await screen.findByRole("button", { name: /비교/ });
    await user.click(checkboxes()[0]);
    expect(getRunRecord).not.toHaveBeenCalled();
  });

  it("[비교]를 누르면 두 런 상세를 조회해 비교 화면을 연다", async () => {
    const user = userEvent.setup();
    render(<RunHistoryModal {...PROPS} />);
    const button = await screen.findByRole("button", { name: /비교/ });
    await user.click(checkboxes()[0]);
    await user.click(checkboxes()[1]);
    await user.click(button);

    await waitFor(() => expect(getRunRecord).toHaveBeenCalledTimes(2));
    expect(getRunRecord.mock.calls.map((c) => c[0])).toEqual(["r1", "r2"]);
    expect(await screen.findByText("스펙 diff")).toBeInTheDocument();
  });

  it("비교 화면에서 목록으로 돌아올 수 있다", async () => {
    const user = userEvent.setup();
    render(<RunHistoryModal {...PROPS} />);
    const button = await screen.findByRole("button", { name: /비교/ });
    await user.click(checkboxes()[0]);
    await user.click(checkboxes()[1]);
    await user.click(button);
    await screen.findByText("스펙 diff");

    await user.click(screen.getByRole("button", { name: /목록/ }));
    expect(screen.queryByText(/런 A\/B 비교 ·/)).toBeNull();
    // 목록으로 돌아오면 선택은 그대로 — 다른 조합으로 바꿔 다시 비교할 수 있다.
    expect(within(screen.getAllByRole("row")[1]).getByRole("checkbox")).toBeChecked();
  });
});

describe("RunHistoryModal — AI 대리 실행 표기 (이슈 09)", () => {
  beforeEach(() => {
    listRunHistory.mockReset();
    getRunRecord.mockReset();
  });

  it("workspace≠origin 런은 # 순번 대신 AI 표기와 실행 캔버스를 밝힌다", async () => {
    // 순번(experiment_index)은 실행된 ai/ 캔버스의 것이라 이 캔버스 목록에선
    // 오해를 부른다 — 어디서 돌았는지를 대신 말한다.
    listRunHistory.mockResolvedValue([
      item("r1", 2),
      item("r9", 1, { workspace: "ai/exp-1", origin: "user/x" }),
    ]);
    render(<RunHistoryModal {...PROPS} />);
    await screen.findByRole("button", { name: /비교/ });

    const mark = screen.getByTitle(/ai\/exp-1/);
    expect(mark).toHaveTextContent("AI");
    // 자기 캔버스 런은 기존 그대로 순번을 보여준다
    expect(screen.getByText("2")).toBeInTheDocument();
  });
});
