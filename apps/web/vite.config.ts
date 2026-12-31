// 호스트 값은 아무것도 박지 않는다. 페이지는 자기 위치 기준 상대 경로로 API 를 부른다(api.ts).
// 그래서 같은 빌드가 nginx 접두사 뒤(/dave-face/)에서도, API 포트 직접(:3013/)에서도 돈다.
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Flask에서 /, /compare, /admin, /accounts, /help로 제공한다.
export default defineConfig({
  plugins: [react()],
  base: "./",
  build: {
    outDir: "dist",
    emptyOutDir: true,
    rollupOptions: { input: { index: "index.html", compare: "compare.html", admin: "admin.html", accounts: "accounts.html", help: "help.html" } },
  },
});
