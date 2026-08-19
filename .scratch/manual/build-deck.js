const P = require("pptxgenjs");
const path = require("path");

const SHOTS = "C:/Users/ecLim/Desktop/ToyProject/swing-trader/.scratch/manual/shots";
const OUT = "C:/Users/ecLim/Desktop/ToyProject/swing-trader/.scratch/manual/swing-trader-사용설명서.pptx";

// ── 팔레트: 앱 자신의 색에서 끌어왔다 (accent 0a84ff = 앱 토큰 그대로)
const NAVY = "0B2545";
const NAVY_SOFT = "1B3A5C";
const ACCENT = "0A84FF";
const ICE = "CFE3FA";
const INK = "1A1A1A";
const BODY = "3A3A3F";
const MUTED = "6E6E73";
const LINE = "E5E5E7";
const TINT = "F2F7FE";
const WARN = "B36B00";
const WARN_BG = "FFF6E6";
const GOOD = "1E7A3C";
const BAD = "B3261E";
const WHITE = "FFFFFF";

const KR = "맑은 고딕";

// 캡처 원본 크기 (fit 계산용)
const DIM = {
  "01-login.png": [1440, 900], "02-settings-modal.png": [1440, 900],
  "03-settings-telegram.png": [740, 560], "04-settings-claude.png": [640, 500],
  "05-canvas-full.png": [1440, 900], "06-library-panel.png": [335, 750],
  "07-param-trade.png": [362, 430], "08-running-progress.png": [1440, 900],
  "09-result-metrics.png": [359, 777], "10-result-equity.png": [359, 290],
  "11-result-trades.png": [560, 777], "12-autotrade-before.png": [1440, 900],
  "13-autotrade-active.png": [1440, 900], "14-today-never-refreshed.png": [1440, 900],
  "15-today-refreshed.png": [1440, 900], "16-today-account.png": [660, 280],
  "17-today-positions.png": [1404, 170], "18-today-orders.png": [1404, 267],
  "19-run-history.png": [1440, 900], "20-run-compare.png": [1440, 900],
  "20b-run-compare-specdiff.png": [1440, 900], "21-section-failure.png": [950, 455],
  // 모달만 잘라낸 판 — 전체 화면을 줄이면 정작 보여줄 내용이 안 읽힌다
  "01-login-crop.png": [500, 345], "16-today-account-crop.png": [620, 280],
  "12-autotrade-before-crop.png": [584, 683], "13-autotrade-active-crop.png": [584, 667],
  "19-run-history-crop.png": [736, 319], "21-section-failure-crop.png": [950, 359],
  "21-active-spec-crop.png": [466, 132], "22-ai-panel-crop.png": [446, 852], "20-run-compare-crop.png": [1152, 422],
  "20b-run-compare-specdiff-crop.png": [1152, 508],
  "22-ai-panel.png": [1440, 900],
};

const pres = new P();
pres.layout = "LAYOUT_WIDE";            // 13.3 x 7.5
const W = 13.3, H = 7.5;
pres.author = "swing-trader";
pres.title = "swing-trader 사용 설명서";

let stepNo = 0;

// ── 이분 탐색용: LIMIT 장까지만 실제로 만든다
const LIMIT = +(process.env.LIMIT || 999);
const OUTF  = process.env.OUTF || OUT;
let _n = 0;
const _add = pres.addSlide.bind(pres);
const NOOP = new Proxy(function () {}, { get: () => () => NOOP, set: () => true, apply: () => NOOP });

// ── 기하 가드: 잘못된 크기를 PowerPoint 가 아니라 빌드가 먼저 잡는다
const MIN = 0.05;
function guardSlide(s, label) {
  ["addText", "addShape", "addImage", "addTable"].forEach((m) => {
    const orig = s[m].bind(s);
    s[m] = (a, b) => {
      const o = (m === "addImage" ? a : b) || {};
      // 치명 — 음수/영 크기는 PowerPoint 가 파일 자체를 못 연다. 즉시 실패시킨다.
      const fatal = [];
      if (o.w !== undefined && o.w < MIN) fatal.push(`w=${o.w}`);
      if (o.h !== undefined && o.h < MIN) fatal.push(`h=${o.h}`);
      if (fatal.length) throw new Error(`[${label}] ${m}: ${fatal.join(", ")} ${typeof a === "string" ? JSON.stringify(a.slice(0, 40)) : ""}`);
      // 경고 — 화면 밖은 장식 블리드일 수 있으니 알리기만 한다. 글자면 진짜 문제다.
      if (m === "addText") {
        const over = [];
        if (o.x !== undefined && o.w !== undefined && o.x + o.w > 13.31) over.push(`right=${(o.x + o.w).toFixed(2)}`);
        if (o.y !== undefined && o.h !== undefined && o.y + o.h > 7.51) over.push(`bottom=${(o.y + o.h).toFixed(2)}`);
        if (over.length) console.warn(`WARN [${label}] 글자가 슬라이드 밖: ${over.join(", ")} ${JSON.stringify(String(a).slice(0, 30))}`);
      }
      return orig(a, b);
    };
  });
  return s;
}

const FROM = +(process.env.FROM || 1);
pres.addSlide = () => { _n += 1; return (_n >= FROM && _n <= LIMIT) ? guardSlide(_add(), `slide ${_n}`) : NOOP; };


// ── 헬퍼 ─────────────────────────────────────────────────────────
/** 박스 안에 비율 유지로 이미지 배치 */
function fit(file, bx, by, bw, bh) {
  const [iw, ih] = DIM[file];
  const s = Math.min(bw / iw, bh / ih);
  const w = iw * s, h = ih * s;
  return { path: path.join(SHOTS, file), x: bx + (bw - w) / 2, y: by + (bh - h) / 2, w, h };
}

function shot(slide, file, bx, by, bw, bh) {
  const o = fit(file, bx, by, bw, bh);
  slide.addShape(pres.ShapeType.rect, {
    x: o.x - 0.035, y: o.y - 0.035, w: o.w + 0.07, h: o.h + 0.07,
    fill: { color: WHITE }, line: { color: LINE, width: 1 },
    shadow: { type: "outer", angle: 90, offset: 2, blur: 8, color: "000000", opacity: 0.13 },
  });
  slide.addImage({ path: o.path, x: o.x, y: o.y, w: o.w, h: o.h });
  return o;
}

/** 본문 슬라이드 뼈대 — 제목 + (선택) 부제 */
function page(title, sub) {
  const s = pres.addSlide();
  s.background = { color: WHITE };
  s.addText(title, {
    x: 0.6, y: 0.42, w: W - 1.2, h: 0.62, margin: 0,
    fontFace: KR, fontSize: 30, bold: true, color: INK, valign: "middle",
  });
  if (sub) {
    s.addText(sub, {
      x: 0.6, y: 1.04, w: W - 1.2, h: 0.4, margin: 0,
      fontFace: KR, fontSize: 14, color: MUTED, valign: "middle",
    });
  }
  return s;
}

/** 어두운 섹션 표지 — 번호 원이 모티프 */
function divider(title, lines) {
  stepNo += 1;
  const s = pres.addSlide();
  s.background = { color: NAVY };
  s.addShape(pres.ShapeType.ellipse, {
    x: 1.0, y: 2.55, w: 1.5, h: 1.5, fill: { color: ACCENT }, line: { color: ACCENT },
  });
  s.addText(String(stepNo), {
    x: 1.0, y: 2.55, w: 1.5, h: 1.5, margin: 0,
    fontFace: KR, fontSize: 58, bold: true, color: WHITE, align: "center", valign: "middle",
  });
  s.addText(title, {
    x: 2.95, y: 2.72, w: 9.3, h: 0.9, margin: 0,
    fontFace: KR, fontSize: 40, bold: true, color: WHITE, valign: "middle",
  });
  s.addText(lines, {
    x: 2.95, y: 3.66, w: 9.3, h: 0.6, margin: 0,
    fontFace: KR, fontSize: 16, color: ICE, valign: "middle",
  });
  return s;
}

/** 노란 주의 박스 */
function note(s, x, y, w, h, text, opts = {}) {
  s.addShape(pres.ShapeType.roundRect, {
    x, y, w, h, rectRadius: 0.06,
    fill: { color: opts.bg || WARN_BG }, line: { color: opts.line || "F0D9A8", width: 1 },
  });
  s.addText(text, {
    x: x + 0.22, y: y + 0.1, w: w - 0.44, h: h - 0.2, margin: 0,
    fontFace: KR, fontSize: opts.size || 13, color: opts.color || WARN, valign: "middle",
  });
}

/** 카드 (연한 파랑 배경) */
function card(s, x, y, w, h, head, bodyText, opts = {}) {
  // 높이를 h 에 맞춰 나눈다 — 예전에 h 가 작으면 본문 높이가 **음수**가 되어
  // PowerPoint 가 파일 자체를 열지 못했다(검증기·LibreOffice 는 통과시킨다).
  const pad = 0.16;
  const headH = Math.min(0.34, (h - pad * 2) * 0.45);
  const bodyH = h - pad * 2 - headH;
  s.addShape(pres.ShapeType.roundRect, {
    x, y, w, h, rectRadius: 0.05,
    fill: { color: opts.bg || TINT }, line: { color: opts.line || "DCE9FA", width: 1 },
  });
  s.addText(head, {
    x: x + 0.24, y: y + pad, w: w - 0.48, h: headH, margin: 0,
    fontFace: KR, fontSize: opts.headSize || 15, bold: true,
    color: opts.headColor || ACCENT, valign: "middle",
  });
  s.addText(bodyText, {
    x: x + 0.24, y: y + pad + headH + 0.04, w: w - 0.48, h: bodyH, margin: 0,
    fontFace: KR, fontSize: opts.size || 12.5, color: BODY, valign: "top", lineSpacingMultiple: 1.25,
  });
}

/** 표 */
function table(s, rows, x, y, w, colW, opts = {}) {
  s.addTable(rows, {
    x, y, w, colW,
    fontFace: KR, fontSize: opts.size || 12.5, color: BODY,
    border: { type: "solid", color: LINE, pt: 1 },
    fill: { color: WHITE },
    rowH: opts.rowH || 0.34, valign: "middle",
    margin: [4, 8, 4, 8],
  });
}

const th = (t) => ({ text: t, options: { bold: true, color: INK, fill: { color: "F5F7FA" } } });

// ══════════════════════════════════════════════════════════════════
// 1. 표지
// ══════════════════════════════════════════════════════════════════
{
  const s = pres.addSlide();
  s.background = { color: NAVY };
  s.addShape(pres.ShapeType.ellipse, { x: 10.4, y: -1.5, w: 5.2, h: 5.2, fill: { color: NAVY_SOFT }, line: { color: NAVY_SOFT } });
  s.addShape(pres.ShapeType.ellipse, { x: 11.6, y: 4.6, w: 2.6, h: 2.6, fill: { color: NAVY_SOFT }, line: { color: NAVY_SOFT } });

  s.addText("swing-trader", {
    x: 1.0, y: 2.25, w: 9.4, h: 1.0, margin: 0,
    fontFace: KR, fontSize: 52, bold: true, color: WHITE, valign: "middle",
  });
  s.addText("사용 설명서", {
    x: 1.0, y: 3.22, w: 9.4, h: 0.8, margin: 0,
    fontFace: KR, fontSize: 34, color: ICE, valign: "middle",
  });
  s.addText("전략을 만들고 · 모의계좌로 굴리고 · 폰으로 보고받는 도구", {
    x: 1.05, y: 4.26, w: 9.4, h: 0.4, margin: 0,
    fontFace: KR, fontSize: 15, color: ICE, valign: "middle",
  });
  s.addText("2026-08-19", {
    x: 1.05, y: 6.35, w: 4, h: 0.35, margin: 0,
    fontFace: KR, fontSize: 12, color: "8FB4DC", valign: "middle",
  });
  s.addNotes("이 설명서는 하루의 순서대로 구성했습니다. 처음 한 번만 하는 설정 → 전략 만들기 → 굴리기 → 매일 확인.");
}

// ══════════════════════════════════════════════════════════════════
// 2. 하루의 흐름
// ══════════════════════════════════════════════════════════════════
{
  const s = page("이 도구가 하는 일", "당신이 정한 규칙대로 매일 알아서 사고팔고, 결과를 폰으로 알려줍니다");

  const steps = [
    ["08:30", "아침 브리핑", "오늘 뭘 살지 미리 알려줌", ACCENT],
    ["09:05", "주문", "어제 정한 대로 시장가 매수", ACCENT],
    ["장중", "체결 알림", "실제로 사졌는지 폰으로", ACCENT],
    ["15:40", "발굴", "오늘 장을 보고 내일 살 종목을 고름", NAVY],
    ["16:00", "마감 보고", "오늘 얼마 벌었는지", NAVY],
  ];
  s.addText("왼쪽에서 오른쪽으로 하루가 흐릅니다 — 다만 15:40에 고른 종목은 그 다음 날 09:05에 삽니다.", {
    x: 0.62, y: 1.62, w: 12.06, h: 0.32, margin: 0,
    fontFace: KR, fontSize: 12.5, color: ACCENT, valign: "middle",
  });
  const bw = 2.28, gap = 0.24, x0 = 0.62, y0 = 2.06, bh = 2.15;
  steps.forEach(([time, head, desc, col], i) => {
    const x = x0 + i * (bw + gap);
    s.addShape(pres.ShapeType.roundRect, {
      x, y: y0, w: bw, h: bh, rectRadius: 0.06,
      fill: { color: WHITE }, line: { color: LINE, width: 1 },
      shadow: { type: "outer", angle: 90, offset: 2, blur: 6, color: "000000", opacity: 0.08 },
    });
    s.addShape(pres.ShapeType.roundRect, {
      x: x + 0.26, y: y0 + 0.26, w: 1.0, h: 0.42, rectRadius: 0.06,
      fill: { color: col }, line: { color: col },
    });
    s.addText(time, {
      x: x + 0.26, y: y0 + 0.26, w: 1.0, h: 0.42, margin: 0,
      fontFace: KR, fontSize: 13, bold: true, color: WHITE, align: "center", valign: "middle",
    });
    s.addText(head, {
      x: x + 0.26, y: y0 + 0.86, w: bw - 0.52, h: 0.4, margin: 0,
      fontFace: KR, fontSize: 17, bold: true, color: INK, valign: "middle",
    });
    s.addText(desc, {
      x: x + 0.26, y: y0 + 1.26, w: bw - 0.52, h: 0.7, margin: 0,
      fontFace: KR, fontSize: 12, color: MUTED, valign: "top", lineSpacingMultiple: 1.2,
    });
    if (i < steps.length - 1) {
      s.addText("›", {
        x: x + bw, y: y0 + 0.75, w: gap, h: 0.5, margin: 0,
        fontFace: KR, fontSize: 20, color: "B0B0B5", align: "center", valign: "middle",
      });
    }
  });

  card(s, 0.62, 4.5, 12.06, 1.0,
    "핵심 — 판단은 어제 끝나 있습니다",
    "15:40에 오늘 장을 보고 내일 살 종목을 정합니다. 다음 날 아침에는 그걸 그대로 집행할 뿐입니다. 아침에 급하게 판단하지 않습니다.");

  note(s, 0.62, 5.72, 12.06, 0.72,
    "지금은 모의계좌(가짜 돈)로만 돕니다. 실계좌 거래는 코드 경로 자체가 없습니다 — 일부러 그렇게 만들었습니다.");
  s.addNotes("실계좌 차단은 ADR 0006의 하드가드다. 소유자 판정보다 먼저 실운영을 거부한다.");
}

// ══════════════════════════════════════════════════════════════════
// 3. 섹션 A
// ══════════════════════════════════════════════════════════════════
divider("처음 한 번만", "계정 · 텔레그램 알림 · AI 연결 — 한 번 해두면 다시 안 해도 됩니다")
  .addNotes("이 세 가지는 최초 1회 설정이다.");

// 4. 로그인
{
  const s = page("로그인 — 소유자 계정을 만듭니다");
  shot(s, "01-login-crop.png", 0.9, 2.0, 6.9, 4.4);
  card(s, 8.5, 1.75, 4.18, 2.2,
    "소유자 (당신)",
    "전략을 만들고, 백테스트하고, 자동매매를 켜고, 계좌를 볼 수 있습니다.\n계좌를 만질 수 있는 유일한 계정입니다.");
  card(s, 8.5, 4.12, 4.18, 2.0,
    "멤버 (나중에 추가)",
    "전략을 만들고 백테스트만 할 수 있습니다.\n계좌·자동매매에는 닿지 않습니다.",
    { bg: "F7F7F9", line: LINE, headColor: MUTED });
  note(s, 8.5, 6.3, 4.18, 0.62,
    "증권사 키가 한 벌뿐이라, 여러 사람 계좌를 서버가 보관하지 않기로 했습니다.", { size: 11.5 });
  s.addNotes("두 평면 경계 — 분석 평면은 사용자별 격리, 거래 평면은 소유자 전용 (ADR 0012).");
}

// 5. 텔레그램
{
  const s = page("텔레그램 알림 켜기", "폰으로 보고받으려면 이것부터 — 순서가 중요합니다");
  shot(s, "03-settings-telegram.png", 6.9, 1.7, 5.8, 4.2);

  const items = [
    ["1", "봇에게 먼저 말을 겁니다", "텔레그램에서 @stock_ec_bot 을 찾아 아무 말이나 한 번 보냅니다."],
    ["2", "chat_id 를 넣습니다", "설정(⚙) → 자동매매 알림 → chat_id 칸에 넣습니다. 캡처의 123456789 자리에 당신의 값 1904284565 를 넣으세요."],
    ["3", "[테스트 전송] 을 누릅니다", "폰에 메시지가 오면 끝입니다."],
  ];
  items.forEach(([n, head, desc], i) => {
    const y = 1.78 + i * 1.28;
    s.addShape(pres.ShapeType.ellipse, { x: 0.66, y, w: 0.5, h: 0.5, fill: { color: ACCENT }, line: { color: ACCENT } });
    s.addText(n, { x: 0.66, y, w: 0.5, h: 0.5, margin: 0, fontFace: KR, fontSize: 16, bold: true, color: WHITE, align: "center", valign: "middle" });
    s.addText(head, { x: 1.32, y: y - 0.03, w: 5.2, h: 0.42, margin: 0, fontFace: KR, fontSize: 16, bold: true, color: INK, valign: "middle" });
    s.addText(desc, { x: 1.32, y: y + 0.39, w: 5.3, h: 0.62, margin: 0, fontFace: KR, fontSize: 12.5, color: BODY, valign: "top", lineSpacingMultiple: 1.2 });
  });

  note(s, 0.62, 5.72, 6.0, 1.18,
    "왜 봇에게 먼저 말을 걸어야 하나\n텔레그램 봇은 자기가 먼저 말을 걸 수 없습니다(스팸 방지 규칙). 사람이 한마디 해야 그때부터 봇이 보낼 수 있습니다.");
  s.addNotes("chat_id는 getUpdates로 읽었다. 봇 토큰은 .env, chat_id는 설정 UI가 정본이다.");
}

// 6. Claude
{
  const s = page("AI 조수 연결 (선택)", "AI는 정리하고 설명만 합니다 — 전략은 건드리지 않습니다");
  shot(s, "04-settings-claude.png", 7.1, 1.75, 5.6, 3.5);

  s.addShape(pres.ShapeType.roundRect, {
    x: 0.62, y: 1.8, w: 6.1, h: 0.95, rectRadius: 0.06,
    fill: { color: "1E1E22" }, line: { color: "1E1E22" },
  });
  s.addText("claude setup-token", {
    x: 0.9, y: 1.8, w: 5.6, h: 0.95, margin: 0,
    fontFace: "Consolas", fontSize: 20, color: "7FD1A0", valign: "middle",
  });
  s.addText("터미널에서 위 명령을 실행하고, 나온 sk-ant-oat… 값을\n설정 → Claude 연결에 붙여넣고 [토큰 저장] → [호출 테스트]", {
    x: 0.66, y: 2.95, w: 6.0, h: 0.9, margin: 0,
    fontFace: KR, fontSize: 13, color: BODY, valign: "top", lineSpacingMultiple: 1.3,
  });

  card(s, 0.62, 4.05, 6.1, 1.55,
    "AI에게 시키는 것",
    "오늘 무슨 일이 있었는지 정리\n왜 이 종목이 걸렸는지 설명\n백테스트 결과 읽어주기");
  note(s, 0.62, 5.78, 12.06, 1.1,
    "왜 설명만 시키나\nAI가 검증된 전략을 조용히 바꾸면, 계좌에서 무엇이 돌고 있는지 알 수 없게 됩니다. 실제로 예전에 그런 일이 한 번 있었습니다.");
  s.addNotes("2026-06 '추세화' 커밋이 책의 손익비 방법론을 일반 추세추종으로 덮었고 사용자가 잡아냈다.");
}

// ══════════════════════════════════════════════════════════════════
// 7. 섹션 B
// ══════════════════════════════════════════════════════════════════
divider("전략 만들기", "노드를 이어 규칙을 만들고, 과거 데이터로 시험해 봅니다")
  .addNotes("백테스트는 실제 돈이 나가지 않는다.");

// 8. 캔버스
{
  const s = page("캔버스 — 노드를 잇습니다", "노드 하나 = 작업 한 칸. 왼쪽에서 오른쪽으로 데이터가 흐릅니다");
  shot(s, "05-canvas-full.png", 0.62, 1.62, 7.9, 5.3);

  const flow = [
    ["전체 시장", "약 2,000 종목", MUTED],
    ["시가총액 필터", "큰 회사만", BODY],
    ["박스권 돌파", "눌려 있다 튀어오른 것만", BODY],
    ["거래량 급증", "사람이 갑자기 몰린 것만", BODY],
    ["점수 · 임계", "상위 몇 개만", BODY],
    ["Trade", "사고판다", ACCENT],
  ];
  s.addText("걸러지는 순서", {
    x: 8.85, y: 1.68, w: 3.9, h: 0.34, margin: 0,
    fontFace: KR, fontSize: 14, bold: true, color: INK, valign: "middle",
  });
  flow.forEach(([head, desc, col], i) => {
    const y = 2.14 + i * 0.79;
    s.addShape(pres.ShapeType.roundRect, {
      x: 8.85, y, w: 3.85, h: 0.62, rectRadius: 0.05,
      fill: { color: i === flow.length - 1 ? TINT : WHITE },
      line: { color: i === flow.length - 1 ? "DCE9FA" : LINE, width: 1 },
    });
    s.addText(head, { x: 9.05, y: y + 0.04, w: 1.9, h: 0.28, margin: 0, fontFace: KR, fontSize: 12.5, bold: true, color: col, valign: "middle" });
    s.addText(desc, { x: 9.05, y: y + 0.3, w: 3.5, h: 0.26, margin: 0, fontFace: KR, fontSize: 10.5, color: MUTED, valign: "middle" });
    if (i < flow.length - 1) {
      s.addText("↓", { x: 8.85, y: y + 0.6, w: 3.85, h: 0.19, margin: 0, fontFace: KR, fontSize: 11, color: "B0B0B5", align: "center", valign: "middle" });
    }
  });
  s.addNotes("각 칸이 종목을 걸러내서 마지막에 몇 개만 남는다.");
}

// 9. 라이브러리
{
  const s = page("노드 고르기", "왼쪽 라이브러리에서 끌어다 놓습니다 — 전부 43개");
  shot(s, "06-library-panel.png", 0.62, 1.62, 3.3, 5.3);

  const rows = [
    [th("갈래"), th("하는 일"), th("예")],
    ["source", "종목을 가져온다", "전체 시장, 지수"],
    ["filter", "조건에 맞는 것만 남긴다", "시가총액, 거래량 급증"],
    ["score", "점수를 매긴다", "상대강도, 변동성"],
    ["combine", "여러 결과를 합친다", "교집합, 합집합"],
    ["liquidation", "언제 팔지 정한다", "손절, 익절"],
    ["output", "결과를 보여준다", "표, 캔들차트"],
    ["meta", "큰 단위 작업", "백테스트, 매매"],
  ];
  table(s, rows, 4.35, 1.9, 8.3, [1.6, 3.3, 3.4], { rowH: 0.42 });
  note(s, 4.35, 5.75, 8.3, 1.05,
    "노드를 클릭하면 오른쪽에 설명이 뜹니다. 무슨 노드인지 모를 때는 거기부터 보세요 — 무엇을 받아서 무엇을 내보내는지 적혀 있습니다.");
  s.addNotes("43개 노드 = 레지스트리와 카탈로그가 일치한다.");
}

// 10. Trade 노드
{
  const s = page("Trade 노드 — 여기가 제일 중요합니다", "사고파는 규칙이 전부 여기 들어갑니다");
  shot(s, "07-param-trade.png", 0.62, 1.7, 3.5, 4.3);

  const rows = [
    [th("항목"), th("뜻"), th("비유")],
    ["모드", "백테스트 / 실테스트", "연습 / 모의계좌 실전"],
    [{ text: "손절 stop_loss_pct", options: { bold: true } }, "산 값보다 이만큼 떨어지면 판다", { text: "손실을 잘라내는 가위", options: { color: BAD } }],
    [{ text: "익절 take_profit_pct", options: { bold: true } }, "이만큼 오르면 판다", { text: "욕심 멈추는 선", options: { color: GOOD } }],
    ["max_positions", "동시에 몇 종목까지", "돈을 몇 등분할지"],
    ["계좌 차단기", "계좌가 이만큼 물리면 전부 정리", "두꺼비집"],
  ];
  table(s, rows, 4.5, 1.9, 8.2, [2.3, 3.4, 2.5], { rowH: 0.46 });

  note(s, 4.5, 4.95, 8.2, 1.35,
    "손절이 이 도구에서 가장 큰 변수였습니다\n이 도구로 실제 검증했을 때, 3% → 5%로 바꾸자 수익률이 -3.97% → +4.13%로 뒤집혔습니다. 너무 빨리 자르면 정상적인 출렁임에도 팔려나갑니다. (24쪽 예시는 종목 수가 달라 수치가 다릅니다.)");
  note(s, 0.62, 6.15, 3.5, 0.75,
    "새 Trade 노드는 빨갛습니다 — 손절·익절이 비어 있어서입니다. 채우면 사라집니다.",
    { size: 11 });
  s.addNotes("0.05 = 5%. 손익비 방법론(이종호)에 따라 2~5% 익절 빈도 누적이 전략의 형태다.");
}

// 11. 실행
{
  const s = page("실행하기", "[실행]을 누르면 과거 데이터로 돌려봅니다 — 실제 돈은 1원도 안 나갑니다");
  shot(s, "08-running-progress.png", 0.62, 1.62, 8.3, 5.3);
  card(s, 9.25, 1.75, 3.43, 1.9,
    "백테스트란",
    "\"이 규칙대로 작년에 샀다 팔았으면 어땠을까\"를 계산합니다.\n과거는 이미 정해져 있으니 결과가 정확히 나옵니다.");
  card(s, 9.25, 3.82, 3.43, 1.5,
    "중간에 멈추기",
    "오래 걸리면 [중지]를 누르세요.\n지금까지 한 계산은 버려집니다.",
    { bg: "F7F7F9", line: LINE, headColor: MUTED });
  note(s, 9.25, 5.5, 3.43, 1.4,
    "과거에 잘 됐다고 앞으로도 잘 되는 건 아닙니다. 백테스트는 \"이 규칙이 말이 되나\"를 보는 것이지 미래를 맞히는 게 아닙니다.");
  s.addNotes("");
}

// 12. 지표
{
  const s = page("결과 읽는 법 ① 숫자", "수익률보다 MDD를 먼저 보세요");
  shot(s, "09-result-metrics.png", 0.62, 1.62, 3.2, 5.3);

  const rows = [
    [th("지표"), th("뜻"), th("어떻게 볼까")],
    ["총 수익률", "얼마 벌었나", "높다고 다 좋은 게 아닙니다"],
    [{ text: "MDD (최대 낙폭)", options: { bold: true, color: BAD } }, "가장 많이 물렸을 때 얼마나", { text: "내가 버틸 수 있는 숫자인가", options: { bold: true } }],
    ["승률", "이긴 거래 비율", "낮아도 손익비가 좋으면 됩니다"],
    ["거래 수", "몇 번 사고팔았나", "너무 적으면 우연일 수 있습니다"],
  ];
  table(s, rows, 4.15, 1.95, 8.5, [2.5, 3.0, 3.0], { rowH: 0.5 });

  card(s, 4.15, 4.5, 8.5, 1.3,
    "MDD를 먼저 보라는 뜻",
    "수익률 +30%인데 중간에 -40%까지 물렸다면, 그 -40% 구간에서 당신이 버티지 못하고 팔았을 겁니다. 그러면 +30%는 당신 것이 아닙니다.");
  note(s, 4.15, 5.95, 8.5, 0.95,
    "승률이 낮아도 괜찮은 이유: 5번 지고 5번 이겨도, 질 때 조금 잃고 이길 때 많이 벌면 남습니다. 그게 손익비입니다.");
  s.addNotes("이 저장소의 실제 결론: 익절을 7%·10%로 넓히면 승률이 폭락한다 — 손익비 재입증.");
}

// 13. 자산곡선
{
  const s = page("결과 읽는 법 ② 자산곡선", "모양이 숫자보다 정직합니다");
  shot(s, "10-result-equity.png", 0.62, 1.75, 5.4, 2.5);

  const shapes = [
    ["계단처럼 꾸준히 오름", "좋습니다. 여러 번 조금씩 벌었다는 뜻.", GOOD],
    ["한 번 크게 튀고 쭉 평평", "운이었을 수 있습니다. 한 종목이 다 만든 수익.", WARN],
    ["깊게 파였다 회복", "그 파인 구간을 실제로 버틸 수 있나요?", BAD],
  ];
  shapes.forEach(([head, desc, col], i) => {
    const y = 1.85 + i * 1.13;
    s.addShape(pres.ShapeType.roundRect, {
      x: 6.6, y, w: 6.08, h: 0.95, rectRadius: 0.05,
      fill: { color: WHITE }, line: { color: LINE, width: 1 },
    });
    s.addShape(pres.ShapeType.ellipse, { x: 6.84, y: y + 0.3, w: 0.34, h: 0.34, fill: { color: col }, line: { color: col } });
    s.addText(head, { x: 7.32, y: y + 0.11, w: 5.1, h: 0.34, margin: 0, fontFace: KR, fontSize: 14, bold: true, color: INK, valign: "middle" });
    s.addText(desc, { x: 7.32, y: y + 0.45, w: 5.1, h: 0.34, margin: 0, fontFace: KR, fontSize: 11.5, color: MUTED, valign: "middle" });
  });

  card(s, 0.62, 5.25, 12.06, 0.95,
    "자산곡선이란",
    "내 돈이 시간에 따라 어떻게 변했는지 그린 선입니다. 오른쪽으로 갈수록 시간이 흐릅니다.");
  note(s, 0.62, 6.35, 12.06, 0.95,
    "옆의 벤치마크 선과 비교해 보세요\n시장 전체(코스피)가 오른 만큼만 오른 거라면, 이 전략이 특별히 한 일은 없다는 뜻입니다.");
  s.addNotes("");
}

// 14. 거래내역
{
  const s = page("결과 읽는 법 ③ 거래 내역", "한 줄이 한 거래 — 왜 샀고 왜 팔았는지가 적힙니다");
  shot(s, "11-result-trades.png", 0.62, 1.62, 5.2, 5.3);

  card(s, 6.3, 1.75, 6.38, 1.85,
    "여기서 확인할 것",
    "손절로 나간 게 몇 건인가 — 너무 많으면 손절 폭이 좁은 것입니다.\n익절로 나간 게 몇 건인가 — 이 전략의 정상적인 모습입니다.\n한 종목이 수익을 다 만들었나 — 그렇다면 운입니다.");
  card(s, 6.3, 3.78, 6.38, 1.5,
    "보유 기간이 짧은 건 정상입니다",
    "이 전략은 2~5% 익절을 여러 번 쌓는 방식입니다.\n한 방을 노리는 전략이 아닙니다.",
    { bg: "F7F7F9", line: LINE, headColor: MUTED });
  note(s, 6.3, 5.45, 6.38, 1.45,
    "거래 수가 20건도 안 된다면\n그 결과는 우연일 가능성이 큽니다. 기간을 늘리거나 조건을 느슨하게 해서 표본을 키우고 다시 보세요.");
  s.addNotes("이 저장소 실제 진단: avg_hold 1.6일은 전황 방식에서 정상이다.");
}

// ══════════════════════════════════════════════════════════════════
// 15. 섹션 C
// ══════════════════════════════════════════════════════════════════
divider("실제로 굴리기", "모의계좌로 무인 자동매매를 켭니다 — 가짜 돈입니다")
  .addNotes("실계좌는 코드 경로 자체가 없다.");

// 16. 자동매매 켜기
{
  const s = page("자동매매 켜기", "저장한 전략을 골라 활성화하면, 다음 날부터 알아서 돕니다");
  shot(s, "12-autotrade-before-crop.png", 0.9, 1.6, 5.3, 3.6);
  shot(s, "13-autotrade-active-crop.png", 6.95, 1.6, 5.3, 3.6);
  s.addText("① 활성화 전", { x: 0.62, y: 5.3, w: 6.0, h: 0.3, margin: 0, fontFace: KR, fontSize: 12, color: MUTED, align: "center", valign: "middle" });
  s.addText("② 활성화 후 — 전략 이름과 노드 수가 찍힙니다", { x: 6.85, y: 5.3, w: 6.0, h: 0.3, margin: 0, fontFace: KR, fontSize: 12, color: MUTED, align: "center", valign: "middle" });

  s.addShape(pres.ShapeType.roundRect, {
    x: 0.62, y: 5.62, w: 5.0, h: 0.72, rectRadius: 0.06,
    fill: { color: "1E1E22" }, line: { color: "1E1E22" },
  });
  s.addText(".\\run.ps1 -Prod", {
    x: 0.88, y: 5.62, w: 4.5, h: 0.72, margin: 0,
    fontFace: "Consolas", fontSize: 18, color: "7FD1A0", valign: "middle",
  });
  note(s, 5.85, 5.62, 6.83, 0.72,
    [{ text: "일반 ", options: { fontFace: KR } },
     { text: ".\\run.ps1", options: { fontFace: "Consolas" } },
     { text: " 은 자동매매를 돌리지 않습니다 — 개발용입니다.", options: { fontFace: KR } }], { size: 12.5 });

  card(s, 0.62, 6.55, 12.06, 0.72,
    "활성화 사본이란",
    "활성화한 순간의 전략을 복사해 둡니다. 나중에 캔버스를 고쳐도 도는 것은 복사본입니다 — 그래서 화면에 사본 시각이 같이 뜹니다.",
    { headSize: 13, size: 11.5 });
  s.addNotes("이름은 라벨일 뿐 판정 근거가 아니다. 실행 경로는 저장된 스펙 본문만 읽는다.");
}

// 17. 경고 — 반쪽
{
  const s = pres.addSlide();
  s.background = { color: WHITE };
  s.addShape(pres.ShapeType.roundRect, {
    x: 0.62, y: 0.5, w: 12.06, h: 1.15, rectRadius: 0.07,
    fill: { color: WARN_BG }, line: { color: "E8C88A", width: 1.5 },
  });
  s.addText("반드시 알아야 할 것 — 무인은 전략의 반쪽만 돕니다", {
    x: 0.95, y: 0.5, w: 11.4, h: 1.15, margin: 0,
    fontFace: KR, fontSize: 25, bold: true, color: "8A5200", valign: "middle",
  });

  const rows = [
    [th("역할"), th("하는 일"), th("무인 모의매매에서")],
    ["① 발굴", "어떤 종목을 살까", { text: "돕니다", options: { bold: true, color: GOOD } }],
    ["② 타점", "언제 살까", { text: "안 돕니다", options: { bold: true, color: BAD } }],
    ["③ 퇴출", "감시 목록에서 언제 뺄까", { text: "안 돕니다", options: { bold: true, color: BAD } }],
    ["④ 청산", "언제 팔까", { text: "노드 대신 Trade 파라미터(손절·익절)가 합니다", options: { color: WARN } }],
  ];
  table(s, rows, 0.62, 2.0, 12.06, [2.2, 4.6, 5.26], { rowH: 0.52, size: 13.5 });

  card(s, 0.62, 4.75, 12.06, 1.15,
    "그래서 타점·퇴출 노드를 배선한 전략은 활성화가 거부됩니다",
    "이건 고장이 아니라 일부러 막은 것입니다. 검증한 것과 다른 전략이 계좌에서 조용히 도는 쪽이 훨씬 위험하기 때문입니다.");
  note(s, 0.62, 6.05, 12.06, 1.0,
    "무인으로 굴릴 때는 발굴 노드만 배선하고, 파는 규칙은 Trade 노드의 손절·익절 칸에 넣으세요.");
  s.addNotes("UNRUN_PAPER_ROLES — 실테스트는 sub_runner.run_at(발굴)만 실행한다. API가 422로 거부하고 Trade 노드가 2차 방어선이다.");
}

// ══════════════════════════════════════════════════════════════════
// 18. 섹션 D
// ══════════════════════════════════════════════════════════════════
divider("매일 확인하기", "앱을 열면 오늘의 상황판. 폰으로는 알림 4종")
  .addNotes("");

// 19. 노란 점선
{
  const s = page("처음 열면 노란 점선이 보입니다 — 정상입니다", "앱은 열 때마다 증권사에 자동으로 물어보지 않습니다");
  shot(s, "14-today-never-refreshed.png", 0.62, 1.62, 8.2, 5.3);

  card(s, 9.15, 1.75, 3.53, 1.75,
    "노란 점선",
    "\"아직 조회한 적 없음\"\n\n모르는 것이지, 0원이 아닙니다.",
    { bg: WARN_BG, line: "F0D9A8", headColor: WARN });
  card(s, 9.15, 3.65, 3.53, 1.75,
    "회색 점선",
    "\"정말 없음\"\n\n조회는 했고, 결과가 없는 것입니다.",
    { bg: "F7F7F9", line: LINE, headColor: MUTED });
  note(s, 9.15, 5.55, 3.53, 1.35,
    "[지금 조회]를 누를 때만 증권사에 요청이 나갑니다. 그래서 기준 시각을 항상 같이 보여줍니다.", { size: 11.5 });
  s.addNotes("화면 20초 방치 시 cockpit 요청 0건 — 실측 확인.");
}

// 20. 조회 후
{
  const s = page("오늘의 상황판", "[지금 조회]를 누른 뒤 — 여섯 가지를 한 화면에서 봅니다");
  shot(s, "15-today-refreshed.png", 0.62, 1.55, 9.1, 5.5);

  const legend = [
    ["계좌", "예수금 · 평가금액 · 오늘 손익"],
    ["자동매매", "지금 무슨 전략이 도는지"],
    ["시황 게이트", "새로 살 수 있는 장인지"],
    ["보유 종목", "각 손익 + 손절·익절선"],
    ["오늘 주문", "냈는지 · 샀는지 · 실패했는지"],
    ["최근 알림", "폰으로 간 것과 같은 내용"],
  ];
  s.addText("화면 구성", { x: 10.0, y: 1.62, w: 2.7, h: 0.32, margin: 0, fontFace: KR, fontSize: 14, bold: true, color: INK, valign: "middle" });
  legend.forEach(([head, desc], i) => {
    const y = 2.05 + i * 0.83;
    s.addText(head, { x: 10.0, y, w: 2.68, h: 0.3, margin: 0, fontFace: KR, fontSize: 13, bold: true, color: ACCENT, valign: "middle" });
    s.addText(desc, { x: 10.0, y: y + 0.28, w: 2.68, h: 0.48, margin: 0, fontFace: KR, fontSize: 10.5, color: MUTED, valign: "top", lineSpacingMultiple: 1.15 });
  });
  s.addNotes("섹션마다 기준 시각이 따로 붙는다 — 계좌·보유·시황은 스냅샷, 주문·자동매매·알림은 방금 읽은 로컬 값.");
}

// 21. 계좌 + 보유
{
  const s = page("계좌와 보유 종목", "숫자 옆에 '언제 기준인지'가 항상 붙습니다");
  shot(s, "16-today-account-crop.png", 0.62, 1.7, 5.6, 2.4);
  shot(s, "17-today-positions.png", 0.62, 4.35, 12.06, 1.5);

  card(s, 6.5, 1.75, 6.18, 1.15,
    "비교 기준일을 꼭 보세요",
    "연휴 뒤에는 \"전일\"이 나흘 전일 수 있습니다. 그래서 무엇과 비교한 값인지 같이 적습니다.",
    { headSize: 13.5, size: 11.5 });
  card(s, 6.5, 3.0, 6.18, 1.1,
    "손익이 '—' 로 나오면",
    "0원이 아니라 \"비교할 어제 값이 없다\"는 뜻입니다.",
    { bg: WARN_BG, line: "F0D9A8", headColor: WARN, headSize: 13.5, size: 11.5 });

  note(s, 0.62, 6.05, 12.06, 1.0,
    "보유 종목 줄의 손절 / 익절\n지금 가격이 그 선에 얼마나 가까운지 함께 보여줍니다. 손절선에 가까우면 곧 팔릴 수 있다는 뜻입니다.");
  s.addNotes("");
}

// 22. 주문 4상태
{
  const s = page("\"주문을 냈다\"와 \"샀다\"는 다릅니다", "네 가지 상태를 구분하세요 — 이게 이 화면의 핵심입니다");
  shot(s, "18-today-orders.png", 0.62, 1.6, 12.06, 2.3);

  const rows = [
    [th("표시"), th("뜻"), th("가격이 이렇게 보입니다")],
    [{ text: "체결", options: { bold: true, color: GOOD } }, "실제로 샀습니다", "245,800원  ← 실제로 체결된 값"],
    [{ text: "일부 체결", options: { bold: true, color: WARN } }, "5주 주문했는데 2주만 붙었습니다", "208,000원  (계획 206,500원)"],
    [{ text: "접수(미체결)", options: { bold: true, color: WARN } }, "주문은 들어갔는데 아직 안 붙었습니다", "예정 179,000원  ← 아직 예정"],
    [{ text: "실패", options: { bold: true, color: BAD } }, "거부됐습니다 (보통 주문가능금액 부족)", "계획 318,500원  ← 앞으로도 안 붙음"],
  ];
  table(s, rows, 0.62, 4.15, 12.06, [2.1, 5.3, 4.66], { rowH: 0.5, size: 13 });

  note(s, 0.62, 6.78, 12.06, 0.6,
    "\"예정\"과 \"계획\"을 다르게 부르는 이유: 앞으로도 체결되지 않을 주문을 \"예정\"이라 부르면 거짓말이 되기 때문입니다.");
  s.addNotes("원장은 NULL(아직 안 물어봤다)과 0(물어봤는데 안 붙었다)을 구분해 저장한다.");
}

// 23. 알림 4종
{
  const s = page("폰으로 오는 알림 4종", "모든 알림 둘째 줄에 '어느 전략이 낸 것인지'가 붙습니다");

  const notes4 = [
    ["아침 브리핑", "08:30", "오늘 뭘 살지 · 계좌 · 시황 게이트", ACCENT],
    ["체결", "장중", "실제로 사고팔린 것 · 왜 그랬는지", GOOD],
    ["장 마감", "16:00", "오늘 매매 전부 · 계좌 변화 · 보유", NAVY],
    ["이상", "수시", "주문 실패 · 데이터 미수신 · 스케줄러 정지", BAD],
  ];
  notes4.forEach(([head, when, desc, col], i) => {
    const y = 1.62 + i * 0.86;
    s.addShape(pres.ShapeType.roundRect, {
      x: 0.62, y, w: 5.5, h: 0.72, rectRadius: 0.05,
      fill: { color: WHITE }, line: { color: LINE, width: 1 },
    });
    s.addShape(pres.ShapeType.roundRect, { x: 0.84, y: y + 0.19, w: 0.92, h: 0.34, rectRadius: 0.05, fill: { color: col }, line: { color: col } });
    s.addText(when, { x: 0.84, y: y + 0.19, w: 0.92, h: 0.34, margin: 0, fontFace: KR, fontSize: 10.5, bold: true, color: WHITE, align: "center", valign: "middle" });
    s.addText(head, { x: 1.92, y: y + 0.08, w: 1.7, h: 0.3, margin: 0, fontFace: KR, fontSize: 14, bold: true, color: INK, valign: "middle" });
    s.addText(desc, { x: 1.92, y: y + 0.37, w: 4.0, h: 0.28, margin: 0, fontFace: KR, fontSize: 10.5, color: MUTED, valign: "middle" });
  });

  // 실제 문구 예시 — 텔레그램 느낌
  s.addShape(pres.ShapeType.roundRect, {
    x: 6.45, y: 1.62, w: 6.23, h: 4.5, rectRadius: 0.08,
    fill: { color: "F0F4F8" }, line: { color: "DCE3EA", width: 1 },
  });
  s.addText("실제로 오는 문구", {
    x: 6.72, y: 1.75, w: 5.7, h: 0.3, margin: 0,
    fontFace: KR, fontSize: 12, bold: true, color: MUTED, valign: "middle",
  });
  s.addShape(pres.ShapeType.roundRect, {
    x: 6.72, y: 2.12, w: 5.69, h: 3.85, rectRadius: 0.08,
    fill: { color: WHITE }, line: { color: "DCE3EA", width: 1 },
  });
  s.addText(
    "[아침 브리핑] 2026-08-20\n" +
    "전략: user/live-discovery-v1 (08-19 22:47 활성화 사본)\n" +
    "오늘 09:05 집행 예정 2건\n" +
    "  매수 005930 3주 (계획가 71,000원)\n" +
    "    왜: 발굴 선정 (정렬 기준 rel_strength=1.42)\n" +
    "  (수량은 오늘 시가로 다시 계산합니다)\n" +
    "계좌: 평가 10,180,000원 (예수금 4,820,000원)\n" +
    "  전일 대비: +240,000원 (+2.41%) [08-18 기준]\n" +
    "시황 게이트: 열림\n" +
    "  KOSPI가 20일선 위 (2,731.4 / 2,688.9)\n" +
    "보유 3종목",
    {
      x: 6.94, y: 2.28, w: 5.25, h: 3.55, margin: 0,
      fontFace: "Consolas", fontSize: 10.5, color: BODY, valign: "top", lineSpacingMultiple: 1.22,
    });

  note(s, 0.62, 5.2, 5.5, 0.92,
    "알림이 안 오면? 29쪽 \"자주 막히는 곳\"을 보세요.", { size: 12 });
  card(s, 0.62, 6.3, 12.06, 0.85,
    "전략 이름이 왜 알림마다 붙나",
    "폰으로 주문 알림을 받았을 때, 그게 어느 전략이 낸 것인지 바로 알아야 하기 때문입니다.",
    { headSize: 13, size: 11.5 });
  s.addNotes("send_notification 한 곳에서 붙이므로 알림 종류가 늘어도 빠지지 않는다.");
}

// 24. 이력 · 비교
{
  const s = page("실행 이력과 A/B 비교", "돌린 결과는 남습니다 — 두 개를 나란히 놓고 비교할 수 있습니다");
  shot(s, "19-run-history-crop.png", 0.62, 1.75, 6.0, 3.3);
  shot(s, "20-run-compare-crop.png", 6.85, 1.62, 6.0, 3.6);
  s.addText("① 실행 이력 — 캔버스별로 쌓입니다", { x: 0.62, y: 5.3, w: 6.0, h: 0.3, margin: 0, fontFace: KR, fontSize: 12, color: MUTED, align: "center", valign: "middle" });
  s.addText("② 두 개를 골라 비교", { x: 6.85, y: 5.3, w: 6.0, h: 0.3, margin: 0, fontFace: KR, fontSize: 12, color: MUTED, align: "center", valign: "middle" });

  card(s, 0.62, 5.75, 12.06, 1.3,
    "비교는 이렇게 쓰세요 — 한 번에 하나만 바꾸기",
    "위 예시는 손절만 3%(B) → 5%(A)로 바꾼 것입니다. 총수익률 -5.11% → +4.19%, 승률 33.9% → 50.9%로 뒤집혔습니다.\n두 개 이상을 동시에 바꾸면 무엇이 효과를 냈는지 알 수 없게 됩니다.");
  s.addNotes("실제로 이 저장소가 발견한 결론과 같은 방향이다.");
}

// 25. 스펙 diff
{
  const s = page("무엇이 달랐는지 정확히 보기", "비교 화면 아래에 두 전략의 차이가 그대로 나옵니다");
  shot(s, "20b-run-compare-specdiff-crop.png", 0.62, 1.62, 8.4, 5.3);
  card(s, 9.35, 1.75, 3.33, 2.1,
    "왜 필요한가",
    "\"내가 뭘 바꿨더라\"를 기억에 의존하지 않게 합니다.\n\n한 달 뒤에 다시 봐도 차이가 남아 있습니다.");
  note(s, 9.35, 4.05, 3.33, 2.05,
    "읽는 방향에 주의\n\n스펙 diff는 A 기준 → B 기준 순으로 적힙니다. 0.05 → 0.03 은 A가 5%, B가 3%라는 뜻입니다.", { size: 11.5 });
  s.addNotes("");
}

// 26. AI 패널
{
  const s = page("AI 조수에게 물어보기", "결과를 읽어주고, 요청하면 캔버스도 고쳐 줍니다 — 다만 실행과 주문은 사람이 합니다");
  shot(s, "22-ai-panel-crop.png", 0.7, 1.6, 3.1, 5.4);

  s.addText("이렇게 물어보세요", { x: 4.3, y: 1.68, w: 4.0, h: 0.32, margin: 0, fontFace: KR, fontSize: 14, bold: true, color: INK, valign: "middle" });
  const asks = [
    "\"마지막 백테스트 결과 설명해줘\"",
    "\"왜 이 종목이 걸렸어?\"",
    "\"손절로 나간 게 몇 건이야?\"",
    "\"이 노드가 뭐 하는 거야?\"",
  ];
  asks.forEach((t, i) => {
    const y = 2.1 + i * 0.62;
    s.addShape(pres.ShapeType.roundRect, {
      x: 4.3, y, w: 4.0, h: 0.5, rectRadius: 0.06,
      fill: { color: TINT }, line: { color: "DCE9FA", width: 1 },
    });
    s.addText(t, { x: 4.5, y, w: 3.7, h: 0.5, margin: 0, fontFace: KR, fontSize: 11, color: BODY, valign: "middle" });
  });
  card(s, 8.55, 1.6, 4.13, 2.35,
    "AI가 할 수 있는 것",
    "노드 카탈로그 읽기\n캔버스 읽기 · 쓰기 (수정 가능)\n백테스트 결과 읽기\n개발 이슈 등록");
  card(s, 8.55, 4.08, 4.13, 1.9,
    "AI가 할 수 없는 것",
    "백테스트 실행\n자동매매 켜고 끄기\n주문\n설정 변경",
    { bg: "F7F7F9", line: LINE, headColor: MUTED });
  note(s, 4.3, 4.72, 4.0, 2.18,
    "AI가 캔버스를 고쳐도 안전한 이유\n\n계좌에서 도는 것은 활성화 시점의 사본이라, 캔버스를 고쳐도 바뀌지 않습니다(16쪽).\n\n덮어쓸 때 스냅샷이 남아 되돌릴 수 있습니다.");
  s.addNotes("도구 6종. autotrade·settings 표면이 아예 없는 것이 가드다(chat/tools.py 독스트링). 활성 스펙은 AutotradeStore의 사본이라 워크스페이스 쓰기로 닿지 않는다.");
}

// ══════════════════════════════════════════════════════════════════
// 27. 섹션 E
// ══════════════════════════════════════════════════════════════════
divider("막혔을 때", "화면이 뭐라고 하는지 읽는 법 · 자주 걸리는 곳")
  .addNotes("");

// 28. 실패 vs 없음
{
  const s = page("\"실패\"와 \"없음\"은 다릅니다", "이 구분이 도구 전체를 관통하는 규칙입니다");
  shot(s, "21-section-failure-crop.png", 0.62, 1.75, 6.4, 2.9);

  card(s, 7.35, 1.8, 5.33, 1.5,
    "조회 실패 = 모른다",
    "\"돈이 0원\"이 아니라 \"못 물어봤다\"는 뜻입니다.\n앞서 받아둔 값이 있으면 지우지 않고 그대로 둡니다.",
    { bg: "FDEDEC", line: "F3C9C4", headColor: BAD });
  card(s, 7.35, 3.5, 5.33, 1.3,
    "없음 = 정말 없다",
    "\"보유 종목이 없습니다\"는 조회에 성공했고 결과가 없는 것입니다.",
    { bg: "F7F7F9", line: LINE, headColor: MUTED });

  note(s, 0.62, 5.0, 12.06, 1.15,
    "왜 이렇게까지 구분하나\n자동매매는 사람이 안 보는 동안 돕니다. 화면이 \"0원\"이라고 하면 정말 0원이어야 합니다. 모르는 것을 아는 척하면, 그걸 믿고 내린 판단이 전부 틀어집니다.");
  card(s, 0.62, 6.3, 12.06, 0.85,
    "한 섹션이 실패해도 나머지는 그대로 보입니다",
    "계좌 조회가 실패해도 오늘 주문과 알림은 정상적으로 표시됩니다.",
    { headSize: 13, size: 11.5 });
  s.addNotes("Loadable<T> 판별 유니온으로 타입 층에서 갈랐다.");
}

// 29. 자주 막히는 곳
{
  const s = page("자주 막히는 곳");
  const rows = [
    [th("증상"), th("원인"), th("해결")],
    ["텔레그램이 안 온다", "봇에게 먼저 말을 안 걸었다", "@stock_ec_bot 에 아무 말이나 한 번"],
    ["텔레그램이 안 온다 (2)", "토큰 넣고 재시작을 안 했다", { text: ".\\run.ps1", options: { fontFace: "Consolas" } }],
    ["자동매매가 안 돈다", "개발 모드로 켰다", { text: ".\\run.ps1 -Prod", options: { fontFace: "Consolas" } }],
    ["AI가 401 오류", "Claude 자격이 만료됐다", { text: "claude setup-token", options: { fontFace: "Consolas" } }],
    ["활성화가 거부된다 (422)", "타점·퇴출 노드를 배선했다", "발굴만 배선. 파는 건 Trade 파라미터로"],
    ["새 Trade 노드가 빨갛다", "손절·익절이 비어 있다", "둘 중 하나는 채우기"],
    ["계좌가 노란 점선", "아직 조회 안 함 (정상)", "[지금 조회] 누르기"],
  ];
  table(s, rows, 0.62, 1.5, 12.06, [3.3, 4.0, 4.76], { rowH: 0.52, size: 12.5 });

  note(s, 0.62, 5.85, 12.06, 1.2,
    "그래도 안 되면 로그를 보세요\nbackend/.cache/logs/swing-trader.log 에 무인 작업이 무엇을 했는지 남습니다. 알림이 생략됐다면 그 이유도 여기 적힙니다.");
  s.addNotes("");
}

// 30. 지금 안 되는 것
{
  const s = page("지금 안 되는 것", "설명서가 과장하면 실제로 굴릴 때 배신당합니다");

  const gaps = [
    ["무인으로 하루도 완주한 적이 없습니다", "주문 원장이 0행입니다. 며칠 굴려보는 것이 다음 할 일입니다.", true],
    ["타점 · 퇴출 역할의 무인 실행", "17쪽 참조. 발굴만 돕니다.", false],
    ["미체결 주문의 자동 취소", "시장가라 창은 짧지만 0은 아닙니다.", false],
    ["일일 손실 한도 · 주문 건수 상한", "설정 화면 자체가 없습니다.", false],
    ["백엔드가 통째로 죽으면", "\"죽었다\"는 알림도 오지 않습니다.", false],
    ["실계좌 거래", "코드 경로 자체가 없습니다 — 의도적입니다.", false],
  ];
  gaps.forEach(([head, desc, strong], i) => {
    const y = 1.5 + i * 0.83;
    s.addShape(pres.ShapeType.roundRect, {
      x: 0.62, y, w: 12.06, h: 0.7, rectRadius: 0.05,
      fill: { color: strong ? WARN_BG : WHITE },
      line: { color: strong ? "E8C88A" : LINE, width: 1 },
    });
    s.addText(head, { x: 0.9, y: y + 0.06, w: 5.6, h: 0.3, margin: 0, fontFace: KR, fontSize: 13.5, bold: true, color: strong ? "8A5200" : INK, valign: "middle" });
    s.addText(desc, { x: 0.9, y: y + 0.36, w: 11.4, h: 0.28, margin: 0, fontFace: KR, fontSize: 11.5, color: strong ? WARN : MUTED, valign: "middle" });
  });

  card(s, 0.62, 6.5, 12.06, 0.8,
    "마지막 항목이 가장 중요합니다",
    "이 도구는 가짜 돈으로만 돕니다. 실계좌에 주문을 낼 수 있는 코드가 아예 존재하지 않습니다.",
    { headSize: 13, size: 11.5 });
  s.addNotes("ADR 0006 하드가드 — 실운영 모드는 소유자 판정보다 먼저 거부된다.");
}

// 31. 마무리
{
  const s = pres.addSlide();
  s.background = { color: NAVY };
  s.addShape(pres.ShapeType.ellipse, { x: -1.6, y: 4.4, w: 4.4, h: 4.4, fill: { color: NAVY_SOFT }, line: { color: NAVY_SOFT } });

  s.addText("다음에 할 것", {
    x: 1.0, y: 0.95, w: 11.3, h: 0.8, margin: 0,
    fontFace: KR, fontSize: 38, bold: true, color: WHITE, valign: "middle",
  });

  const next = [
    ["1", [{ text: ".\\run.ps1 -Prod", options: { fontFace: "Consolas", fontSize: 21, bold: true, color: WHITE } },
          { text: " 로 며칠 굴려보기", options: { fontFace: KR, fontSize: 21, bold: true, color: WHITE } }], "이 시스템이 무인으로 하루를 완주하는 걸 처음 보게 됩니다"],
    ["2", "폰에 알림이 실제로 오는지 확인", "아침 브리핑이 3일 연속 왔으면 배관은 정상입니다"],
    ["3", "\"이건 불편하다\"를 그대로 말하기", "상상해서 만든 화면보다 훨씬 정확한 다음 작업 목록이 됩니다"],
  ];
  next.forEach(([n, head, desc], i) => {
    const y = 2.15 + i * 1.35;
    s.addShape(pres.ShapeType.ellipse, { x: 1.0, y: y + 0.05, w: 0.72, h: 0.72, fill: { color: ACCENT }, line: { color: ACCENT } });
    s.addText(n, { x: 1.0, y: y + 0.05, w: 0.72, h: 0.72, margin: 0, fontFace: KR, fontSize: 24, bold: true, color: WHITE, align: "center", valign: "middle" });
    s.addText(head, { x: 2.05, y, w: 10.2, h: 0.5, margin: 0, fontFace: KR, fontSize: 21, bold: true, color: WHITE, valign: "middle" });
    s.addText(desc, { x: 2.05, y: y + 0.5, w: 10.2, h: 0.42, margin: 0, fontFace: KR, fontSize: 13.5, color: ICE, valign: "middle" });
  });

  s.addText("가장 중요한 것 — 실제로 굴려보는 것은 당신만 할 수 있습니다.", {
    x: 1.0, y: 6.4, w: 11.3, h: 0.45, margin: 0,
    fontFace: KR, fontSize: 15, color: "8FB4DC", valign: "middle",
  });
  s.addNotes("코드가 들어간 것은 완료가 아니다. 며칠 굴려서 알림이 실제로 오는 것이 완료다.");
}

pres.writeFile({ fileName: OUTF }).then(() => console.log("WROTE", OUTF, "slides<=", LIMIT));
