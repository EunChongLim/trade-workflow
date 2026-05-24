/** Claude–Canvas 워크스페이스 동기화 (ADR 0007) — 프론트 API 클라이언트 +
 *  복제 이름 충돌 회피 헬퍼.
 */

import type { PipelineSpec } from "./types";

const API_BASE = "/api";

export type WorkspaceNamespace = "user" | "claude";

export interface Workspace {
  namespace: WorkspaceNamespace;
  name: string;
  spec: PipelineSpec;
  label: string | null;
  description: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkspaceMeta {
  namespace: WorkspaceNamespace;
  name: string;
  label: string | null;
  description: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkspaceUpsert {
  spec: PipelineSpec;
  label?: string | null;
  description?: string | null;
}

/** ``base`` 이름이 ``existingNames``에 있으면 첫 빈 ``base-N`` 후보(N≥2)를 반환.
 *  복제 액션에서 ``user/<claude-name>`` 충돌 시 자동 suffix에 쓰인다.
 *
 *  - `nextAvailableName("h1", [])` → `"h1"`
 *  - `nextAvailableName("h1", ["h1"])` → `"h1-2"`
 *  - `nextAvailableName("h1", ["h1", "h1-2", "h1-5"])` → `"h1-3"` (첫 빈 자리)
 */
export function nextAvailableName(
  base: string,
  existingNames: string[],
): string {
  const taken = new Set(existingNames);
  if (!taken.has(base)) return base;
  for (let i = 2; ; i++) {
    const candidate = `${base}-${i}`;
    if (!taken.has(candidate)) return candidate;
  }
}

export async function listWorkspaces(
  prefix: WorkspaceNamespace,
): Promise<WorkspaceMeta[]> {
  const res = await fetch(`${API_BASE}/workspaces?prefix=${prefix}`);
  if (!res.ok) throw new Error(`listWorkspaces failed: HTTP ${res.status}`);
  return res.json();
}

export async function getWorkspace(
  namespace: WorkspaceNamespace,
  name: string,
): Promise<Workspace> {
  const res = await fetch(`${API_BASE}/workspaces/${namespace}/${name}`);
  if (!res.ok) throw new Error(`getWorkspace failed: HTTP ${res.status}`);
  return res.json();
}

export async function putWorkspace(
  namespace: WorkspaceNamespace,
  name: string,
  body: WorkspaceUpsert,
): Promise<Workspace> {
  const res = await fetch(`${API_BASE}/workspaces/${namespace}/${name}`, {
    method: "PUT",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`putWorkspace failed: HTTP ${res.status}`);
  return res.json();
}

export async function deleteWorkspace(
  namespace: WorkspaceNamespace,
  name: string,
): Promise<void> {
  const res = await fetch(`${API_BASE}/workspaces/${namespace}/${name}`, {
    method: "DELETE",
  });
  if (!res.ok) throw new Error(`deleteWorkspace failed: HTTP ${res.status}`);
}
