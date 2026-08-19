/** 좁은 화면 레이아웃 회귀 고정 (감사 F-14).
 *
 *  ⚠️ 한계를 먼저 적는다: jsdom은 그리드를 계산하지 않는다. **이 테스트는
 *  픽셀을 증명하지 못한다** — 실제 폭(1440/1280/1024/900/375)은 라이브
 *  측정으로 확인했고, 여기서는 그 결론을 만든 **규칙 세 개가 지워지지
 *  않았는지**만 못 박는다. 셋 다 "한 줄 되돌리면 조용히 재발"하는 종류라
 *  텍스트 수준이라도 고정할 값이 있다.
 */

import { describe, expect, it } from "vitest";

import APP_CSS from "./App.module.css?raw";
import GLOBAL_CSS from "./global.css?raw";
import MAIN from "./main.tsx?raw";

function stripComments(text: string): string {
  return text.replace(/\/\*[\s\S]*?\*\//g, "");
}

const APP = stripComments(APP_CSS);
const GLOBAL = stripComments(GLOBAL_CSS);

describe("좁은 화면 레이아웃", () => {
  it("문서 여백이 리셋돼 있고 앱에 실제로 실려 있다 (전 해상도 8px 가로 스크롤)", () => {
    expect(GLOBAL).toMatch(/body\s*\{[^}]*margin:\s*0/);
    expect(MAIN).toContain('import "./global.css"');
  });

  it("패널 트랙은 줄어들 수 있고 캔버스는 하한을 갖는다 (캔버스 0 소멸)", () => {
    const tracks = [...APP.matchAll(/grid-template-columns:([^;]*);/g)].map((m) =>
      m[1].replace(/\s+/g, " ").trim(),
    );
    expect(tracks.length).toBeGreaterThanOrEqual(2); // .layout · .layoutWithChat
    for (const track of tracks) {
      // 패널은 minmax(0, …) — 고정 폭으로 돌아가면 캔버스가 다시 다 흡수한다.
      for (const panel of ["--w-library", "--w-sidebar"]) {
        expect(track).toContain(`minmax(0, var(${panel}))`);
      }
      // 캔버스 1fr에는 하한이 있고, 그 하한은 뷰포트보다 클 수 없다.
      expect(track).toContain("minmax(min(var(--w-canvas-min), 100%), 1fr)");
    }
    expect(APP).toMatch(/--w-canvas-min:\s*\d+px/);
  });

  it("헤더 줄바꿈 구간이 헤더 자연폭 위에 있다 (PRD S2 탭 추가 후)", () => {
    // `오늘 / 캔버스` 탭이 들어오며 헤더 자연폭이 1287 → 1499로 늘었다.
    // 줄바꿈 구간이 그 아래면 1280~1440에서 헤더가 자기 안에서 스크롤하고
    // 오른쪽 끝의 [실행]이 화면 밖으로 밀린다(실측). 구간을 자연폭 위로.
    const bp = APP.match(/@media \(max-width:\s*(\d+)px\)\s*\{\s*\.title/)?.[1];
    expect(Number(bp)).toBeGreaterThanOrEqual(1500);
  });

  it("셸이 가로로 넘칠 통로를 막아 둔다 (100vw · 헤더 min-content)", () => {
    expect(APP).not.toContain("100vw");
    // 헤더는 버튼 min-content가 그리드를 넓히지 못하게 스스로 끊는다.
    const header = APP.match(/\.header\s*\{[^}]*\}/)?.[0] ?? "";
    expect(header).toMatch(/min-width:\s*0/);
    expect(header).toMatch(/overflow-x:\s*auto/);
  });
});
