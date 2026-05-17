import type {
  ApiError,
  NodeMeta,
  PipelineRunEvent,
  PipelineSpec,
} from "./types";

const API_BASE = "/api";
const WS_BASE = "/ws";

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

/** 동시 in-flight KIS 요청 캡 (ADR 0004 "추가"). */
export interface AppSettings {
  max_inflight: number;
}

export async function getSettings(): Promise<AppSettings> {
  const res = await fetch(`${API_BASE}/settings`);
  if (!res.ok) throw await readError(res);
  return res.json();
}

export async function putSettings(
  maxInflight: number,
): Promise<AppSettings> {
  const res = await fetch(`${API_BASE}/settings`, {
    method: "PUT",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ max_inflight: maxInflight }),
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

/** 실행 중 WebSocket 핸들 — `cancel()`로 협력적 중단 요청, `close()`로 강제 종료. */
export interface PipelineRunHandle {
  cancel(): void;
  close(): void;
}

/** WebSocket으로 PipelineSpec을 실행하면서 진행 이벤트를 콜백으로 전달. */
export function runPipelineStream(
  spec: PipelineSpec,
  onEvent: (event: PipelineRunEvent) => void,
): PipelineRunHandle {
  const scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${scheme}//${window.location.host}${WS_BASE}/pipeline/run`);

  ws.onopen = () => {
    ws.send(JSON.stringify({ spec }));
  };
  ws.onmessage = (e) => {
    try {
      const event = JSON.parse(e.data) as PipelineRunEvent;
      onEvent(event);
    } catch (err) {
      onEvent({
        type: "fatal",
        message: `invalid event payload: ${(err as Error).message}`,
      });
    }
  };
  ws.onerror = () => {
    onEvent({ type: "fatal", message: "WebSocket error" });
  };
  // onclose는 done/cancelled/fatal 이후 자연 종료 — 추가 이벤트 발행 없음.

  return {
    cancel: () => {
      if (ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: "cancel" }));
      }
    },
    close: () => {
      ws.close();
    },
  };
}
