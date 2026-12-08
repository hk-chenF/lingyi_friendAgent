import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import pkg from "./package.json";

// base "./" → 打包产物经自定义协议 app://ai-companion 加载时资源用相对路径解析
export default defineConfig({
  plugins: [react(), tailwindcss()],
  base: "./",
  define: {
    // 版本显示单一来源：package.json version（发版时与 desktop 打包清单同步递增）
    "import.meta.env.VITE_APP_VERSION": JSON.stringify(pkg.version),
  },
  server: {
    // 显式绑 IPv4：wait-on tcp:127.0.0.1 探测与 Electron 加载都走 127.0.0.1/localhost,
    // 默认只绑 [::1] 时 wait-on 永远等不到(Windows 实测)
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
