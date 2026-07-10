import { afterEach, describe, expect, it, vi } from "vitest";

import {
  deleteWorkspace,
  getWorkspace,
  listWorkspaces,
  nextAvailableName,
  putWorkspace,
  resolveSaveName,
} from "./workspaces";

afterEach(() => {
  vi.unstubAllGlobals();
});

function mockFetchOnce(
  response: { status: number; body?: unknown },
): ReturnType<typeof vi.fn> {
  const fn = vi.fn(async () => {
    return {
      ok: response.status >= 200 && response.status < 300,
      status: response.status,
      json: async () => response.body ?? {},
      text: async () => JSON.stringify(response.body ?? {}),
    } as Response;
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

describe("resolveSaveName", () => {
  // 저장 안전망 (.scratch/streamsets-ux/issues/01) — 입력 이름을 판정:
  // 취소/공백 → cancelled, 규약 위반 → invalid,
  // "현재 열린 것이 아닌" 기존 이름과 충돌 → needs-confirm, 그 외 → save.
  it("cancels on null (prompt 취소) and blank input", () => {
    expect(resolveSaveName(null, null, []).kind).toBe("cancelled");
    expect(resolveSaveName("   ", null, []).kind).toBe("cancelled");
  });

  it("rejects names violating [a-zA-Z0-9_-]+", () => {
    expect(resolveSaveName("a b", null, []).kind).toBe("invalid");
    expect(resolveSaveName("한글", null, []).kind).toBe("invalid");
    expect(resolveSaveName("a.b", null, []).kind).toBe("invalid");
  });

  it("saves trimmed name when no conflict", () => {
    const r = resolveSaveName("  h7 ", null, ["h1", "h2"]);
    expect(r).toEqual({ kind: "save", name: "h7" });
  });

  it("asks confirm when overwriting an existing name that is not the open workspace", () => {
    const r = resolveSaveName("h2", "h1", ["h1", "h2"]);
    expect(r).toEqual({ kind: "needs-confirm", name: "h2" });
  });

  it("saves silently when re-saving the currently open workspace", () => {
    const r = resolveSaveName("h1", "h1", ["h1", "h2"]);
    expect(r).toEqual({ kind: "save", name: "h1" });
  });

  it("asks confirm when draft canvas targets an existing name", () => {
    // currentName=null(드래프트)에서 기존 이름으로 저장 → 덮어쓰기 확인
    const r = resolveSaveName("h1", null, ["h1"]);
    expect(r).toEqual({ kind: "needs-confirm", name: "h1" });
  });
});

describe("nextAvailableName", () => {
  it("returns base when no conflict", () => {
    expect(nextAvailableName("h1", [])).toBe("h1");
    expect(nextAvailableName("h1", ["other", "x"])).toBe("h1");
  });

  it("appends -2 on first conflict", () => {
    expect(nextAvailableName("h1", ["h1"])).toBe("h1-2");
  });

  it("finds first free suffix when sequential suffixes are taken", () => {
    expect(nextAvailableName("h1", ["h1", "h1-2", "h1-3"])).toBe("h1-4");
  });

  it("fills the first free gap in non-consecutive suffixes", () => {
    // h1 + h1-2 + h1-5 — h1-3가 첫 빈 자리
    expect(nextAvailableName("h1", ["h1", "h1-2", "h1-5"])).toBe("h1-3");
  });
});

describe("workspaces API client", () => {
  it("listWorkspaces calls GET /api/workspaces?prefix= and returns array", async () => {
    const body = [
      {
        namespace: "claude",
        name: "h1",
        label: "L1",
        description: null,
        created_at: "2026-05-24T10:00:00Z",
        updated_at: "2026-05-24T11:00:00Z",
      },
    ];
    const f = mockFetchOnce({ status: 200, body });

    const result = await listWorkspaces("claude");

    expect(result).toEqual(body);
    expect(f).toHaveBeenCalledWith("/api/workspaces?prefix=claude");
  });

  it("getWorkspace calls GET /api/workspaces/{ns}/{name}", async () => {
    const body = {
      namespace: "claude",
      name: "h1",
      spec: { nodes: [], edges: [] },
      label: null,
      description: null,
      created_at: "2026-05-24T10:00:00Z",
      updated_at: "2026-05-24T10:00:00Z",
    };
    const f = mockFetchOnce({ status: 200, body });

    const result = await getWorkspace("claude", "h1");

    expect(result).toEqual(body);
    expect(f).toHaveBeenCalledWith("/api/workspaces/claude/h1");
  });

  it("putWorkspace calls PUT with JSON body and returns saved workspace", async () => {
    const body = {
      namespace: "user",
      name: "draft",
      spec: { nodes: [], edges: [] },
      label: "test",
      description: null,
      created_at: "2026-05-24T10:00:00Z",
      updated_at: "2026-05-24T10:00:00Z",
    };
    const f = mockFetchOnce({ status: 200, body });

    const result = await putWorkspace("user", "draft", {
      spec: { nodes: [], edges: [] },
      label: "test",
    });

    expect(result).toEqual(body);
    expect(f).toHaveBeenCalledWith("/api/workspaces/user/draft", {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        spec: { nodes: [], edges: [] },
        label: "test",
      }),
    });
  });

  it("deleteWorkspace calls DELETE and returns void on 204", async () => {
    const f = mockFetchOnce({ status: 204 });

    await deleteWorkspace("claude", "h1");

    expect(f).toHaveBeenCalledWith("/api/workspaces/claude/h1", {
      method: "DELETE",
    });
  });
});
