"use client";

import { useState } from "react";

import { login, register, setToken } from "@/lib/api";

type Mode = "login" | "register";

export default function AuthForm({ onAuthed }: { onAuthed: (token: string) => void }) {
  const [mode, setMode] = useState<Mode>("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (busy) return;
    setError(null);
    setBusy(true);
    try {
      if (mode === "register") {
        await register(username, password, displayName || undefined);
      }
      const tokenResponse = await login(username, password);
      setToken(tokenResponse.access_token);
      onAuthed(tokenResponse.access_token);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "网络错误，请重试");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-6">
      <div className="mb-8 text-center">
        <h1 className="text-3xl font-bold tracking-tight">AI Companion</h1>
        <p className="mt-2 text-sm text-neutral-500 dark:text-neutral-400">
          你的 AI 伴侣，记得你们聊过的每一件事
        </p>
      </div>

      <form
        onSubmit={handleSubmit}
        className="rounded-2xl border border-neutral-200 bg-white p-6 shadow-sm dark:border-neutral-800 dark:bg-neutral-900"
      >
        <div className="mb-5 grid grid-cols-2 gap-1 rounded-lg bg-neutral-100 p-1 dark:bg-neutral-800">
          <button
            type="button"
            onClick={() => setMode("login")}
            className={`rounded-md py-1.5 text-sm font-medium transition-colors ${
              mode === "login"
                ? "bg-white text-neutral-900 shadow-sm dark:bg-neutral-700 dark:text-neutral-100"
                : "text-neutral-500 dark:text-neutral-400"
            }`}
          >
            登录
          </button>
          <button
            type="button"
            onClick={() => setMode("register")}
            className={`rounded-md py-1.5 text-sm font-medium transition-colors ${
              mode === "register"
                ? "bg-white text-neutral-900 shadow-sm dark:bg-neutral-700 dark:text-neutral-100"
                : "text-neutral-500 dark:text-neutral-400"
            }`}
          >
            注册
          </button>
        </div>

        <label className="mb-1 block text-sm font-medium" htmlFor="username">
          用户名
        </label>
        <input
          id="username"
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          autoComplete="username"
          required
          minLength={3}
          className="mb-4 w-full rounded-lg border border-neutral-300 bg-white px-3 py-2 text-sm outline-none focus:border-neutral-500 dark:border-neutral-700 dark:bg-neutral-800"
        />

        <label className="mb-1 block text-sm font-medium" htmlFor="password">
          密码
        </label>
        <input
          id="password"
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete={mode === "login" ? "current-password" : "new-password"}
          required
          minLength={8}
          className="mb-4 w-full rounded-lg border border-neutral-300 bg-white px-3 py-2 text-sm outline-none focus:border-neutral-500 dark:border-neutral-700 dark:bg-neutral-800"
        />
        <p className="-mt-2 mb-4 text-xs text-neutral-400">
          {mode === "register" ? "至少 8 位" : ""}
        </p>

        {mode === "register" && (
          <>
            <label className="mb-1 block text-sm font-medium" htmlFor="displayName">
              昵称（可选）
            </label>
            <input
              id="displayName"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              className="mb-4 w-full rounded-lg border border-neutral-300 bg-white px-3 py-2 text-sm outline-none focus:border-neutral-500 dark:border-neutral-700 dark:bg-neutral-800"
            />
          </>
        )}

        {error && (
          <p className="mb-4 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-600 dark:bg-red-950/40 dark:text-red-400">
            {error}
          </p>
        )}

        <button
          type="submit"
          disabled={busy}
          className="w-full rounded-lg bg-neutral-900 py-2.5 text-sm font-semibold text-white transition-opacity disabled:opacity-50 dark:bg-neutral-100 dark:text-neutral-900"
        >
          {busy ? "请稍候…" : mode === "login" ? "登录" : "注册并登录"}
        </button>
      </form>
    </main>
  );
}
