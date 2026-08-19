import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

// 디자인 토큰이 가장 먼저 — 아래 컴포넌트 CSS가 전부 이 변수를 참조한다(이슈 05).
import "./tokens.css";
// 문서 기본값 리셋(body 여백) — 토큰 다음, 컴포넌트 CSS 앞 (감사 F-14).
import "./global.css";
import App from "./App";
import { AppErrorBoundary } from "./AppErrorBoundary";
import { AuthGate } from "./AuthGate";
import { initTheme } from "./theme";

// 저장된 테마 선호를 첫 페인트 전에 <html data-theme>로 찍는다.
initTheme();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <AppErrorBoundary>
      {/* 인증 게이트가 앱을 감싼다 (이슈 13 E항) — 로그인 전에는 App을 아예
          마운트하지 않고, 도중에 세션이 끊기면 App은 그대로 둔 채 오버레이만
          덮어 편집 중이던 캔버스를 잃지 않는다. */}
      <AuthGate>
        <App />
      </AuthGate>
    </AppErrorBoundary>
  </StrictMode>,
);
