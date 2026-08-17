import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { TradesTable } from "./TradeMonitorModal";
import type { TradeRow } from "./types";

const ROWS: TradeRow[] = [
  { action: "진입", ticker: "000660", date: "2024-02-01", price: 300, qty: 1 },
  { action: "청산", ticker: "005930", date: "2024-01-05", price: 100, qty: 2 },
  { action: "진입", ticker: "035720", date: "2024-03-10", price: 200, qty: 3 },
];

function flatten(rows: TradeRow[]) {
  return rows.map((row) => ({ nodeId: "trade-1", row }));
}

function tickerOrder(): string[] {
  return screen
    .getAllByRole("row")
    .slice(1)
    .map((tr) => tr.children[3].textContent ?? "");
}

function seqOrder(): string[] {
  return screen
    .getAllByRole("row")
    .slice(1)
    .map((tr) => tr.children[0].textContent ?? "");
}

describe("TradesTable 정렬 (table-sort 배선)", () => {
  it("헤더 클릭 3상태: 오름 → 내림 → 원래 순서 + aria-sort", async () => {
    const user = userEvent.setup();
    render(<TradesTable flattened={flatten(ROWS)} />);
    const header = screen.getByText("가격").closest("th")!;
    expect(header).toHaveAttribute("aria-sort", "none");

    await user.click(header);
    expect(header).toHaveAttribute("aria-sort", "ascending");
    expect(tickerOrder()).toEqual(["005930", "035720", "000660"]);

    await user.click(header);
    expect(header).toHaveAttribute("aria-sort", "descending");
    expect(tickerOrder()).toEqual(["000660", "035720", "005930"]);

    await user.click(header);
    expect(header).toHaveAttribute("aria-sort", "none");
    expect(tickerOrder()).toEqual(["000660", "005930", "035720"]);
  });

  it("# 는 체결 순서 번호라 정렬해도 거래를 따라간다 (재번호 금지)", async () => {
    const user = userEvent.setup();
    render(<TradesTable flattened={flatten(ROWS)} />);
    expect(seqOrder()).toEqual(["1", "2", "3"]);
    await user.click(screen.getByText("가격").closest("th")!);
    expect(tickerOrder()).toEqual(["005930", "035720", "000660"]);
    expect(seqOrder()).toEqual(["2", "3", "1"]);
  });

  it("날짜 컬럼은 시간순 정렬", async () => {
    const user = userEvent.setup();
    render(<TradesTable flattened={flatten(ROWS)} />);
    await user.click(screen.getByText("날짜").closest("th")!);
    expect(tickerOrder()).toEqual(["005930", "000660", "035720"]);
  });
});
