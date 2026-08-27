/** 대화 동반 이동 — 생성 카드의 [열기]가 현재 대화를 새 캔버스로 옮긴다.
 *
 *  증상(2026-08-27): 캔버스 A에서 "작성해줘" → AI가 새 캔버스 생성 → [열기]
 *  → 대화가 A 키에 남아 사라진 것처럼 보임. 수정 카드(created=false)나 대화
 *  없음/이동 실패에서는 이동 없이 열기만 한다 — 열기는 절대 막히면 안 된다.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import { openWorkspaceFromCard } from "./chat";

function mockFetch(status = 200) {
  const calls: { url: string; body: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, body: init?.body ? JSON.parse(String(init.body)) : null });
      return { ok: status < 400, status, json: async () => ({}) } as Response;
    }),
  );
  return calls;
}

afterEach(() => vi.unstubAllGlobals());

const CREATED = { kind: "workspace_written" as const, created: true };

describe("openWorkspaceFromCard", () => {
  it("생성 카드: 대화를 새 캔버스로 이동한 뒤 연다", async () => {
    const calls = mockFetch();
    const opened: string[] = [];
    await openWorkspaceFromCard({
      namespace: "claude",
      name: "new-flow",
      action: CREATED,
      fromWorkspace: "draft",
      conversationId: "c1",
      open: (ns, n) => opened.push(`${ns}/${n}`),
    });
    expect(calls[0].url).toBe("/api/chat/conversations/move");
    expect(calls[0].body).toEqual({
      from_workspace: "draft",
      to_workspace: "claude/new-flow",
      conversation_id: "c1",
    });
    expect(opened).toEqual(["claude/new-flow"]);
  });

  it("수정 카드(created=false)는 이동 없이 열기만", async () => {
    const calls = mockFetch();
    const opened: string[] = [];
    await openWorkspaceFromCard({
      namespace: "user",
      name: "mine",
      action: { kind: "workspace_written", created: false },
      fromWorkspace: "draft",
      conversationId: "c1",
      open: (ns, n) => opened.push(`${ns}/${n}`),
    });
    expect(calls).toHaveLength(0);
    expect(opened).toEqual(["user/mine"]);
  });

  it("대화가 없으면 이동 없이 열기만", async () => {
    const calls = mockFetch();
    const opened: string[] = [];
    await openWorkspaceFromCard({
      namespace: "claude",
      name: "x",
      action: CREATED,
      fromWorkspace: "draft",
      conversationId: null,
      open: (ns, n) => opened.push(`${ns}/${n}`),
    });
    expect(calls).toHaveLength(0);
    expect(opened).toEqual(["claude/x"]);
  });

  it("이동 실패는 비치명 — 열기는 계속된다", async () => {
    mockFetch(500);
    const opened: string[] = [];
    await openWorkspaceFromCard({
      namespace: "claude",
      name: "x",
      action: CREATED,
      fromWorkspace: "draft",
      conversationId: "c1",
      open: (ns, n) => opened.push(`${ns}/${n}`),
    });
    expect(opened).toEqual(["claude/x"]);
  });

  it("draft 캔버스 키는 'draft' 단일 키로 이동한다", async () => {
    const calls = mockFetch();
    await openWorkspaceFromCard({
      namespace: "draft",
      name: "draft",
      action: CREATED,
      fromWorkspace: "user/a",
      conversationId: "c1",
      open: () => {},
    });
    expect(calls[0].body).toMatchObject({ to_workspace: "draft" });
  });

  it("같은 캔버스면 이동을 건너뛴다", async () => {
    const calls = mockFetch();
    await openWorkspaceFromCard({
      namespace: "user",
      name: "a",
      action: CREATED,
      fromWorkspace: "user/a",
      conversationId: "c1",
      open: () => {},
    });
    expect(calls).toHaveLength(0);
  });
});
