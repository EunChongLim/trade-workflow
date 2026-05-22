/** CSV(RFC 4180) 직렬화 — UTF-8 BOM 포함, Excel 한글 자동 인식.
 *
 * 외부 라이브러리 0. 콤마/줄바꿈/큰따옴표가 있는 cell만 quoted.
 * `null`/`undefined`는 빈 cell(0과 구분 — count 0인 노드와 *모름* 구분 유지).
 */

const BOM = "﻿";
const LINE_BREAK = "\r\n";

export function toCsv(
  rows: (string | number | null | undefined)[][],
): string {
  const lines = rows.map((row) => row.map(escapeCell).join(","));
  return BOM + lines.join(LINE_BREAK);
}

function escapeCell(value: string | number | null | undefined): string {
  if (value === null || value === undefined) return "";
  const s = typeof value === "number" ? String(value) : value;
  // RFC 4180: 콤마·줄바꿈·큰따옴표 포함 시 "..." quoted + 내부 "는 ""로 이스케이프
  if (/[,"\r\n]/.test(s)) {
    return `"${s.replace(/"/g, '""')}"`;
  }
  return s;
}

/** 브라우저 Blob 다운로드 트리거 — 임시 <a> 생성·click·정리. */
export function downloadCsv(filename: string, csv: string): void {
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

/** YYYYMMDD-HHmmss (로컬 시각) — 파일명 timestamp. */
export function timestampSlug(d: Date = new Date()): string {
  const p2 = (n: number) => String(n).padStart(2, "0");
  return (
    `${d.getFullYear()}${p2(d.getMonth() + 1)}${p2(d.getDate())}` +
    `-${p2(d.getHours())}${p2(d.getMinutes())}${p2(d.getSeconds())}`
  );
}
