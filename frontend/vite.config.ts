/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test-setup.ts"],
    // CSS는 여전히 처리하지 않는다(컴포넌트 테스트는 클래스 이름만 본다).
    // 예외는 ``?raw``로 **텍스트로 읽는** 경우 — tokens.css를 검사하는
    // 메타 테스트(no-hardcoded-colors / tokens-dark-parity)가 이걸 쓴다.
    // css:false면 vitest가 ?raw까지 빈 문자열로 바꿔 버려서 검사가 무력해진다.
    css: { include: [/\?raw/] },
  },
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://localhost:8000",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
      "/ws": {
        target: "ws://localhost:8000",
        ws: true,
        changeOrigin: true,
      },
    },
  },
});
