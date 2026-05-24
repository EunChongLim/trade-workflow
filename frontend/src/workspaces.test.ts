import { afterEach, describe, expect, it, vi } from "vitest";

import {
  deleteWorkspace,
  getWorkspace,
  listWorkspaces,
  nextAvailableName,
  putWorkspace,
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
