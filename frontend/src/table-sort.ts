/** 표 정렬 — 순수 비교/정렬 + 훅 (.scratch/product-benchmark/issues/04 C).
 *
 *  3상태 토글(오름 → 내림 → 원래 순서), 숫자/날짜/문자 자동 판별,
 *  빈 값(null·undefined·NaN·빈 문자열)은 **정렬 방향과 무관하게 항상 뒤**.
 *  "원래 순서"를 3번째 상태로 둔 이유: 백테스트 거래 표는 시간순이 기본
 *  의미라서 정렬을 되돌릴 방법이 필요하다.
 */

import { useCallback, useMemo, useState } from "react";

export type SortDirection = "asc" | "desc";

export interface SortState {
  column: string;
  direction: SortDirection;
}

/** 헤더 클릭 1회의 다음 상태. null = 원래 순서. */
export function nextSortState(
  current: SortState | null,
  column: string,
): SortState | null {
  if (current === null || current.column !== column) {
    return { column, direction: "asc" };
  }
  return current.direction === "asc" ? { column, direction: "desc" } : null;
}

function isEmpty(value: unknown): boolean {
  if (value === null || value === undefined) return true;
  if (typeof value === "number") return Number.isNaN(value);
  if (typeof value === "string") return value.trim() === "";
  return false;
}

const NUMERIC_RE = /^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$/;
const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2})?)?/;

/** 비교 가능한 스칼라로 환산. 문자열이 숫자/ISO 날짜면 그 의미로 읽는다. */
function coerce(value: unknown): number | string {
  if (typeof value === "number") return value;
  if (typeof value === "boolean") return value ? 1 : 0;
  const s = String(value).trim();
  if (NUMERIC_RE.test(s)) return Number(s);
  if (ISO_DATE_RE.test(s)) {
    const t = Date.parse(s);
    if (!Number.isNaN(t)) return t;
  }
  return s;
}

/** 빈 값을 제외한 두 값의 비교 (오름차순 기준). */
export function compareValues(a: unknown, b: unknown): number {
  const ca = coerce(a);
  const cb = coerce(b);
  if (typeof ca === "number" && typeof cb === "number") {
    return ca - cb;
  }
  // 타입이 섞이면 문자열 비교로 폴백 — 예외 없이 결정적 순서를 낸다.
  return String(ca).localeCompare(String(cb), "ko");
}

function cellOf(row: object, column: string): unknown {
  return (row as Record<string, unknown>)[column];
}

/** 정렬된 새 배열. `sort`가 null이면 원본 순서(복사본). 빈 값은 항상 뒤.
 *  행 타입은 인터페이스(TradeRow 등)도 받도록 `object` 제약만 둔다. */
export function sortRows<T extends object>(
  rows: readonly T[],
  sort: SortState | null,
): T[] {
  if (sort === null) return [...rows];
  const filled: T[] = [];
  const blanks: T[] = [];
  for (const row of rows) {
    (isEmpty(cellOf(row, sort.column)) ? blanks : filled).push(row);
  }
  // Array.prototype.sort는 안정 정렬 — 동점은 원래 순서 유지.
  filled.sort((a, b) => {
    const c = compareValues(cellOf(a, sort.column), cellOf(b, sort.column));
    return sort.direction === "asc" ? c : -c;
  });
  return [...filled, ...blanks];
}

/** 헤더에 붙일 방향 표시. 정렬 중이 아닌 컬럼은 빈 문자열. */
export function sortIndicator(sort: SortState | null, column: string): string {
  if (sort === null || sort.column !== column) return "";
  return sort.direction === "asc" ? "▲" : "▼";
}

export function ariaSortFor(
  sort: SortState | null,
  column: string,
): "ascending" | "descending" | "none" {
  if (sort === null || sort.column !== column) return "none";
  return sort.direction === "asc" ? "ascending" : "descending";
}

export interface TableSort<T> {
  /** 정렬 적용된 행 (원본 배열은 그대로). */
  rows: T[];
  sort: SortState | null;
  toggleSort: (column: string) => void;
  /** `<th>`에 그대로 펼칠 속성 — 클릭·키보드·aria-sort·툴팁.
   *  role은 덮지 않는다 (aria-sort는 columnheader 역할에서만 의미를 갖는다). */
  headerProps: (column: string) => {
    "aria-sort": "ascending" | "descending" | "none";
    onClick: () => void;
    tabIndex: 0;
    onKeyDown: (e: React.KeyboardEvent) => void;
    title: string;
  };
  /** 헤더 라벨 뒤에 붙일 ▲/▼ (없으면 ""). */
  indicator: (column: string) => string;
}

/** 표 컴포넌트용 정렬 훅 — 상태는 컴포넌트가, 계산은 위 순수 함수가 소유. */
export function useTableSort<T extends object>(
  rows: readonly T[],
): TableSort<T> {
  const [sort, setSort] = useState<SortState | null>(null);
  const sorted = useMemo(() => sortRows(rows, sort), [rows, sort]);
  const toggleSort = useCallback((column: string) => {
    setSort((cur) => nextSortState(cur, column));
  }, []);
  const headerProps = useCallback(
    (column: string) =>
      ({
        "aria-sort": ariaSortFor(sort, column),
        onClick: () => toggleSort(column),
        tabIndex: 0 as const,
        onKeyDown: (e: React.KeyboardEvent) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            toggleSort(column);
          }
        },
        title: "클릭: 오름차순 → 내림차순 → 원래 순서",
      }) as const,
    [sort, toggleSort],
  );
  const indicator = useCallback(
    (column: string) => sortIndicator(sort, column),
    [sort],
  );
  return { rows: sorted, sort, toggleSort, headerProps, indicator };
}
