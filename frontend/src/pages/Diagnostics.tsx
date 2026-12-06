import { useState } from "react";
import { diagnosticsApi, type DiagnosticsType } from "../lib/api";
import { useApi } from "../lib/useApi";
import { useApp } from "../lib/context";
import { Badge, Button, Card, Empty, Spinner } from "../components/ui";
import { PageHeader } from "../components/AppShell";
import { Freshness } from "../components/Freshness";
import { fmtInt, relativeTime } from "../lib/format";
import { IconAlert, IconChevron, IconInfo, IconRefresh } from "../components/Icons";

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

export default function DiagnosticsPage() {
  const { refreshKey } = useApp();
  const diagnostics = useApi(() => diagnosticsApi.overview(), [refreshKey]);
  const [open, setOpen] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const types = diagnostics.data?.types ?? [];

  const reparse = async (dataType: string) => {
    setBusy(dataType);
    setNotice(null);
    try {
      const result = await diagnosticsApi.reparse(dataType);
      const data = result.data;
      setNotice(
        `${TYPE_LABELS[dataType] ?? dataType}：读取 ${data.raw} 条原始记录，解析 ${data.parsed} 条，` +
          `新增/变更 ${data.added_or_changed} 条（${data.duration_ms} ms）`
      );
      diagnostics.reload();
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "重解析失败");
    } finally {
      setBusy(null);
    }
  };

  return (
    <>
      <PageHeader
        title="数据诊断"
        subtitle={<Freshness meta={diagnostics.meta} prefix="数据同步" />}
        action={
          <Button variant="secondary" onClick={diagnostics.reload} loading={diagnostics.loading}>
            <IconRefresh size={15} />
            刷新
          </Button>
        }
      />

      <p className="muted mt-3 max-w-[720px] text-[13px] leading-relaxed">
        这里展示每种数据类型在<b>云端原始记录</b>与<b>本地标准化表</b>之间的差异。
        「重新解析」只读取本机已保存的原始 JSON 重跑映射，不会重新请求小米云端。
      </p>

      {notice ? (
        <Card className="mt-4 py-3">
          <div className="text-[13px]">{notice}</div>
        </Card>
      ) : null}

      {(diagnostics.data?.warnings ?? []).length > 0 ? (
        <Card className="mt-4">
          <div className="flex items-start gap-3">
            <div className="mt-0.5" style={{ color: "#FF9500" }}>
              <IconAlert size={18} />
            </div>
            <div>
              <h3 className="text-[14px] font-semibold">有原始数据没有成功入库</h3>
              <ul className="muted mt-1 space-y-1 text-[12px]">
                {diagnostics.data?.warnings.map((warning) => (
                  <li key={warning}>{warning}</li>
                ))}
              </ul>
            </div>
          </div>
        </Card>
      ) : null}

      {diagnostics.loading && !diagnostics.data ? (
        <div className="flex h-64 items-center justify-center">
          <Spinner size={22} />
        </div>
      ) : types.length === 0 ? (
        <Card className="mt-4">
          <Empty
            title="还没有可诊断的数据"
            note="先登录小米账号并完成一次同步。"
          />
        </Card>
      ) : (
        <div className="mt-4 space-y-2">
          {types.map((entry) => (
            <TypeCard
              key={entry.data_type}
              entry={entry}
              open={open === entry.data_type}
              busy={busy === entry.data_type}
              onToggle={() => setOpen(open === entry.data_type ? null : entry.data_type)}
              onReparse={() => void reparse(entry.data_type)}
            />
          ))}
        </div>
      )}

      <Card className="mt-4">
        <div className="flex items-start gap-3">
          <div className="mt-0.5 faint">
            <IconInfo size={16} />
          </div>
          <p className="faint text-[12px] leading-relaxed">
            字段覆盖率来自最近 {diagnostics.data?.sample_size ?? 0} 条原始记录的统计，用于判断上游是否更改了字段名。
            解析率是抽样估算，不等于全量数据比例。
          </p>
        </div>
      </Card>
    </>
  );
}

function TypeCard({
  entry,
  open,
  busy,
  onToggle,
  onReparse,
}: {
  entry: DiagnosticsType;
  open: boolean;
  busy: boolean;
  onToggle: () => void;
  onReparse: () => void;
}) {
  const label = TYPE_LABELS[entry.data_type] ?? entry.data_type;
  const healthy = entry.raw > 0 && entry.stored > 0 && (entry.parse_ratio ?? 1) >= 0.9;

  return (
    <Card className="p-0">
      <button
        onClick={onToggle}
        className="flex w-full items-center gap-4 px-5 py-4 text-left"
        aria-expanded={open}
      >
        <span
          className="h-2 w-2 shrink-0 rounded-full"
          style={{ background: healthy ? "#34C759" : entry.stored > 0 ? "#FF9500" : "#8E8E93" }}
        />
        <span className="w-[92px] shrink-0 text-[14px] font-semibold">{label}</span>
        <span className="faint hidden flex-1 text-[12px] sm:block">
          原始 {fmtInt(entry.raw)} · 入库 {fmtInt(entry.stored)}
          {entry.aggregated
            ? ` · 最近 ${entry.sample} 条 → ${entry.parsed} 天`
            : entry.parse_ratio !== null
              ? ` · 解析率 ${(entry.parse_ratio * 100).toFixed(0)}%`
              : ""}
        </span>
        <span className="flex-1 sm:hidden" />
        {entry.diagnosis ? (
          <Badge tone={entry.stored > 0 ? "warn" : "bad"}>需关注</Badge>
        ) : (
          <Badge tone="good">正常</Badge>
        )}
        <IconChevron
          size={15}
          className={`faint transition-transform ${open ? "rotate-90" : ""}`}
        />
      </button>

      {open ? (
        <div className="border-t px-5 py-4 hairline">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Mini label="云端原始" value={fmtInt(entry.raw)} />
            <Mini label="标准化入库" value={fmtInt(entry.stored)} />
            <Mini
              label={entry.aggregated ? "抽样聚合" : "抽样解析"}
              value={
                entry.sample
                  ? entry.aggregated
                    ? `${entry.valid_items}/${entry.sample} → ${entry.parsed} 天`
                    : `${entry.parsed}/${entry.sample}`
                  : "—"
              }
            />
            <Mini label="最近抓取" value={relativeTime(entry.last_raw_at)} />
          </div>

          {entry.diagnosis ? (
            <p className="mt-3 text-[12px]" style={{ color: "#FF9500" }}>
              {entry.diagnosis}
            </p>
          ) : null}
          {entry.newest_record ? (
            <p className="faint mt-1 text-[11px]">最新记录：{entry.newest_record}</p>
          ) : null}

          {entry.fields.length > 0 ? (
            <div className="mt-4">
              <div className="faint mb-2 text-[11px] uppercase tracking-wide">字段覆盖</div>
              <div className="flex flex-wrap gap-1.5">
                {entry.fields.map((field) => (
                  <span
                    key={field.name}
                    className="card-soft rounded-pill px-2 py-0.5 font-mono text-[10px]"
                    title={`${field.count} 条记录包含该字段`}
                  >
                    {field.name}
                    <span className="faint ml-1">{Math.round(field.ratio * 100)}%</span>
                  </span>
                ))}
              </div>
            </div>
          ) : null}

          {entry.recent.length > 0 ? (
            <details className="mt-4">
              <summary className="muted cursor-pointer text-[12px]">查看最近原始记录</summary>
              <div className="mt-2 space-y-2">
                {entry.recent.map((item, index) => (
                  <pre
                    key={index}
                    className="card-soft max-h-[220px] overflow-auto p-3 text-[10.5px] leading-relaxed"
                  >
                    {item.json}
                  </pre>
                ))}
              </div>
            </details>
          ) : null}

          <div className="mt-4 flex items-center gap-3">
            <Button variant="secondary" onClick={onReparse} loading={busy}>
              重新解析
            </Button>
            <span className="faint text-[11px]">
              仅重跑本地映射，不访问小米云端
            </span>
          </div>
        </div>
      ) : null}
    </Card>
  );
}

function Mini({ label, value }: { label: string; value: string }) {
  return (
    <div className="card-soft p-3">
      <div className="faint text-[11px]">{label}</div>
      <div className="num mt-1 text-[15px] font-semibold">{value}</div>
    </div>
  );
}
