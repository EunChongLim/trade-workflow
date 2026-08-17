import { describe, expect, it } from "vitest";

import {
  ariaSortFor,
  nextSortState,
  sortIndicator,
  sortRows,
  type SortState,
} from "./table-sort";

const ASC: SortState = { column: "v", direction: "asc" };
const DESC: SortState = { column: "v", direction: "desc" };

describe("nextSortState — 3상태 토글", () => {
  it("없음 → 오름 → 내림 → 원래 순서", () => {
    const a = nextSortState(null, "v");
    expect(a).toEqual(ASC);
    const b = nextSortState(a, "v");
    expect(b).toEqual(DESC);
    expect(nextSortState(b, "v")).toBeNull();
  });

  it("다른 컬럼을 누르면 그 컬럼 오름차순부터 다시 시작", () => {
    expect(nextSortState(DESC, "other")).toEqual({
      column: "other",
      direction: "asc",
    });
  });
});

describe("sortRows — 타입 자동 판별", () => {
  it("정렬 상태가 null이면 원본 순서를 그대로 (새 배열)", () => {
    const rows = [{ v: 3 }, { v: 1 }];
    expect(sortRows(rows, null)).toEqual(rows);
  });

  it("숫자는 수치 비교 (문자 비교 아님)", () => {
    const rows = [{ v: 10 }, { v: 9 }, { v: 100 }];
    expect(sortRows(rows, ASC).map((r) => r.v)).toEqual([9, 10, 100]);
    expect(sortRows(rows, DESC).map((r) => r.v)).toEqual([100, 10, 9]);
  });

  it("숫자 문자열도 수치 비교", () => {
    const rows = [{ v: "10" }, { v: "9" }, { v: "-2.5" }];
    expect(sortRows(rows, ASC).map((r) => r.v)).toEqual(["-2.5", "9", "10"]);
  });

  it("ISO 날짜/일시는 시간순", () => {
    const rows = [
      { v: "2024-03-02" },
      { v: "2023-12-31" },
      { v: "2024-03-02T09:00:00" },
    ];
    expect(sortRows(rows, ASC).map((r) => r.v)).toEqual([
      "2023-12-31",
      "2024-03-02",
      "2024-03-02T09:00:00",
    ]);
  });

  it("일반 문자열은 한국어 사전순 (종목명·사유 컬럼)", () => {
    const rows = [{ v: "청산" }, { v: "가나" }, { v: "진입" }];
    expect(sortRows(rows, ASC).map((r) => r.v)).toEqual([
      "가나",
      "진입",
      "청산",
    ]);
    expect(sortRows(rows, DESC).map((r) => r.v)).toEqual([
      "청산",
      "진입",
      "가나",
    ]);
  });

  it("불리언은 false < true", () => {
    const rows = [{ v: true }, { v: false }];
    expect(sortRows(rows, ASC).map((r) => r.v)).toEqual([false, true]);
  });

  it("타입이 섞이면 문자열 비교로 폴백해도 예외 없이 정렬한다", () => {
    const rows = [{ v: 2 }, { v: "apple" }, { v: 1 }];
    expect(sortRows(rows, ASC)).toHaveLength(3);
  });
});

describe("sortRows — 빈 값은 항상 뒤", () => {
  it("오름차순에서도 내림차순에서도 null/undefined/NaN은 맨 뒤", () => {
    const rows = [
      { v: null },
      { v: 3 },
      { v: undefined },
      { v: 1 },
      { v: Number.NaN },
    ];
    expect(sortRows(rows, ASC).slice(0, 2).map((r) => r.v)).toEqual([1, 3]);
    expect(sortRows(rows, DESC).slice(0, 2).map((r) => r.v)).toEqual([3, 1]);
    expect(sortRows(rows, ASC).slice(2).every((r) => r.v == null || Number.isNaN(r.v))).toBe(true);
    expect(sortRows(rows, DESC).slice(2).every((r) => r.v == null || Number.isNaN(r.v))).toBe(true);
  });

  it("빈 문자열도 빈 값 취급", () => {
    const rows = [{ v: "" }, { v: "b" }];
    expect(sortRows(rows, ASC).map((r) => r.v)).toEqual(["b", ""]);
    expect(sortRows(rows, DESC).map((r) => r.v)).toEqual(["b", ""]);
  });

  it("컬럼 자체가 없는 행도 뒤로", () => {
    const rows = [{ other: 1 }, { v: 5 }];
    expect(sortRows(rows as Record<string, unknown>[], ASC)[0].v).toBe(5);
  });

  it("동점은 원래 순서 유지 (안정 정렬)", () => {
    const rows = [
      { v: 1, id: "a" },
      { v: 1, id: "b" },
      { v: 0, id: "c" },
    ];
    expect(sortRows(rows, ASC).map((r) => r.id)).toEqual(["c", "a", "b"]);
  });

  it("원본 배열을 변형하지 않는다", () => {
    const rows = [{ v: 2 }, { v: 1 }];
    sortRows(rows, ASC);
    expect(rows.map((r) => r.v)).toEqual([2, 1]);
  });
});

describe("헤더 표시", () => {
  it("정렬 중인 컬럼에만 ▲/▼", () => {
    expect(sortIndicator(ASC, "v")).toBe("▲");
    expect(sortIndicator(DESC, "v")).toBe("▼");
    expect(sortIndicator(ASC, "other")).toBe("");
    expect(sortIndicator(null, "v")).toBe("");
  });

  it("aria-sort는 ascending/descending/none", () => {
    expect(ariaSortFor(ASC, "v")).toBe("ascending");
    expect(ariaSortFor(DESC, "v")).toBe("descending");
    expect(ariaSortFor(DESC, "other")).toBe("none");
    expect(ariaSortFor(null, "v")).toBe("none");
  });
});
