import { describe, expect, it } from "vitest";

import { buildResultFilename, serializeResultJson } from "./download-result";
import type { PipelineResult } from "./types";

describe("buildResultFilename", () => {
  const date = new Date(2026, 4, 24, 12, 0, 49); // 2026-05-24 12:00:49 local

  it("워크스페이스 이름이 있으면 그 name을 prefix로 사용", () => {
    expect(buildResultFilename("h3-rsi-oversold-rebound", date)).toBe(
      "h3-rsi-oversold-rebound-20260524-120049.json",
    );
  });

  it("워크스페이스 이름이 null이면 generic 'pipeline-result'", () => {
    expect(buildResultFilename(null, date)).toBe(
      "pipeline-result-20260524-120049.json",
    );
  });

  it("이름이 빈 문자열이면 generic으로 fall back", () => {
    expect(buildResultFilename("", date)).toBe(
      "pipeline-result-20260524-120049.json",
    );
  });

  it("안전하지 않은 문자(slash/dot/공백/한글)는 underscore로 sanitize", () => {
    // 실제로는 백엔드 정규식 [a-zA-Z0-9_-]+ 가드로 이런 이름이 들어올 일은 없지만
    // frontend도 path-injection 방어.
    expect(buildResultFilename("foo/bar baz.qux", date)).toBe(
      "foo_bar_baz_qux-20260524-120049.json",
    );
  });

  it("sanitize 후 빈 문자열이 되면 generic으로 fall back", () => {
    expect(buildResultFilename("///", date)).toBe(
      "pipeline-result-20260524-120049.json",
    );
  });
});

describe("serializeResultJson", () => {
  it("JSON.stringify(result, null, 2)와 동치 (pretty indent=2)", () => {
    const result: PipelineResult = {
      node_results: { node1: [{ ticker: "005930", close: 70000 }] },
      terminal_node_ids: ["node1"],
    };
    expect(serializeResultJson(result)).toBe(JSON.stringify(result, null, 2));
  });

  it("빈 결과도 정상 JSON 직렬화", () => {
    const result: PipelineResult = {
      node_results: {},
      terminal_node_ids: [],
    };
    const json = serializeResultJson(result);
    expect(JSON.parse(json)).toEqual(result);
  });

  it("nested metrics/equity_curve도 그대로 유지 (백테스트 결과 분석용)", () => {
    const result: PipelineResult = {
      node_results: {
        bt: [
          {
            ticker: "005930",
            entry_date: "2024-03-15",
            metrics: { total_return: 0.12, max_drawdown: -0.05 },
            equity_curve: [
              { date: "2024-03-15", cumulative_return: 0.0 },
              { date: "2024-03-20", cumulative_return: 0.03 },
            ],
          },
        ],
      },
      terminal_node_ids: ["bt"],
    };
    const parsed = JSON.parse(serializeResultJson(result));
    expect(parsed).toEqual(result);
  });
});
