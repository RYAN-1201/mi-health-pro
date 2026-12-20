import { useEffect, useRef, useState } from "react";
import { api, type UpdateInfo } from "../lib/api";
import { relativeTime } from "../lib/format";
import { Badge, Button, Card, CopyButton, DefinitionRow, Modal, Spinner } from "./ui";

const MANUAL_STEPS = `cd /path/to/mi-health-pro
git pull            # tar 部署：下载 Release 源码包覆盖项目目录（保留 .env）
docker compose up -d --build`;

const ENABLE_UPDATER = `echo "COMPOSE_PROFILES=updater" >> .env
docker compose up -d`;

type Phase = "idle" | "upgrading" | "restarting" | "done" | "failed";

export function UpdateCard() {
  const [info, setInfo] = useState<UpdateInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [phase, setPhase] = useState<Phase>("idle");
  const [target, setTarget] = useState<string | null>(null);
  const timer = useRef<number | null>(null);

  useEffect(() => {
    api
      .update()
      .then((payload) => setInfo(payload.data))
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "加载失败"))
      .finally(() => {
        setLoading(false);
        if (window.location.hash === "#update") {
          window.setTimeout(() => document.getElementById("update")?.scrollIntoView({ behavior: "smooth" }), 50);
        }
      });
    return () => {
      if (timer.current) window.clearInterval(timer.current);
    };
  }, []);

  // Resume the progress view if an upgrade is already running (e.g. page reloaded).
  useEffect(() => {
    if (phase === "idle" && info?.updater.state === "running" && info.updater.tag) {
      startPolling(info.updater.tag);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [info]);

  const check = async () => {
    setChecking(true);
    setError(null);
    try {
      setInfo((await api.checkUpdate()).data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "检查失败");
    } finally {
      setChecking(false);
    }
  };

  const startPolling = (tag: string) => {
    setTarget(tag);
    setPhase("upgrading");
    if (timer.current) window.clearInterval(timer.current);
    timer.current = window.setInterval(async () => {
      try {
        const next = (await api.update()).data;
        setInfo(next);
        if (`v${next.current}` === tag) {
          setPhase("done");
          if (timer.current) window.clearInterval(timer.current);
          // New frontend assets ship with the new image.
          window.setTimeout(() => window.location.reload(), 1500);
        } else if (next.updater.state === "failed" && next.updater.tag === tag) {
          setPhase("failed");
          if (timer.current) window.clearInterval(timer.current);
        } else {
          setPhase("upgrading");
        }
      } catch {
        setPhase("restarting"); // API container is being recreated
      }
    }, 3000);
  };

  const apply = async () => {
    if (!info?.latest) return;
    setConfirmOpen(false);
    setError(null);
    try {
      setInfo((await api.applyUpdate(info.latest.tag)).data);
      startPolling(info.latest.tag);
    } catch (err) {
      setError(err instanceof Error ? err.message : "升级请求失败");
    }
  };

  const latest = info?.latest ?? null;
  const updater = info?.updater;
  const busy = phase === "upgrading" || phase === "restarting";

  return (
    <Card className="rise">
      <div id="update" className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-[15px] font-semibold">版本与更新</h3>
          <p className="faint mt-1 text-[12px]">
            {info?.enabled === false
              ? "已关闭自动检查（MIHP_UPDATE_CHECK=0）"
              : `每 6 小时向 GitHub 查询 ${info?.repo ?? ""} 的最新 Release，只比较版本号`}
          </p>
        </div>
        {info?.enabled !== false ? (
          <Button variant="secondary" onClick={() => void check()} loading={checking} disabled={busy}>
            检查更新
          </Button>
        ) : null}
      </div>

      {loading ? (
        <div className="mt-4">
          <Spinner />
        </div>
      ) : (
        <div className="mt-3">
          <DefinitionRow label="当前版本" value={info ? `v${info.current}` : "—"} mono />
          <DefinitionRow
            label="最新 Release"
            value={
              latest ? (
                <span className="inline-flex items-center gap-2">
                  {latest.tag}
                  {info?.update_available ? <Badge tone="info">有新版本</Badge> : <Badge tone="good">已是最新</Badge>}
                </span>
              ) : info?.checked_at && !info.error ? (
                "仓库暂无 Release"
              ) : (
                "—"
              )
            }
          />
          {info?.checked_at ? <DefinitionRow label="上次检查" value={relativeTime(info.checked_at)} /> : null}
        </div>
      )}

      {info?.error ? (
        <p className="mt-3 text-[12px]" style={{ color: "#FF9500" }}>
          检查失败：{info.error}
        </p>
      ) : null}
      {error ? (
        <p className="mt-3 text-[12px]" style={{ color: "#FF3B30" }}>
          {error}
        </p>
      ) : null}

      {info?.update_available && latest ? (
        <div className="card-soft mt-4 p-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <div className="text-[14px] font-semibold">{latest.name}</div>
            <div className="faint text-[11px]">
              {latest.published_at ? `发布于 ${relativeTime(latest.published_at)}` : null}
              {latest.url ? (
                <>
                  {" · "}
                  <a href={latest.url} target="_blank" rel="noreferrer" style={{ color: "var(--accent)" }}>
                    在 GitHub 查看
                  </a>
                </>
              ) : null}
            </div>
          </div>
          {latest.notes ? (
            <pre className="muted mt-2 max-h-48 overflow-auto whitespace-pre-wrap font-sans text-[12px] leading-relaxed">
              {latest.notes}
            </pre>
          ) : null}

          <div className="mt-4">
            {busy || phase === "done" || phase === "failed" ? (
              <UpgradeProgress phase={phase} target={target} message={updater?.message ?? null} />
            ) : updater?.available ? (
              <Button onClick={() => setConfirmOpen(true)}>一键升级到 {latest.tag}</Button>
            ) : (
              <div>
                <p className="muted text-[12px]">在服务器项目目录执行：</p>
                <CodeBlock text={MANUAL_STEPS} />
                <p className="faint mt-3 text-[12px]">
                  想在网页上一键升级，需要先启用升级器容器（挂载 docker.sock，仅建议自己的服务器使用）：
                </p>
                <CodeBlock text={ENABLE_UPDATER} />
              </div>
            )}
          </div>
        </div>
      ) : null}

      <Modal open={confirmOpen} onClose={() => setConfirmOpen(false)} title={`升级到 ${latest?.tag ?? ""}`}>
        <ul className="muted list-disc space-y-1.5 pl-5 text-[13px]">
          <li>先在数据卷里做一份数据库快照（/data/backups，保留最近 3 份）。</li>
          <li>下载官方源码并构建新镜像，构建期间现网正常使用，失败不会改动现网。</li>
          <li>构建完成后替换代码并重启 api 与 worker，页面会中断十几秒后自动刷新。</li>
        </ul>
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="secondary" onClick={() => setConfirmOpen(false)}>
            取消
          </Button>
          <Button onClick={() => void apply()}>开始升级</Button>
        </div>
      </Modal>
    </Card>
  );
}

function UpgradeProgress({ phase, target, message }: { phase: Phase; target: string | null; message: string | null }) {
  if (phase === "done") {
    return <p className="text-[13px] font-medium" style={{ color: "#34C759" }}>已升级到 {target}，正在刷新页面…</p>;
  }
  if (phase === "failed") {
    return (
      <p className="text-[13px]" style={{ color: "#FF3B30" }}>
        升级失败：{message ?? "未知错误"}
      </p>
    );
  }
  return (
    <div className="flex items-center gap-2 text-[13px]">
      <Spinner size={14} />
      <span>{phase === "restarting" ? "服务重启中，稍等片刻…" : message ?? `正在升级到 ${target}…`}</span>
    </div>
  );
}

function CodeBlock({ text }: { text: string }) {
  return (
    <div className="card-soft mt-2 flex items-start gap-2 p-3">
      <pre className="flex-1 overflow-x-auto font-mono text-[12px] leading-relaxed">{text}</pre>
      <CopyButton text={text} />
    </div>
  );
}
