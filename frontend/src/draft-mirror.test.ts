/** draft 서버 미러 클라이언트 — AI가 draft를 읽고 수정하는 통로의 프론트 절반
 *  (.scratch/ai-panel-conversations/02). localStorage 오토세이브(draft-canvas)와 별개. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { getDraft, makeDebouncedDraftPush, putDraft } from "./draft-mirror";

const SPEC = {
  nodes: [{ id: "s1", type: "watchlist_source", params: {} }],
  edges: [],
};

describe("draft 미러 REST 클라이언트", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("putDraft — PUT /api/draft {spec}", async () => {
    fetchMock.mockResolvedValue({ ok: true, status: 200, json: async () => ({}) });
    await putDraft(SPEC);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/draft");
    expect(init.method).toBe("PUT");
    expect(JSON.parse(init.body)).toEqual({ spec: SPEC });
  });

  it("getDraft — 404면 null (미러 없음은 정상 상태)", async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 404 });
    expect(await getDraft()).toBeNull();
  });

  it("getDraft — 성공 시 Workspace 페이로드 반환", async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ namespace: "draft", name: "draft", spec: SPEC }),
    });
    const ws = await getDraft();
    expect(ws?.spec).toEqual(SPEC);
  });

  it("getDraft — 5xx는 throw (호출자가 폴백 결정)", async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 500 });
    await expect(getDraft()).rejects.toThrow();
  });
});

describe("makeDebouncedDraftPush", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    vi.useFakeTimers();
    fetchMock.mockReset();
    fetchMock.mockResolvedValue({ ok: true, status: 200, json: async () => ({}) });
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it("연속 변경은 디바운스 후 마지막 1회만 push된다", () => {
    const push = makeDebouncedDraftPush(400);
    push(SPEC);
    push(SPEC);
    push({ ...SPEC, edges: [{ source: "s1", target: "s1" }] });
    expect(fetchMock).not.toHaveBeenCalled();
    vi.advanceTimersByTime(400);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [, init] = fetchMock.mock.calls[0];
    expect(JSON.parse(init.body).spec.edges).toHaveLength(1);
  });

  it("push 실패는 조용히 무시된다 (미러는 best-effort)", () => {
    fetchMock.mockRejectedValue(new Error("network down"));
    const push = makeDebouncedDraftPush(400);
    push(SPEC);
    expect(() => vi.advanceTimersByTime(400)).not.toThrow();
  });

  it("cancel()은 대기 중인 push를 버린다 — AI 쓰기 직후 되덮음 방지", () => {
    const push = makeDebouncedDraftPush(400);
    push(SPEC);
    push.cancel();
    vi.advanceTimersByTime(1000);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
