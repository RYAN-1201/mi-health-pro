import { Link } from "react-router-dom";
import { useApp } from "../lib/context";
import { Card, Empty, Badge, Button, Spinner } from "../components/ui";
import { PageHeader } from "../components/AppShell";
import { Freshness } from "../components/Freshness";
import { api } from "../lib/api";
import { useApi } from "../lib/useApi";
import { fmtInt, relativeTime } from "../lib/format";

const TYPE_LABELS: Record<string, string> = {
  daily_activity: "日常活动",
  heart_rate: "心率",
  sleep: "睡眠",
  workouts: "运动",
  body_measurements: "身体测量",
  spo2: "血氧",
  stress: "压力",
  abnormal_heart_beat: "异常心跳",
};

export default function SyncCenterPage() {
  const { status, statusError, refreshKey, triggerSync, syncing, reloadStatus } = useApp();
  const jobs = useApi(() => api.jobs(), [refreshKey, status?.queue.pending, status?.queue.running]);

  const queue = status?.queue;
  const types = status?.types ?? [];

  return (
    <>
      <PageHeader
        title="同步"
        subtitle={<Freshness meta={status ? { source: "local_db", data_as_of: null, last_synced_at: status.last_synced_at, stale: status.stale } : null} />}
        action={
          <div className="flex gap-2">
            <Button variant="secondary" onClick={() => void triggerSync()} loading={syncing}>
              立即同步
            </Button>
            <Button
              variant="secondary"
              onClick={() => void triggerSync({ mode: "backfill" })}
              loading={syncing}
            >
              回填历史
            </Button>
          </div>
        }
      />

      {statusError ? (
        <Card className="mt-5">
          <Empty title="无法读取同步状态" note={statusError} action={<Button onClick={() => void reloadStatus()}>重试</Button>} />
        </Card>
      ) : null}

      <div className="mt-5 grid gap-4 sm:grid-cols-3">
        <Card className="rise rise-1">
          <div className="label">同步频率</div>
          <div className="num mt-1 text-[26px] font-semibold">
            {status?.interval_minutes ?? "—"} <span className="muted text-[13px] font-normal">分钟</span>
          </div>
          <div className="faint mt-1 text-[11px]">后台 worker 按类型独立调度</div>
        </Card>
        <Card className="rise rise-2">
          <div className="label">最近一次成功</div>
          <div className="mt-1 text-[20px] font-semibold">{relativeTime(status?.last_synced_at)}</div>
          <div className="faint mt-1 text-[11px]">
            {status?.last_synced_at ? new Date(status.last_synced_at).toLocaleString("zh-CN") : "尚未同步"}
          </div>
        </Card>
        <Card className="rise rise-3">
          <div className="label">任务队列</div>
          <div className="mt-1 flex items-baseline gap-4">
            <span className="num text-[20px] font-semibold">
              {queue?.running ?? 0}
              <span className="faint ml-1 text-[11px] font-normal">运行</span>
            </span>
            <span className="num text-[20px] font-semibold">
              {queue?.pending ?? 0}
              <span className="faint ml-1 text-[11px] font-normal">等待</span>
            </span>
            <span className="num text-[20px] font-semibold" style={{ color: (queue?.failed ?? 0) > 0 ? "#FF3B30" : undefined }}>
              {queue?.failed ?? 0}
              <span className="faint ml-1 text-[11px] font-normal">失败</span>
            </span>
          </div>
        </Card>
      </div>

      <div className="mt-4">
        <Card className="rise rise-3 p-0">
          <div className="flex items-center justify-between p-5 pb-3">
            <h3 className="text-[15px] font-semibold">各数据类型</h3>
            <button
              className="text-[13px] font-medium"
              style={{ color: "var(--accent)" }}
              onClick={() => void reloadStatus()}
            >
              刷新
            </button>
          </div>
          {types.length === 0 ? (
            <Empty title="还没有同步记录" note="首次登录后，worker 会自动开始回填历史数据。" />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[560px] text-left text-[13px]">
                <thead>
                  <tr className="faint text-[11px] uppercase tracking-wide">
                    <th className="px-5 py-2 font-medium">类型</th>
                    <th className="px-3 py-2 font-medium">记录数</th>
                    <th className="px-3 py-2 font-medium">游标</th>
                    <th className="px-3 py-2 font-medium">最近成功</th>
                    <th className="px-5 py-2 font-medium">状态</th>
                  </tr>
                </thead>
                <tbody>
                  {types.map((type) => (
                    <tr key={type.data_type} className="border-t hairline">
                      <td className="px-5 py-3 font-medium">{TYPE_LABELS[type.data_type] ?? type.data_type}</td>
                      <td className="num px-3 py-3">{fmtInt(type.rows)}</td>
                      <td className="px-3 py-3">
                        {type.cursor_at ? new Date(type.cursor_at).toLocaleDateString("zh-CN") : "—"}
                      </td>
                      <td className="px-3 py-3">{relativeTime(type.last_success_at)}</td>
                      <td className="px-5 py-3">
                        {type.last_error ? (
                          <span title={type.last_error}>
                            <Badge tone="bad">失败 {type.consecutive_failures} 次</Badge>
                          </span>
                        ) : type.last_success_at ? (
                          <Badge tone="good">正常</Badge>
                        ) : (
                          <Badge tone="warn">待同步</Badge>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>

      <div className="mt-4">
        <Card className="rise rise-4 p-0">
          <div className="flex items-center justify-between p-5 pb-3">
            <h3 className="text-[15px] font-semibold">最近任务</h3>
            <button
              className="text-[13px] font-medium"
              style={{ color: "var(--accent)" }}
              onClick={async () => {
                await api.retryFailed();
                await reloadStatus();
              }}
            >
              重试全部失败
            </button>
          </div>
          {jobs.loading && !jobs.data ? (
            <div className="flex h-24 items-center justify-center">
              <Spinner />
            </div>
          ) : (jobs.data?.jobs ?? []).length === 0 ? (
            <Empty title="没有同步任务" />
          ) : (
            <ul className="max-h-[420px] overflow-auto">
              {(jobs.data?.jobs ?? []).slice(0, 30).map((job, index) => (
                <li key={job.id} className={`flex items-center gap-3 px-5 py-3 ${index ? "border-t hairline" : ""}`}>
                  <span className="flex-1">
                    <span className="text-[13px] font-medium">{TYPE_LABELS[job.data_type] ?? job.data_type}</span>
                    <span className="faint ml-2 text-[11px]">
                      {job.mode} · {relativeTime(job.created_at)}
                    </span>
                  </span>
                  {job.status === "error" || job.status === "blocked" ? (
                    <button
                      className="text-[12px] font-medium"
                      style={{ color: "var(--accent)" }}
                      onClick={async () => {
                        await api.retryJob(job.id);
                        await reloadStatus();
                      }}
                    >
                      重试
                    </button>
                  ) : null}
                  <JobBadge status={job.status} error={job.error} />
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      {!status?.account.configured ? (
        <Card className="mt-4">
          <Empty
            title="尚未登录小米账号"
            note="登录后才能开始同步。"
            action={
              <Link to="/settings?login=1">
                <Button>去登录</Button>
              </Link>
            }
          />
        </Card>
      ) : null}
    </>
  );
}

function JobBadge({ status, error }: { status: string; error: string | null }) {
  const map: Record<string, { tone: "good" | "warn" | "bad" | "neutral" | "info"; label: string }> = {
    done: { tone: "good", label: "完成" },
    running: { tone: "info", label: "进行中" },
    pending: { tone: "neutral", label: "等待" },
    error: { tone: "bad", label: "失败" },
    blocked: { tone: "bad", label: "需要登录" },
  };
  const item = map[status] ?? { tone: "neutral" as const, label: status };
  return (
    <span title={error ?? undefined}>
      <Badge tone={item.tone}>{item.label}</Badge>
    </span>
  );
}
