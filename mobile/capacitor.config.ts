import type { CapacitorConfig } from "@capacitor/cli";

const config: CapacitorConfig = {
  appId: "com.aicompanion.mobile",
  appName: "零一",
  webDir: "dist",
  server: {
    // http scheme → WebView 来源为 http://localhost：
    // 1) 避免 https 页面请求 http 后端被混合内容(mixed content)拦截
    // 2) 服务器 APP_CORS_ORIGINS 需追加 "http://localhost"
    androidScheme: "http",
    cleartext: true,
  },
  android: {
    allowMixedContent: true,
  },
};

export default config;
