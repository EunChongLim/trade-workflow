import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

// 디자인 토큰이 가장 먼저 — 아래 컴포넌트 CSS가 전부 이 변수를 참조한다(이슈 05).
import "./tokens.css";
import App from "./App";
import { AppErrorBoundary } from "./AppErrorBoundary";
import { initTheme } from "./theme";

// 저장된 테마 선호를 첫 페인트 전에 <html data-theme>로 찍는다.
initTheme();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <AppErrorBoundary>
      <App />
    </AppErrorBoundary>
  </StrictMode>,
);
