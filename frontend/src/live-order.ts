/** 실주문을 내는 실행인가 — 캔버스 노드·파라미터 패널·실행 버튼·확인
 *  대화상자가 **한 판정점**을 공유한다.
 *
 *  왜 이 파일이 있나: UI/UX 감사가 실측한 마찰 #3 — `실테스트`(KIS 모의계좌에
 *  **실제 주문**)와 `백테스트`(순수 시뮬)의 화면이 드롭다운 안 글자 넉 자를
 *  빼면 픽셀 단위로 같았다. 노드·패널·실행 버튼이 같은 색이고 확인 대화상자도
 *  없었다. 위험을 알아보게 하는 표시는 여러 자리에 나눠 붙는데, 판정이 갈리면
 *  "노드는 빨간데 버튼은 파란" 상태가 생긴다. 그래서 판정은 여기 하나뿐이다.
 *
 *  모드 목록 자체는 `validate.ts`의 `ORDER_PLACING_TRADE_MODES`(백엔드
 *  미러)를 재사용한다 — 여기서 다시 적으면 두 벌이 갈린다.
 *
 *  **분석 평면은 건드리지 않는다**: `백테스트`는 이 파일의 어떤 함수도
 *  참으로 만들지 못한다. 마찰은 주문이 나가는 실행에만 붙는다.
 */

import type { Node } from "@xyflow/react";

import type { CanvasNodeData } from "./CanvasNode";
import { ORDER_PLACING_TRADE_MODES, tradeMode } from "./validate";

/** 노드 하나가 **실제 주문을 내는** Trade인가.
 *
 *  `mode` 미지정은 백엔드 기본값(백테스트)이라 거짓 — `tradeMode`가 그 규약을
 *  소유한다. 우회(bypass) 노드는 실행되지 않으므로 주문도 나가지 않는다. */
export function isOrderPlacingTrade(
  type: string,
  params: Record<string, unknown> | undefined,
  disabled = false,
): boolean {
  if (type !== "trade" || disabled) return false;
  return (ORDER_PLACING_TRADE_MODES as readonly string[]).includes(
    tradeMode(params ?? {}),
  );
}

/** 주문이 닿는 계좌 — 사용자가 확인 대화상자에서 읽을 이름.
 *
 *  `실테스트`도 "모의"라는 이름 때문에 시뮬레이션으로 읽히기 쉽지만 KIS
 *  모의투자 서버에 **실제 주문 전문**이 나간다. 그 사실을 이름에 박아 둔다. */
export function accountLabel(mode: string): string {
  return mode === "실운영"
    ? "KIS 실계좌 (실제 자금)"
    : "KIS 모의계좌 (실제 주문 전송)";
}

export interface OrderPlacingNode {
  id: string;
  label: string;
  mode: string;
  /** 이 실행이 낼 수 있는 최대 신규 진입 종목 수 — 없으면 null. */
  maxPositions: number | null;
}

/** 캔버스에서 주문을 내는 Trade 노드들을 뽑는다 (없으면 빈 배열). */
export function collectOrderPlacingNodes(nodes: Node[]): OrderPlacingNode[] {
  const out: OrderPlacingNode[] = [];
  for (const n of nodes) {
    const data = n.data as CanvasNodeData | undefined;
    if (!data) continue;
    if (!isOrderPlacingTrade(data.type, data.params, data.disabled === true)) {
      continue;
    }
    const raw = data.params?.["max_positions"];
    out.push({
      id: n.id,
      label: data.label ?? data.type,
      mode: tradeMode(data.params ?? {}),
      maxPositions: typeof raw === "number" && Number.isFinite(raw) ? raw : null,
    });
  }
  return out;
}

/** 실행 직전 확인 문구 — 주문 노드가 없으면 null(=마찰 없음).
 *
 *  무엇이 일어나는지를 **계좌 이름과 종목 수 상한**으로 적는다. 실제 주문
 *  종목 수는 발굴 결과에 달려 실행 전에는 알 수 없으므로, 알 수 있는 것
 *  (계좌·상한)만 적고 모르는 것은 모른다고 적는다. */
export function orderPlacingRunConfirm(nodes: OrderPlacingNode[]): string | null {
  if (nodes.length === 0) return null;
  const lines = nodes.map((n) => {
    const cap =
      n.maxPositions === null
        ? "최대 종목 수 미지정"
        : `최대 ${n.maxPositions}종목`;
    return `  • ${n.label} (${n.id}) · ${n.mode} → ${accountLabel(n.mode)} · ${cap}`;
  });
  return (
    "⚠ 실주문 실행 — 시뮬레이션이 아닙니다.\n\n" +
    "아래 Trade 노드가 이번 실행에서 실제 매수·매도 주문을 전송합니다:\n\n" +
    `${lines.join("\n")}\n\n` +
    "실제 주문 종목은 이번 실행의 발굴 결과에 따라 정해집니다 (위는 상한).\n\n" +
    "계속할까요?"
  );
}

/** 헤더 실행 버튼 문구 — 주문 실행이면 무엇을 누르는지 버튼 자신이 말한다. */
export function runButtonLabel(orderPlacing: boolean): string {
  return orderPlacing ? "⚠ 실주문 실행" : "실행";
}
