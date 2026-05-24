/** PipelineResult JSON 다운로드 — Claude 분석 채널.
 *
 * 사용자가 파일을 받아 Claude 채팅에 첨부하면 Claude가 Read tool로 분석.
 * 백엔드 영속 없이 *frontend 메모리 → 사용자 파일 → Claude* 경로.
 * (이슈: .scratch/result-download/issues/01-pipeline-result-json-button.md)
 */

import { timestampSlug } from "./csv";
import type { PipelineResult } from "./types";

/** 워크스페이스 이름을 path-safe 슬러그로 sanitize.
 *
 * 비유효 문자([^a-zA-Z0-9_-])는 `_`로 치환·연속 합침 + 앞뒤 `_-` trim.
 * 백엔드 정규식 `[a-zA-Z0-9_-]+` 가드 하에서는 트리거 안 되지만 frontend도 방어. */
function sanitizeSlug(name: string): string {
  return name
    .replace(/[^a-zA-Z0-9_-]+/g, "_")
    .replace(/^[_-]+|[_-]+$/g, "");
}

/** `{workspace-name 또는 'pipeline-result'}-{YYYYMMDD-HHmmss}.json`. */
export function buildResultFilename(
  workspaceName: string | null,
  now: Date = new Date(),
): string {
  const slug = workspaceName ? sanitizeSlug(workspaceName) : "";
  const base = slug || "pipeline-result";
  return `${base}-${timestampSlug(now)}.json`;
}

/** `JSON.stringify(result, null, 2)` — pretty indent로 사람·Claude 모두 가독. */
export function serializeResultJson(result: PipelineResult): string {
  return JSON.stringify(result, null, 2);
}

/** 브라우저 Blob 다운로드 트리거 — csv.ts `downloadCsv` JSON 변종. */
export function triggerJsonDownload(filename: string, json: string): void {
  const blob = new Blob([json], { type: "application/json;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}
