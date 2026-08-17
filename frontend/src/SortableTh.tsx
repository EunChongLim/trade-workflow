/** 정렬 가능한 표 헤더 셀 (.scratch/product-benchmark/issues/04 C).
 *
 *  라벨 + ▲/▼ + `aria-sort` + 클릭·키보드 토글. 스타일을 자기 모듈이
 *  소유하므로 어느 표에 붙어도 다른 표의 CSS를 건드리지 않는다 —
 *  표별 정렬(numCol 등)은 `className`으로 얹는다.
 */

import type { ReactNode } from "react";

import styles from "./SortableTh.module.css";
import type { TableSort } from "./table-sort";

export function SortableTh<T extends object>({
  sort,
  column,
  className,
  children,
}: {
  sort: TableSort<T>;
  column: string;
  /** 그 표 고유의 셀 스타일 (정렬·폭 등). */
  className?: string;
  children: ReactNode;
}) {
  return (
    <th
      className={className ? `${className} ${styles.sortable}` : styles.sortable}
      {...sort.headerProps(column)}
    >
      {children}
      <span className={styles.arrow}>{sort.indicator(column)}</span>
    </th>
  );
}
