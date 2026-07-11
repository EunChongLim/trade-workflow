/** AI 조수 모델 선택지 — 설정 모달 selectbox 데이터.
 *
 *  Claude Code OAuth(키 0원)로 쓸 수 있는 모델 ID 큐레이션. 저장된 값이
 *  목록에 없어도(과거 설정·수동 편집) 선택지를 잃지 않도록 helper가
 *  현재 값을 목록에 동적으로 포함한다.
 */

export interface ChatModelOption {
  value: string;
  label: string;
}

/** 서버 기본값(settings.py DEFAULT_CHAT_MODEL)과 동기 — 표시용. */
export const DEFAULT_CHAT_MODEL_ID = "claude-sonnet-4-6";

export const CHAT_MODEL_OPTIONS: ChatModelOption[] = [
  { value: "", label: `기본값 — Sonnet 4.6 (${DEFAULT_CHAT_MODEL_ID})` },
  { value: "claude-sonnet-4-6", label: "Sonnet 4.6 — 균형" },
  { value: "claude-sonnet-5", label: "Sonnet 5 — 최신 균형" },
  { value: "claude-opus-4-8", label: "Opus 4.8 — 고성능" },
  { value: "claude-haiku-4-5-20251001", label: "Haiku 4.5 — 빠름·저비용" },
];

/** 현재 저장값을 포함한 선택지 목록 — 목록 밖의 값이면 맨 뒤에 추가해
 *  select가 저장값을 조용히 바꾸지 않게 한다. */
export function chatModelOptions(current: string): ChatModelOption[] {
  if (!current || CHAT_MODEL_OPTIONS.some((o) => o.value === current)) {
    return CHAT_MODEL_OPTIONS;
  }
  return [
    ...CHAT_MODEL_OPTIONS,
    { value: current, label: `직접 설정된 값 — ${current}` },
  ];
}
