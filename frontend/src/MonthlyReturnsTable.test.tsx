/** 월별·연도별 수익률 표 (.scratch/product-benchmark/issues/06 A).
 *
 *  이 표의 계약은 "히트맵 이미지가 아니라 숫자를 읽을 수 있는 표" —
 *  색은 거들 뿐이고 값과 열 정렬이 먼저다.
 */
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { MonthlyReturnsTable } from "./MonthlyReturnsTable";

const MONTHLY = {
  "2023": { "01": 0.05, "02": -0.021, "12": 0.01, YTD: 0.04 },
  "2024": { "01": 0.1, YTD: 0.1 },
};

function rowCells(label: string): string[] {
  const row = screen.getByText(label).closest("tr");
  if (!row) throw new Error(`행 없음: ${label}`);
  return [...within(row).getAllByRole("cell")].map((c) => c.textContent ?? "");
}

describe("MonthlyReturnsTable", () => {
  it("연도 행마다 12개월 + 연간 합계 열을 그린다", () => {
    render(<MonthlyReturnsTable monthly={MONTHLY} />);
    expect(rowCells("2023")).toHaveLength(13); // 12개월 + 연간
  });

  it("거래 없는 달도 0.0%로 채워 열이 어긋나지 않는다", () => {
    render(<MonthlyReturnsTable monthly={MONTHLY} />);
    const cells = rowCells("2023");
    expect(cells[0]).toBe("5.0%");
    expect(cells[1]).toBe("-2.1%");
    expect(cells[5]).toBe("0.0%"); // 값 없는 달
    expect(cells[12]).toBe("4.0%"); // 연간
  });

  it("벤치마크가 있으면 그 연도 행 아래 병기 행을 그린다", () => {
    render(
      <MonthlyReturnsTable
        monthly={MONTHLY}
        benchmark={{ "2023": { "01": 0.03, YTD: 0.02 } }}
      />,
    );
    const bench = rowCells("코스피");
    expect(bench[0]).toBe("3.0%");
    expect(bench[12]).toBe("2.0%");
  });

  it("벤치마크가 없으면 병기 행 자체가 없다", () => {
    render(<MonthlyReturnsTable monthly={MONTHLY} />);
    expect(screen.queryByText("코스피")).toBeNull();
  });

  it("월 컬럼 헤더는 1~12월 순서", () => {
    render(<MonthlyReturnsTable monthly={MONTHLY} />);
    const headers = screen.getAllByRole("columnheader").map((h) => h.textContent);
    expect(headers).toEqual([
      "연도", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "연간",
    ]);
  });

  it("데이터가 없으면 표를 그리지 않는다", () => {
    const { container } = render(<MonthlyReturnsTable monthly={{}} />);
    expect(container.querySelector("table")).toBeNull();
  });
});
