import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // 静态导出：next build 产出纯静态 out/，服务器上用 nginx 直接托管（无需 Node 运行时）。
  // 本地 next dev 不受影响。
  output: "export",
};

export default nextConfig;
