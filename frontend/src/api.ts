import type {
  ApiError,
  NodeMeta,
  PipelineResult,
  PipelineSpec,
} from "./types";

const API_BASE = "/api";

export class ApiCallError extends Error {
  readonly status: number;
  readonly payload: ApiError;

  constructor(status: number, payload: ApiError) {
    super(payload.detail || `HTTP ${status}`);
    this.status = status;
    this.payload = payload;
  }
}

export async function getNodes(): Promise<NodeMeta[]> {
  const res = await fetch(`${API_BASE}/nodes`);
  if (!res.ok) throw await readError(res);
  return res.json();
}

export async function runPipeline(spec: PipelineSpec): Promise<PipelineResult> {
  const res = await fetch(`${API_BASE}/pipeline/run`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(spec),
  });
  if (!res.ok) throw await readError(res);
  return res.json();
}

async function readError(res: Response): Promise<ApiCallError> {
  let payload: ApiError = { detail: `HTTP ${res.status}` };
  try {
    payload = await res.json();
  } catch {
    /* keep default */
  }
  return new ApiCallError(res.status, payload);
}
