/** 자동매매 생존·다음 실행 표시 (감사 마찰 #10·#6).
 *
 *  고정하는 것 둘:
 *   1. 다음 EOD 시각 계산이 KST·주말·날짜 경계에서 맞는가
 *   2. "장애를 비활성으로 표시"하지 않는가 — 조회 실패는 **모른다**로 갈린다
 */

import { describe, expect, it } from "vitest";

import {
  EOD_HOUR,
  EOD_MINUTE,
  activationConfirmText,
  deriveAutotradeBadge,
  formatEodRun,
  nextEodRun,
} from "./autotrade-health";
import type { AutotradeStatus } from "./types";

/** KST 벽시계 → Date (UTC+9 고정). */
function kst(
  y: number,
  m: number,
  d: number,
  h: number,
  min: number,
): Date {
  return new Date(Date.UTC(y, m - 1, d, h, min) - 9 * 60 * 60 * 1000);
}

const ACTIVE: AutotradeStatus = {
  active: true,
  stopped: false,
  stopped_reason: null,
  last_processed_trade_day: "2026-08-18",
  has_active_spec: true,
  active_spec_key: "user/jeonhwang-v1",
  active_spec_activated_at: "2026-08-19T07:05:00+00:00",
};

describe("nextEodRun", () => {
  it("백엔드 상수와 같은 시각 — scheduler.py EOD_HOUR/EOD_MINUTE 미러", () => {
    expect([EOD_HOUR, EOD_MINUTE]).toEqual([15, 40]);
  });

  it("같은 날 15:40 이전이면 그날 15:40", () => {
    // 2026-08-19는 수요일
    expect(nextEodRun(kst(2026, 8, 19, 9, 0)).getTime()).toBe(
      kst(2026, 8, 19, 15, 40).getTime(),
    );
  });

  it("15:40을 지나면 다음 영업일", () => {
    expect(nextEodRun(kst(2026, 8, 19, 15, 41)).getTime()).toBe(
      kst(2026, 8, 20, 15, 40).getTime(),
    );
  });

  it("정각 15:40에는 이미 이번 틱이 떴다고 보고 다음으로 넘긴다", () => {
    expect(nextEodRun(kst(2026, 8, 19, 15, 40)).getTime()).toBe(
      kst(2026, 8, 20, 15, 40).getTime(),
    );
  });

  it("금요일 장 마감 후는 월요일로 — 주말 틱은 아무 일도 하지 않는다", () => {
    // 2026-08-21 금 → 2026-08-24 월
    expect(nextEodRun(kst(2026, 8, 21, 16, 0)).getTime()).toBe(
      kst(2026, 8, 24, 15, 40).getTime(),
    );
  });

  it("토요일에 열어도 월요일을 가리킨다", () => {
    expect(nextEodRun(kst(2026, 8, 22, 10, 0)).getTime()).toBe(
      kst(2026, 8, 24, 15, 40).getTime(),
    );
  });

  it("월말·연말 경계를 넘긴다", () => {
    // 2026-12-31 목 15:41 → 2027-01-01 금
    expect(nextEodRun(kst(2026, 12, 31, 15, 41)).getTime()).toBe(
      kst(2027, 1, 1, 15, 40).getTime(),
    );
  });

  it("UTC 자정 근처(=KST 오전 9시)에도 그날 15:40을 고른다", () => {
    // UTC 2026-08-19 00:30 = KST 09:30
    expect(nextEodRun(new Date("2026-08-19T00:30:00Z")).getTime()).toBe(
      kst(2026, 8, 19, 15, 40).getTime(),
    );
  });
});

describe("formatEodRun", () => {
  it("KST 벽시계로 읽힌다 (브라우저 로컬 타임존과 무관)", () => {
    expect(formatEodRun(kst(2026, 8, 19, 15, 40))).toBe(
      "8월 19일(수) 15:40 KST",
    );
  });
});

describe("deriveAutotradeBadge", () => {
  const now = kst(2026, 8, 19, 9, 0);

  it("가동 중 — 다음 실행 시각이 화면 문구에 들어간다", () => {
    const b = deriveAutotradeBadge({
      status: ACTIVE,
      reachable: true,
      checkedAt: now,
      now,
    });
    expect(b.tone).toBe("active");
    expect(b.text).toBe("가동 중");
    expect(b.hint).toContain("8월 19일(수) 15:40");
  });

  it("조회 실패는 '비활성'이 아니라 '모른다'다 — 감사 최고 심각도 함정", () => {
    const b = deriveAutotradeBadge({
      status: null,
      reachable: false,
      checkedAt: now,
      now,
    });
    expect(b.tone).toBe("unreachable");
    expect(b.text).not.toContain("대기");
    expect(b.title).toContain("알 수 없");
    expect(b.hint).toContain("서버 응답 없음");
  });

  it("트레이딩 중지는 사유를 툴팁에 싣는다", () => {
    const b = deriveAutotradeBadge({
      status: {
        ...ACTIVE,
        active: false,
        stopped: true,
        stopped_reason: "KIS 잔고 조회 실패",
      },
      reachable: true,
      checkedAt: now,
      now,
    });
    expect(b.tone).toBe("stopped");
    expect(b.title).toContain("KIS 잔고 조회 실패");
  });

  it("활성 스펙 없음은 '대기' — 다음 실행 문구를 달지 않는다", () => {
    const b = deriveAutotradeBadge({
      status: {
        active: false,
        stopped: false,
        stopped_reason: null,
        last_processed_trade_day: null,
        has_active_spec: false,
        active_spec_key: null,
        active_spec_activated_at: null,
      },
      reachable: true,
      checkedAt: now,
      now,
    });
    expect(b.tone).toBe("idle");
    expect(b.hint).toBeNull();
  });
});

describe("activationConfirmText", () => {
  const now = kst(2026, 8, 19, 9, 0);

  it("어느 계좌·어떤 스펙·다음 실행 시각을 적는다 (감사 마찰 #4)", () => {
    const t = activationConfirmText({
      nodeCount: 7,
      tradeModes: ["실테스트"],
      replacing: false,
      now,
    });
    expect(t).toContain("KIS 모의계좌");
    expect(t).toContain("노드 7개");
    expect(t).toContain("8월 19일(수) 15:40");
    expect(t).toContain("현재 활성 스펙은 없습니다");
  });

  it("덮어쓰기는 되돌릴 수 없다고 적는다", () => {
    expect(
      activationConfirmText({
        nodeCount: 3,
        tradeModes: ["실테스트"],
        replacing: true,
        now,
      }),
    ).toContain("교체됩니다 (되돌리기 없음)");
  });

  it("기존 스펙을 모르면 모른다고 적는다 — 조회 실패를 '없음'으로 찍지 않는다", () => {
    const t = activationConfirmText({
      nodeCount: 3,
      tradeModes: ["실테스트"],
      replacing: null,
      now,
    });
    expect(t).toContain("알 수 없음");
    expect(t).not.toContain("현재 활성 스펙은 없습니다");
  });

  it("실운영은 실계좌라고 적는다 — 계좌 이름은 live-order.ts 한 곳에서 온다", () => {
    expect(
      activationConfirmText({
        nodeCount: 3,
        tradeModes: ["실운영"],
        replacing: false,
        now,
      }),
    ).toContain("실계좌");
  });
});
