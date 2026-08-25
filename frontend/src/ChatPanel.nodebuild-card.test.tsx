/** 노드 빌드 카드 (ADR 0015) — 승인/거절 → 진행 → 적용(재시작)/실패.
 *
 *  카드는 서버 상태(GET /node-builds/active)를 진실원본으로 그린다 — 채팅
 *  로그의 action은 "요청이 있었다"는 사실만 담고, 현재 상태는 서버에 있다
 *  (재접속·새로고침 후에도 카드가 실상을 보여야 한다).
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ActionCard } from "./ChatPanel";

const ACTION = {
  kind: "node_build_requested" as const,
  build_id: "b1",
  title: "뉴스 노드",
};

function mockFetch(routes: Record<string, unknown>) {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const key = `${init?.method ?? "GET"} ${url}`;
      calls.push(key);
      const body = routes[key];
      if (body === undefined) throw new Error(`unmocked: ${key}`);
      return {
        ok: true,
        status: 200,
        json: async () => body,
      } as Response;
    }),
  );
  return calls;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

const pending = {
  build_id: "b1",
  title: "뉴스 노드",
  status: "pending_approval",
  stage: null,
  error: null,
  commit: null,
  issue_path: null,
};

describe("노드 빌드 카드", () => {
  it("승인 대기 — 제목과 [승인][거절] 버튼을 렌더한다", async () => {
    mockFetch({ "GET /api/node-builds/active": pending });
    render(<ActionCard action={ACTION} />);
    // 버튼은 서버 상태(pending) 반영 후에만 뜬다 — 이걸 먼저 기다려야
    // 로딩 상태의 노드를 잡았다가 재렌더로 detach되는 플레이크가 없다.
    expect(await screen.findByRole("button", { name: "승인" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "거절" })).toBeInTheDocument();
    expect(screen.getByText(/뉴스 노드/)).toBeInTheDocument();
  });

  it("[승인] 클릭 → POST approve, 진행 상태로 전환", async () => {
    const calls = mockFetch({
      "GET /api/node-builds/active": pending,
      "POST /api/node-builds/b1/approve": {
        ...pending,
        status: "building",
        stage: "building",
      },
    });
    render(<ActionCard action={ACTION} />);
    await userEvent.click(await screen.findByRole("button", { name: "승인" }));
    expect(calls).toContain("POST /api/node-builds/b1/approve");
    expect(await screen.findByText(/구현 중/)).toBeInTheDocument();
  });

  it("testing 단계면 테스트 중 문구", async () => {
    mockFetch({
      "GET /api/node-builds/active": { ...pending, status: "building", stage: "testing" },
    });
    render(<ActionCard action={ACTION} />);
    expect(await screen.findByText(/테스트 중/)).toBeInTheDocument();
  });

  it("ready면 [적용(재시작)] 버튼 → POST /system/restart", async () => {
    const calls = mockFetch({
      "GET /api/node-builds/active": {
        ...pending,
        status: "ready",
        commit: "abc1234",
      },
      "POST /api/system/restart": { ok: true, auto_reload: false },
    });
    render(<ActionCard action={ACTION} />);
    const apply = await screen.findByRole("button", { name: /적용/ });
    await userEvent.click(apply);
    await waitFor(() =>
      expect(calls).toContain("POST /api/system/restart"),
    );
  });

  it("failed면 실패 사유와 백로그 안내를 렌더한다", async () => {
    mockFetch({
      "GET /api/node-builds/active": {
        ...pending,
        status: "failed",
        error: "[pytest 실패] FAILED boom",
        issue_path: ".scratch/ai-panel-backlog/issues/04-x.md",
      },
    });
    render(<ActionCard action={ACTION} />);
    expect(await screen.findByText(/실패/)).toBeInTheDocument();
    expect(screen.getByText(/백로그/)).toBeInTheDocument();
  });

  it("다른 빌드가 슬롯을 차지했으면 버튼 없이 요청 사실만 남긴다", async () => {
    mockFetch({
      "GET /api/node-builds/active": { ...pending, build_id: "other" },
    });
    render(<ActionCard action={ACTION} />);
    expect(await screen.findByText(/뉴스 노드/)).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "승인" })).not.toBeInTheDocument(),
    );
  });
});
