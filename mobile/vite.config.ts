import path from "node:path";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import pkg from "./package.json";

// base "./" → Capacitor 从 http://localhost/ 加载打包产物，相对路径最稳妥
export default defineConfig({
  plugins: [react(), tailwindcss()],
  base: "./",
  define: {
    // 版本显示单一来源：package.json version（发版时与 build.gradle 同步递增）
    "import.meta.env.VITE_APP_VERSION": JSON.stringify(pkg.version),
  },
  resolve: {
    // 与 frontend 保持同款 "@/..." 导入路径，平移组件时少改动
    alias: { "@": path.resolve(__dirname, "src") },
  },
  server: {
    // 5174：避开桌面端 dev 的 5173
    host: "127.0.0.1",
    port: 5174,
    strictPort: true,
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
