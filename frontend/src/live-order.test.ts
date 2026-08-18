/** 실주문 판정 — 위험 표시가 갈라지지 않게 고정한다 (감사 마찰 #3).
 *
 *  이 판정이 참이면 캔버스 노드·파라미터 패널·실행 버튼·확인 대화상자가
 *  **동시에** 바뀐다. 그래서 "어디는 빨간데 어디는 파란" 상태가 생기지
 *  않도록 판정 함수 하나만 검사한다.
 */

import type { Node } from "@xyflow/react";
import { describe, expect, it } from "vitest";

import type { CanvasNodeData } from "./CanvasNode";
import {
  accountLabel,
  collectOrderPlacingNodes,
  isOrderPlacingTrade,
  orderPlacingRunConfirm,
  runButtonLabel,
} from "./live-order";
import { ORDER_PLACING_TRADE_MODES } from "./validate";

function tradeNode(
  id: string,
  params: Record<string, unknown>,
  extra: Partial<CanvasNodeData> = {},
): Node {
  return {
    id,
    position: { x: 0, y: 0 },
    data: {
      label: "Trade",
      type: "trade",
      category: "meta",
      params,
      ...extra,
    } satisfies CanvasNodeData,
  };
}

describe("isOrderPlacingTrade", () => {
  it("주문을 내는 모드 전부가 참이다 (validate.ts 목록과 한 벌)", () => {
    for (const mode of ORDER_PLACING_TRADE_MODES) {
      expect(isOrderPlacingTrade("trade", { mode })).toBe(true);
    }
  });

  it("백테스트는 거짓 — 분석 평면에는 마찰이 붙지 않는다", () => {
    expect(isOrderPlacingTrade("trade", { mode: "백테스트" })).toBe(false);
  });

  it("mode 미지정은 백엔드 기본값(백테스트)이라 거짓", () => {
    expect(isOrderPlacingTrade("trade", {})).toBe(false);
    expect(isOrderPlacingTrade("trade", { mode: null })).toBe(false);
    expect(isOrderPlacingTrade("trade", undefined)).toBe(false);
  });

  it("Trade가 아닌 노드는 mode가 있어도 거짓", () => {
    expect(isOrderPlacingTrade("volume_filter", { mode: "실테스트" })).toBe(false);
  });

  it("우회(bypass) 노드는 실행되지 않으므로 주문도 없다", () => {
    expect(isOrderPlacingTrade("trade", { mode: "실테스트" }, true)).toBe(false);
  });
});

describe("collectOrderPlacingNodes", () => {
  it("백테스트만 있는 캔버스는 빈 배열", () => {
    expect(
      collectOrderPlacingNodes([tradeNode("tr", { mode: "백테스트" })]),
    ).toEqual([]);
  });

  it("실테스트 노드의 id·모드·최대 종목 수를 뽑는다", () => {
    const got = collectOrderPlacingNodes([
      tradeNode("a", { mode: "백테스트" }),
      tradeNode("tr", { mode: "실테스트", max_positions: 3 }),
    ]);
    expect(got).toEqual([
      { id: "tr", label: "Trade", mode: "실테스트", maxPositions: 3 },
    ]);
  });

  it("max_positions가 없으면 null (모르는 것을 지어내지 않는다)", () => {
    const got = collectOrderPlacingNodes([tradeNode("tr", { mode: "실운영" })]);
    expect(got[0].maxPositions).toBeNull();
  });
});

describe("orderPlacingRunConfirm", () => {
  it("주문 노드가 없으면 null — 백테스트는 지금처럼 마찰 없이 실행된다", () => {
    expect(orderPlacingRunConfirm([])).toBeNull();
  });

  it("무엇이 일어나는지 적는다 — 계좌 이름과 종목 수 상한", () => {
    const msg = orderPlacingRunConfirm([
      { id: "tr", label: "Trade", mode: "실테스트", maxPositions: 3 },
    ]);
    expect(msg).toContain("실주문");
    expect(msg).toContain("KIS 모의계좌");
    expect(msg).toContain("최대 3종목");
    expect(msg).toContain("tr");
  });

  it("실운영은 실계좌라고 적는다", () => {
    const msg = orderPlacingRunConfirm([
      { id: "tr", label: "Trade", mode: "실운영", maxPositions: null },
    ]);
    expect(msg).toContain("실계좌");
    expect(msg).toContain("최대 종목 수 미지정");
  });
});

describe("accountLabel / runButtonLabel", () => {
  it("실테스트도 '실제 주문'이라고 말한다 — '모의'가 시뮬로 읽히는 함정", () => {
    expect(accountLabel("실테스트")).toContain("실제 주문");
  });

  it("실행 버튼 문구가 갈린다", () => {
    expect(runButtonLabel(false)).toBe("실행");
    expect(runButtonLabel(true)).toContain("실주문");
  });
});
