import { describe, expect, it } from "vitest";
import type { Edge, Node } from "@xyflow/react";

import {
  EMPTY_HISTORY,
  HISTORY_LIMIT,
  advanceHistory,
  canRedo,
  canUndo,
  recordSnapshot,
  redo,
  structureSignature,
  undo,
  type CanvasSnapshot,
} from "./canvas-history";

function node(id: string, x = 0, y = 0, params: Record<string, unknown> = {}): Node {
  return {
    id,
    type: "swingNode",
    position: { x, y },
    data: { label: id, type: "t", category: "filter", params },
  } as Node;
}

function edge(source: string, target: string): Edge {
  return { id: `e-${source}-${target}`, source, target };
}

function snap(nodes: Node[], edges: Edge[] = []): CanvasSnapshot {
  return { nodes, edges };
}

describe("structureSignature", () => {
  it("파라미터 값만 다르면 같은 서명 (파라미터 단위 undo는 범위 밖)", () => {
    const a = structureSignature([node("n1", 10, 20, { period: 5 })], []);
    const b = structureSignature([node("n1", 10, 20, { period: 20 })], []);
    expect(a).toBe(b);
  });

  it("노드 추가·삭제로 서명이 바뀐다", () => {
    const one = structureSignature([node("n1")], []);
    const two = structureSignature([node("n1"), node("n2")], []);
    expect(one).not.toBe(two);
  });

  it("노드 이동으로 서명이 바뀐다", () => {
    const a = structureSignature([node("n1", 0, 0)], []);
    const b = structureSignature([node("n1", 40, 0)], []);
    expect(a).not.toBe(b);
  });

  it("엣지 연결·해제로 서명이 바뀐다", () => {
    const withEdge = structureSignature(
      [node("n1"), node("n2")],
      [edge("n1", "n2")],
    );
    const without = structureSignature([node("n1"), node("n2")], []);
    expect(withEdge).not.toBe(without);
  });

  it("배열 순서가 달라도 같은 그래프면 같은 서명", () => {
    const a = structureSignature(
      [node("n1"), node("n2")],
      [edge("n1", "n2"), edge("n2", "n1")],
    );
    const b = structureSignature(
      [node("n2"), node("n1")],
      [edge("n2", "n1"), edge("n1", "n2")],
    );
    expect(a).toBe(b);
  });

  it("소수점 미세 좌표 흔들림은 무시한다", () => {
    const a = structureSignature([node("n1", 10.2, 20.4)], []);
    const b = structureSignature([node("n1", 10.4, 20.1)], []);
    expect(a).toBe(b);
  });
});

describe("recordSnapshot", () => {
  it("직전 상태를 past에 쌓는다", () => {
    const h = recordSnapshot(EMPTY_HISTORY, snap([node("n1")]));
    expect(h.past).toHaveLength(1);
    expect(h.past[0].nodes[0].id).toBe("n1");
  });

  it("새 편집이 들어오면 redo 스택을 비운다", () => {
    const h1 = recordSnapshot(EMPTY_HISTORY, snap([node("n1")]));
    const undone = undo(h1, snap([node("n1"), node("n2")]))!;
    expect(undone.history.future).toHaveLength(1);
    const h2 = recordSnapshot(undone.history, snap([node("n1")]));
    expect(h2.future).toEqual([]);
  });

  it(`상한 ${HISTORY_LIMIT}건을 넘으면 가장 오래된 것을 버린다`, () => {
    let h = EMPTY_HISTORY;
    for (let i = 0; i < HISTORY_LIMIT + 10; i += 1) {
      h = recordSnapshot(h, snap([node(`n${i}`)]));
    }
    expect(h.past).toHaveLength(HISTORY_LIMIT);
    expect(h.past[0].nodes[0].id).toBe("n10"); // n0~n9는 밀려남
  });

  it("원본 히스토리를 변형하지 않는다", () => {
    const h = recordSnapshot(EMPTY_HISTORY, snap([node("n1")]));
    expect(EMPTY_HISTORY.past).toEqual([]);
    expect(h).not.toBe(EMPTY_HISTORY);
  });
});

describe("advanceHistory (디바운스 상태 전이)", () => {
  it("undo/redo·캔버스 교체 적용분은 skip — 지문이 달라도 기록하지 않는다", () => {
    expect(advanceHistory("A", "B", true)).toBe("skip");
    expect(advanceHistory("A", "A", true)).toBe("skip");
  });

  it("구조가 바뀌면 record", () => {
    expect(advanceHistory("A", "B", false)).toBe("record");
  });

  it("구조가 같으면 rebase — 대기 중 기록을 **취소**한다", () => {
    expect(advanceHistory("A", "A", false)).toBe("rebase");
  });

  // 실버그 재현 (리뷰 차단 2): 엣지 있는 draft를 로드하면
  //   커밋1 = 노드만(엣지 []), 커밋2 = 엣지 복원
  // 커밋1이 record를 예약하고 커밋2가 rebase를 돌려준다. rebase에서 예약을
  // 취소하지 않으면 아무 편집도 안 한 앱에서 undo 버튼이 활성화된다.
  it("드래프트 엣지 복원 시퀀스는 record → rebase(취소)로 끝난다", () => {
    const nodes = [node("n1"), node("n2")];
    const edges = [edge("n1", "n2")];
    const draftSig = structureSignature(nodes, edges);
    const noEdgeSig = structureSignature(nodes, []);

    expect(advanceHistory(noEdgeSig, draftSig, false)).toBe("record");
    expect(advanceHistory(draftSig, draftSig, false)).toBe("rebase");
  });

  it("드래그했다가 제자리로 되돌리면 rebase — no-op 항목이 쌓이지 않는다", () => {
    const before = structureSignature([node("n1", 0, 0)], []);
    const moved = structureSignature([node("n1", 80, 0)], []);
    expect(advanceHistory(moved, before, false)).toBe("record");
    expect(advanceHistory(before, before, false)).toBe("rebase");
  });
});

describe("undo / redo", () => {
  it("스택이 비면 canUndo/canRedo는 false, undo/redo는 null", () => {
    expect(canUndo(EMPTY_HISTORY)).toBe(false);
    expect(canRedo(EMPTY_HISTORY)).toBe(false);
    expect(undo(EMPTY_HISTORY, snap([]))).toBeNull();
    expect(redo(EMPTY_HISTORY, snap([]))).toBeNull();
  });

  it("undo는 직전 스냅샷을 돌려주고 현재 상태를 future에 넣는다", () => {
    const before = snap([node("n1")]);
    const live = snap([node("n1"), node("n2")]);
    const h = recordSnapshot(EMPTY_HISTORY, before);

    const result = undo(h, live)!;

    expect(result.snapshot).toEqual(before);
    expect(result.history.past).toEqual([]);
    expect(result.history.future).toEqual([live]);
    expect(canRedo(result.history)).toBe(true);
  });

  it("redo는 undo를 되돌린다 (왕복 동일)", () => {
    const before = snap([node("n1")]);
    const live = snap([node("n1"), node("n2")]);
    const h = recordSnapshot(EMPTY_HISTORY, before);

    const undone = undo(h, live)!;
    const redone = redo(undone.history, undone.snapshot)!;

    expect(redone.snapshot).toEqual(live);
    expect(redone.history.past).toEqual([before]);
    expect(redone.history.future).toEqual([]);
  });

  it("여러 단계 undo는 최신부터 역순으로 되돌린다", () => {
    const s1 = snap([node("n1")]);
    const s2 = snap([node("n1"), node("n2")]);
    const live = snap([node("n1"), node("n2"), node("n3")]);
    let h = recordSnapshot(EMPTY_HISTORY, s1);
    h = recordSnapshot(h, s2);

    const first = undo(h, live)!;
    expect(first.snapshot).toEqual(s2);
    const second = undo(first.history, first.snapshot)!;
    expect(second.snapshot).toEqual(s1);
    expect(canUndo(second.history)).toBe(false);
  });
});
