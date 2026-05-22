import { describe, expect, it } from "vitest";

import { timestampSlug, toCsv } from "./csv";

const BOM = "﻿";
const CRLF = "\r\n";

describe("toCsv — RFC 4180 직렬화 + UTF-8 BOM", () => {
  it("plain rows with no special chars", () => {
    const csv = toCsv([
      ["영업일", "Source", "Filter"],
      ["2024-03-15", 2729, 580],
    ]);
    expect(csv).toBe(`${BOM}영업일,Source,Filter${CRLF}2024-03-15,2729,580`);
  });

  it("quotes cells with comma", () => {
    const csv = toCsv([
      ["a, b", "c"],
    ]);
    expect(csv).toBe(`${BOM}"a, b",c`);
  });

  it("quotes cells with newline (LF or CRLF)", () => {
    const csv = toCsv([
      ["line1\nline2", "x"],
      ["a\r\nb", "y"],
    ]);
    expect(csv).toBe(
      `${BOM}"line1\nline2",x${CRLF}"a\r\nb",y`,
    );
  });

  it("escapes embedded double quotes by doubling", () => {
    const csv = toCsv([
      [`he said "hi"`, "ok"],
    ]);
    expect(csv).toBe(`${BOM}"he said ""hi""",ok`);
  });

  it("treats null/undefined as empty cell (≠ 0)", () => {
    const csv = toCsv([
      ["a", null, undefined, 0, ""],
    ]);
    expect(csv).toBe(`${BOM}a,,,0,`);
  });

  it("starts with UTF-8 BOM and uses CRLF line breaks", () => {
    const csv = toCsv([["a"], ["b"]]);
    expect(csv.startsWith(BOM)).toBe(true);
    expect(csv).toContain(CRLF);
  });

  it("empty rows produce only BOM", () => {
    expect(toCsv([])).toBe(BOM);
  });
});

describe("timestampSlug", () => {
  it("formats local time as YYYYMMDD-HHmmss", () => {
    const d = new Date(2026, 4, 20, 9, 5, 7); // 2026-05-20 09:05:07
    expect(timestampSlug(d)).toBe("20260520-090507");
  });
});
