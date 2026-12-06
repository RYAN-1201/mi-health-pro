import { useEffect, useState } from "react";
import { ApiError, sessionApi } from "../lib/api";
import { Button, Spinner } from "./ui";

type Gate = "checking" | "in" | "out" | "error";

export default function AuthGate({ children }: { children: React.ReactNode }) {
  const [gate, setGate] = useState<Gate>("checking");
  const [error, setError] = useState<string | null>(null);

  const check = async () => {
    setGate("checking");
    setError(null);
    try {
      const result = await sessionApi.status();
      setGate(result.data.authenticated ? "in" : "out");
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "无法连接服务");
      setGate("error");
    }
  };

  useEffect(() => {
    void check();
  }, []);

  if (gate === "in") return <>{children}</>;

  return (
    <div className="flex min-h-screen items-center justify-center px-4">
      <div className="w-full max-w-[380px]">
        <div className="mb-8 flex flex-col items-center text-center">
          <div
            className="mb-4 flex h-14 w-14 items-center justify-center rounded-[16px] text-[22px] font-bold text-white"
            style={{ background: "linear-gradient(145deg, #FF375F, #FF9F0A)" }}
          >
            M
          </div>
          <h1 className="text-[22px] font-semibold tracking-tight">Mi Health Pro</h1>
          <p className="muted mt-1 text-[13px]">小米运动健康 · 本地数据中心</p>
        </div>

        <div className="card p-6">
          {gate === "checking" ? (
            <div className="flex h-[150px] items-center justify-center">
              <Spinner size={22} />
            </div>
          ) : gate === "error" ? (
            <div className="text-center">
              <p className="text-[14px] font-medium">暂时无法连接服务</p>
              <p className="muted mt-1 text-[12px]">{error}</p>
              <div className="mt-4">
                <Button variant="secondary" onClick={() => void check()}>
                  重试
                </Button>
              </div>
            </div>
          ) : (
            <LoginForm onSuccess={() => setGate("in")} />
          )}
        </div>

        <p className="faint mt-5 text-center text-[11px] leading-relaxed">
          密码在首次启动时自动生成并保存在服务器的
          <code className="mx-1 font-mono">data/admin-password.txt</code>；
          容器部署可执行
          <code className="mx-1 font-mono">docker compose exec api cat /data/admin-password.txt</code>
          查看。
        </p>
      </div>
    </div>
  );
}

function LoginForm({ onSuccess }: { onSuccess: () => void }) {
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!password || busy) return;
    setBusy(true);
    setError(null);
    try {
      await sessionApi.login(password);
      onSuccess();
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "登录失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit}>
      <label className="label" htmlFor="mihp-password">
        访问密码
      </label>
      <input
        id="mihp-password"
        type="password"
        autoFocus
        autoComplete="current-password"
        value={password}
        onChange={(event) => setPassword(event.target.value)}
        className="mt-2 w-full rounded-xl border bg-transparent px-3 py-2.5 text-[15px] outline-none hairline"
        placeholder="••••••••"
      />
      {error ? (
        <p className="mt-2 text-[12px]" style={{ color: "#FF3B30" }}>
          {error}
        </p>
      ) : null}
      <button
        type="submit"
        disabled={busy || !password}
        className="tap mt-4 w-full rounded-pill py-2.5 text-[15px] font-semibold text-white disabled:opacity-50"
        style={{ background: "var(--accent)" }}
      >
        {busy ? "验证中…" : "进入"}
      </button>
    </form>
  );
}
