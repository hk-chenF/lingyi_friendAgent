import { useEffect, useState } from "react";

import AuthForm from "./components/AuthForm";
import ChatApp from "./components/ChatApp";
import { clearToken, getToken } from "./lib/api";
import { stopMonitor } from "./lib/native";

/** 入口：有 JWT 进对话界面，没有进登录 / 注册（平移自 frontend/app/page.tsx）。 */
export default function App() {
  const [token, setToken] = useState<string | null>(null);
  const [ready, setReady] = useState(false); // 等 localStorage 可读，避免闪烁

  useEffect(() => {
    setToken(getToken());
    setReady(true);
  }, []);

  function handleLogout() {
    clearToken();
    void stopMonitor(); // 登出即停掉原生前台服务，不再轮询/提醒
    setToken(null);
  }

  if (!ready) return null;
  if (!token) return <AuthForm onAuthed={setToken} />;
  return <ChatApp token={token} onLogout={handleLogout} />;
}
