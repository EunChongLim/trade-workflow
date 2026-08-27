/** 설정 모달 API 키 표 — 동적 노드의 키를 추가/수정/삭제 (owner 전용, 즉시 적용).
 *
 *  값은 서버가 마스킹 미리보기만 내려준다 — 수정은 새 값 입력(덮어쓰기).
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { EnvKeysSection } from "./SettingsModal";

function mockFetch(initial: { name: string; preview: string }[]) {
  let keys = [...initial];
  const calls: { method: string; url: string; body?: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      calls.push({
        method,
        url,
        body: init?.body ? JSON.parse(String(init.body)) : undefined,
      });
      if (method === "PUT") {
        const b = JSON.parse(String(init?.body)) as { name: string; value: string };
        keys = [
          ...keys.filter((k) => k.name !== b.name),
          { name: b.name, preview: "****" + b.value.slice(-4) },
        ].sort((a, z) => a.name.localeCompare(z.name));
      }
      if (method === "DELETE") {
        const name = url.split("/").pop() ?? "";
        keys = keys.filter((k) => k.name !== name);
      }
      return { ok: true, status: 200, json: async () => keys } as Response;
    }),
  );
  return calls;
}

afterEach(() => vi.unstubAllGlobals());

describe("EnvKeysSection", () => {
  it("등록된 키를 마스킹 미리보기와 함께 표로 그린다", async () => {
    mockFetch([{ name: "NAVER_CLIENT_ID", preview: "****abcd" }]);
    render(<EnvKeysSection />);
    expect(await screen.findByText("NAVER_CLIENT_ID")).toBeInTheDocument();
    expect(screen.getByText("****abcd")).toBeInTheDocument();
  });

  it("이름+값 입력 후 [추가] → PUT 호출, 표 갱신", async () => {
    const calls = mockFetch([]);
    render(<EnvKeysSection />);
    await userEvent.type(screen.getByPlaceholderText(/NAVER_CLIENT_ID/), "MY_NEW_KEY");
    await userEvent.type(screen.getByPlaceholderText(/값/), "secretvalue");
    await userEvent.click(screen.getByRole("button", { name: "추가" }));
    await waitFor(() => {
      expect(
        calls.some(
          (c) =>
            c.method === "PUT" &&
            JSON.stringify(c.body) ===
              JSON.stringify({ name: "MY_NEW_KEY", value: "secretvalue" }),
        ),
      ).toBe(true);
    });
    expect(await screen.findByText("MY_NEW_KEY")).toBeInTheDocument();
  });

  it("기존 키에 새 값을 넣고 [저장] → PUT(덮어쓰기)", async () => {
    const calls = mockFetch([{ name: "K_ONE", preview: "****1111" }]);
    render(<EnvKeysSection />);
    const valueInput = await screen.findByLabelText("K_ONE 새 값");
    await userEvent.type(valueInput, "newvalue99");
    await userEvent.click(screen.getByRole("button", { name: "저장" }));
    await waitFor(() => {
      expect(
        calls.some(
          (c) =>
            c.method === "PUT" &&
            JSON.stringify(c.body) ===
              JSON.stringify({ name: "K_ONE", value: "newvalue99" }),
        ),
      ).toBe(true);
    });
  });

  it("[삭제] → DELETE 호출, 행 제거", async () => {
    const calls = mockFetch([{ name: "K_DEL", preview: "****2222" }]);
    render(<EnvKeysSection />);
    await screen.findByText("K_DEL");
    await userEvent.click(screen.getByRole("button", { name: "삭제" }));
    await waitFor(() => {
      expect(
        calls.some((c) => c.method === "DELETE" && c.url.endsWith("/K_DEL")),
      ).toBe(true);
    });
    await waitFor(() => {
      expect(screen.queryByText("K_DEL")).not.toBeInTheDocument();
    });
  });

  it("서버 422(금지 키 등)는 에러 문구로 보여준다", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_url: string, init?: RequestInit) => {
        if ((init?.method ?? "GET") === "PUT") {
          return {
            ok: false,
            status: 422,
            json: async () => ({ detail: "ANTHROPIC_API_KEY은 등록할 수 없다 — OAuth" }),
          } as Response;
        }
        return { ok: true, status: 200, json: async () => [] } as Response;
      }),
    );
    render(<EnvKeysSection />);
    await userEvent.type(
      screen.getByPlaceholderText(/NAVER_CLIENT_ID/),
      "ANTHROPIC_API_KEY",
    );
    await userEvent.type(screen.getByPlaceholderText(/값/), "sk-x");
    await userEvent.click(screen.getByRole("button", { name: "추가" }));
    expect(await screen.findByText(/OAuth/)).toBeInTheDocument();
  });
});
