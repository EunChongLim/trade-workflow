/** 자동매매 "지금 살아 있나 · 다음엔 언제 도나" — 헤더 배지의 순수 판정.
 *
 *  UI/UX 감사 마찰 #10·#6이 여기 있다:
 *   - 스케줄러는 **앱 프로세스 안에서** 산다(`main.py` lifespan의 APScheduler).
 *     터미널을 닫으면 자동매매가 조용히 멈추는데, 그 사실을 알려 주는 화면이
 *     없었다. 브라우저 탭은 그대로 떠 있으므로 사용자는 계속 "돌고 있다"고
 *     믿는다.
 *   - 헤더의 자동매매 진입점은 라벨 없는 이모지 하나였고 상태 배지가 없었다.
 *     모달을 열어야만 가동 여부를 알 수 있었다.
 *
 *  **생존 판정의 근거**: 이 앱은 백엔드가 프론트 정적 파일까지 서빙하고,
 *  스케줄러는 그 같은 프로세스 안에 있다. 따라서 *상태 조회가 닿는다 =
 *  프로세스가 살아 있다 = 스케줄러도 살아 있다*. 조회가 끊기면 스케줄러도
 *  멈춘 것으로 본다. 이건 추정이 아니라 같은 프로세스라는 사실의 귀결이다.
 *
 *  KIS를 부르지 않는다: `/autotrade/status`는 SettingsStore 2키 + 로컬 원장의
 *  마지막 처리 거래일만 읽는다. 모달이 열자마자 KIS 잔고를 쏘던 것(감사 F1)과
 *  달리 폴링해도 레이트 리밋에 닿지 않는다.
 *
 *  **활성화 확인 문구도 여기 산다**(마찰 #4): "무엇이 일어나는가"의 핵심이
 *  *다음 무인 실행이 언제인가*라서, 그 계산을 소유한 이 파일이 문구도 만든다.
 *  두 벌이 되면 배지는 "8월 19일 15:40"인데 확인창은 다른 시각을 말하게 된다.
 */

import { accountLabel } from "./live-order";
import type { AutotradeStatus } from "./types";

/** 백엔드 `autotrade/scheduler.py`의 `EOD_HOUR`/`EOD_MINUTE` 미러.
 *
 *  KSE 정규장 15:30 마감 + 일봉 확정 버퍼. 백엔드 상수라 API로 받아오는 편이
 *  이상적이지만 `/autotrade/status`는 이 값을 주지 않는다(확장은 백엔드 담당
 *  범위). 값이 바뀌면 여기도 함께 바꿔야 한다 — 그래서 이름과 출처를 박아 둔다. */
export const EOD_HOUR = 15;
export const EOD_MINUTE = 40;

/** KST는 UTC+9 고정 (대한민국은 서머타임 없음). */
const KST_OFFSET_MS = 9 * 60 * 60 * 1000;

const WEEKDAY_KO = ["일", "월", "화", "수", "목", "금", "토"];

interface KstParts {
  year: number;
  month: number; // 0-based
  day: number;
  weekday: number; // 0=일
}

function kstParts(epochMs: number): KstParts {
  const shifted = new Date(epochMs + KST_OFFSET_MS);
  return {
    year: shifted.getUTCFullYear(),
    month: shifted.getUTCMonth(),
    day: shifted.getUTCDate(),
    weekday: shifted.getUTCDay(),
  };
}

function kstEpoch(
  year: number,
  month: number,
  day: number,
  hour: number,
  minute: number,
): number {
  return Date.UTC(year, month, day, hour, minute) - KST_OFFSET_MS;
}

/** 다음 EOD 틱 시각 — KST 15:40, 주말 제외.
 *
 *  cron은 주말에도 뜨지만 `run_eod`가 영업일이 아니라 아무 일도 하지 않으므로
 *  "다음 실행"으로 보여 줄 값이 아니다. **공휴일은 알 수 없다** — 영업일 판정은
 *  KIS 일봉에서 유도하는 백엔드 몫이라 프론트는 주말까지만 거른다. 그래서
 *  이 값은 "가장 이른 후보"이고, 툴팁이 그렇게 말한다. */
export function nextEodRun(now: Date): Date {
  const t = now.getTime();
  const { year, month, day } = kstParts(t);
  let candidate = kstEpoch(year, month, day, EOD_HOUR, EOD_MINUTE);
  // 지났거나 주말이면 하루씩 민다 (달·해 경계는 Date.UTC가 정규화).
  for (let i = 0; i < 10; i += 1) {
    const wd = kstParts(candidate).weekday;
    if (candidate > t && wd !== 0 && wd !== 6) return new Date(candidate);
    const p = kstParts(candidate);
    candidate = kstEpoch(p.year, p.month, p.day + 1, EOD_HOUR, EOD_MINUTE);
  }
  return new Date(candidate);
}

/** "8월 19일(수) 15:40 KST" — 사용자가 시계와 대조할 수 있는 형태. */
export function formatEodRun(at: Date): string {
  const p = kstParts(at.getTime());
  const hh = String(EOD_HOUR).padStart(2, "0");
  const mm = String(EOD_MINUTE).padStart(2, "0");
  return `${p.month + 1}월 ${p.day}일(${WEEKDAY_KO[p.weekday]}) ${hh}:${mm} KST`;
}

export type AutotradeTone = "active" | "stopped" | "idle" | "unreachable";

export interface AutotradeBadge {
  tone: AutotradeTone;
  /** 배지에 찍히는 짧은 말 — 헤더 폭을 먹지 않는 길이. */
  text: string;
  /** 헤더에 함께 노출되는 한 줄 — 없으면 null. */
  hint: string | null;
  /** 툴팁 전문 — 사유·다음 실행·마지막 확인 시각. */
  title: string;
}

function fmtClock(at: Date | null): string {
  if (!at) return "확인 전";
  return at.toLocaleTimeString();
}

/** 헤더 배지 — 네 상태를 **서로 다른 말**로 구분한다.
 *
 *  감사가 최고 심각도로 꼽은 실패가 "장애를 비활성이라고 표시"였다. 여기서도
 *  같은 함정을 피한다: 조회가 닿지 않는 것(`unreachable`)은 "중지"도
 *  "대기"도 아니다 — **모른다**고 말한다. */
export function deriveAutotradeBadge(args: {
  status: AutotradeStatus | null;
  reachable: boolean;
  checkedAt: Date | null;
  now: Date;
}): AutotradeBadge {
  const { status, reachable, checkedAt, now } = args;

  if (!reachable || status === null) {
    return {
      tone: "unreachable",
      text: "연결 끊김",
      hint: "⚠ 서버 응답 없음 — 스케줄러 정지",
      title:
        "자동매매 상태를 읽지 못했습니다 — 가동 여부를 알 수 없습니다.\n" +
        "EOD 스케줄러는 백엔드 프로세스 안에서 돕니다: 서버가 꺼졌다면 " +
        "자동매매도 함께 멈춰 있습니다.\n" +
        `마지막 성공 확인: ${fmtClock(checkedAt)}`,
    };
  }

  const next = nextEodRun(now);
  const lastDay = status.last_processed_trade_day ?? "없음";

  if (status.stopped) {
    return {
      tone: "stopped",
      text: "중지",
      hint: "⛔ 트레이딩 중지 — 자동 실행 안 함",
      title:
        "트레이딩 중지 상태입니다 — 스케줄러는 살아 있지만 주문을 내지 " +
        "않습니다.\n" +
        `사유: ${status.stopped_reason ?? "(기록 없음)"}\n` +
        `마지막 처리 거래일: ${lastDay}`,
    };
  }

  if (status.active) {
    return {
      tone: "active",
      text: "가동 중",
      hint: `⏱ 다음 실행 ${formatEodRun(next)}`,
      title:
        "자동매매 가동 중 — 매 영업일 EOD에 활성 스펙이 무인 실행됩니다.\n" +
        `다음 실행(가장 이른 후보): ${formatEodRun(next)}\n` +
        "공휴일이면 건너뛰고 다음 영업일에 실행됩니다.\n" +
        `마지막 처리 거래일: ${lastDay}\n` +
        `상태 확인: ${fmtClock(checkedAt)}`,
    };
  }

  return {
    tone: "idle",
    text: "대기",
    hint: null,
    title:
      "활성 스펙이 없습니다 — 자동으로 실행되는 것이 없습니다.\n" +
      "캔버스를 활성화하면 매 영업일 EOD에 무인 실행됩니다.\n" +
      `마지막 처리 거래일: ${lastDay}`,
  };
}

/** 자동매매를 켜기 직전에 읽는 사실들 — 확인 대화상자 하나로 모은다. */
export interface ActivationConfirmArgs {
  /** 활성화될 스펙의 노드 수. */
  nodeCount: number;
  /** 그 스펙의 Trade 노드 실행 모드들 — 어느 계좌로 나가는지의 근거. */
  tradeModes: string[];
  /** 이미 활성 스펙이 있나 — **모르면 `null`**(조회 실패). */
  replacing: boolean | null;
  now: Date;
}

/** 활성화 확인 문구 — 마찰 #4.
 *
 *  감사가 실측한 위계 역전: 화면 배치만 바꾸는 노드 자동 정렬에는 확인이 있고,
 *  **계좌에 주문을 내는 무인 데몬을 켜는 데는** 없었다. 실행 버튼 쪽
 *  (`live-order.ts`의 `orderPlacingRunConfirm`)과 같은 패턴으로 적는다:
 *  아는 것(계좌·스펙·다음 실행 시각·덮어쓰기 여부)만 적고, 모르는 것은
 *  **모른다고 적는다**.
 *
 *  중지에는 확인이 없다 — 안전한 방향에는 마찰을 두지 않는다. */
export function activationConfirmText(a: ActivationConfirmArgs): string {
  const accounts = Array.from(new Set(a.tradeModes.map(accountLabel)));
  const account =
    accounts.length > 0
      ? accounts.join(" · ")
      : "Trade 노드 없음 — 백엔드가 거부합니다";
  const replaceLine =
    a.replacing === null
      ? "기존 활성 스펙: 조회에 실패해 알 수 없음 — 있었다면 이 스펙이 덮어씁니다 (되돌리기 없음)."
      : a.replacing
        ? "기존 활성 스펙이 이 스펙으로 교체됩니다 (되돌리기 없음)."
        : "현재 활성 스펙은 없습니다.";
  return (
    "⚠ 자동매매 활성화 — 이후 사람 확인 없이 주문이 나갑니다.\n\n" +
    `대상 계좌: ${account}\n` +
    `활성화할 스펙: 노드 ${a.nodeCount}개 · Trade 모드 ${
      a.tradeModes.length > 0 ? a.tradeModes.join(", ") : "없음"
    }\n` +
    `${replaceLine}\n` +
    `다음 무인 실행: ${formatEodRun(
      nextEodRun(a.now),
    )} (가장 이른 후보 · 공휴일이면 다음 영업일)\n\n` +
    "이후 매 영업일 EOD마다 이 스펙이 무인 실행됩니다.\n\n" +
    "활성화할까요?"
  );
}
