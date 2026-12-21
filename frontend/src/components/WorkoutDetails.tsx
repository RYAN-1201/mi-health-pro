import type { ReactNode } from "react";
import { fmtNum } from "../lib/format";

/*
 * Readable view over a workout's raw upstream `details`.
 * Only keys whose meaning is clear are promoted; units are attached only where the
 * value can be cross-checked against other fields (zone durations sum to `duration`
 * in seconds, avg_speed matches distance/duration in km/h).
 * Zero is treated as "not reported" for promoted metrics; every key, zero or not,
 * stays available in the raw list.
 */

type Details = Record<string, unknown>;

type Part = { key: string; label: string; color: string };

const HR_ZONES: Part[] = [
  { key: "hrm_warm_up_duration", label: "热身", color: "#8E8E93" },
  { key: "hrm_fat_burning_duration", label: "燃脂", color: "#0A84FF" },
  { key: "hrm_aerobic_duration", label: "有氧", color: "#34C759" },
  { key: "hrm_anaerobic_duration", label: "无氧", color: "#FF9F0A" },
  { key: "hrm_extreme_duration", label: "极限", color: "#FF3B30" },
];

const EMOTIONS: Part[] = [
  { key: "emotion_relaxed_sec", label: "放松", color: "#34C759" },
  { key: "emotion_focused_sec", label: "专注", color: "#0A84FF" },
  { key: "emotion_excited_sec", label: "兴奋", color: "#FF9F0A" },
  { key: "emotion_tense_sec", label: "紧张", color: "#FF6482" },
  { key: "emotion_high_pressure_sec", label: "高压", color: "#FF3B30" },
];

const STRESS: Part[] = [
  { key: "stress_relaxed_sec", label: "放松", color: "#34C759" },
  { key: "stress_light_sec", label: "轻度", color: "#0A84FF" },
  { key: "stress_moderate_sec", label: "中度", color: "#FF9F0A" },
  { key: "stress_heavy_sec", label: "高度", color: "#FF3B30" },
];

type Metric = { key: string; label: string; unit?: string; format?: (value: number) => string };

const TRAINING: Metric[] = [
  { key: "train_effect", label: "有氧训练效果" },
  { key: "anaerobic_train_effect", label: "无氧训练效果" },
  { key: "train_load", label: "训练负荷" },
  { key: "vo2_max", label: "最大摄氧量" },
  { key: "recover_time", label: "恢复时间" },
];

const MOTION: Metric[] = [
  { key: "avg_speed", label: "平均速度", unit: "km/h", format: (v) => fmtNum(v, 1) },
  { key: "max_speed", label: "最高速度", unit: "km/h", format: (v) => fmtNum(v, 1) },
  { key: "avg_cadence", label: "平均步频", unit: "步/分" },
  { key: "max_cadence", label: "最高步频", unit: "步/分" },
  { key: "avg_stride", label: "平均步幅" },
  { key: "avg_touchdown_duration", label: "平均触地时间" },
  { key: "avg_vertical_amplitude", label: "平均垂直振幅" },
  { key: "avg_vertical_stride_ratio", label: "垂直步幅比" },
];

const STRESS_METRICS: Metric[] = [
  { key: "max_stress", label: "最高压力" },
  { key: "min_stress", label: "最低压力" },
];

function positive(details: Details, key: string): number | null {
  const value = details[key];
  return typeof value === "number" && Number.isFinite(value) && value > 0 ? value : null;
}

function fmtSeconds(total: number): string {
  const s = Math.round(total);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  if (h) return `${h}小时${m}分`;
  if (m) return sec ? `${m}分${sec}秒` : `${m}分`;
  return `${sec}秒`;
}

function Section({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section className="mt-5">
      <div className="mb-2 flex items-baseline justify-between gap-3">
        <h4 className="text-[13px] font-semibold">{title}</h4>
        {note ? <span className="faint text-[11px]">{note}</span> : null}
      </div>
      {children}
    </section>
  );
}

function Breakdown({ details, parts }: { details: Details; parts: Part[] }) {
  const rows = parts.map((part) => ({ ...part, value: positive(details, part.key) ?? 0 }));
  const total = rows.reduce((sum, row) => sum + row.value, 0);
  if (!total) return null;
  return (
    <div>
      <div className="flex h-2.5 overflow-hidden rounded-pill" style={{ background: "var(--ring-track)" }}>
        {rows.map((row) =>
          row.value ? (
            <div
              key={row.key}
              title={`${row.label} ${fmtSeconds(row.value)}`}
              style={{ width: `${(row.value / total) * 100}%`, background: row.color }}
            />
          ) : null
        )}
      </div>
      <div className="mt-3 grid grid-cols-1 gap-1.5 text-[12px] sm:grid-cols-2 sm:gap-x-6">
        {rows.map((row) => (
          <div key={row.key} className="flex items-center gap-2">
            <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: row.color }} />
            <span className="muted">{row.label}</span>
            <span className="num ml-auto font-medium">{row.value ? fmtSeconds(row.value) : "—"}</span>
            <span className="faint num w-9 text-right">{Math.round((row.value / total) * 100)}%</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function MetricGrid({ details, metrics }: { details: Details; metrics: Metric[] }) {
  const items = metrics.flatMap((metric) => {
    const value = positive(details, metric.key);
    return value === null ? [] : [{ ...metric, value }];
  });
  if (!items.length) return null;
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
      {items.map((item) => (
        <div key={item.key} className="card-soft p-3">
          <div className="faint text-[11px]">{item.label}</div>
          <div className="num mt-1 text-[16px] font-semibold">
            {item.format ? item.format(item.value) : fmtNum(item.value, 1)}
            {item.unit ? <span className="faint ml-1 text-[11px] font-normal">{item.unit}</span> : null}
          </div>
        </div>
      ))}
    </div>
  );
}

const hasAny = (details: Details, keys: { key: string }[]) => keys.some((item) => positive(details, item.key) !== null);

export function WorkoutDetails({ details }: { details: Details | null }) {
  if (!details || !Object.keys(details).length) return null;
  const promoted = [HR_ZONES, EMOTIONS, STRESS, TRAINING, MOTION, STRESS_METRICS].flat();
  const promotedKeys = new Set(promoted.filter((item) => positive(details, item.key) !== null).map((item) => item.key));
  const rest = Object.entries(details)
    .filter(([key]) => !promotedKeys.has(key))
    .sort(([a], [b]) => a.localeCompare(b));

  return (
    <div>
      {hasAny(details, HR_ZONES) ? (
        <Section title="心率区间" note="各区间停留时长">
          <Breakdown details={details} parts={HR_ZONES} />
        </Section>
      ) : null}
      {hasAny(details, TRAINING) ? (
        <Section title="训练效果" note="设备原始数值">
          <MetricGrid details={details} metrics={TRAINING} />
        </Section>
      ) : null}
      {hasAny(details, MOTION) ? (
        <Section title={hasAny(details, MOTION.filter((m) => !m.key.includes("speed"))) ? "速度与跑姿" : "速度"}>
          <MetricGrid details={details} metrics={MOTION} />
        </Section>
      ) : null}
      {hasAny(details, EMOTIONS) ? (
        <Section title="状态分布">
          <Breakdown details={details} parts={EMOTIONS} />
        </Section>
      ) : null}
      {hasAny(details, STRESS) || hasAny(details, STRESS_METRICS) ? (
        <Section title="压力分布">
          <Breakdown details={details} parts={STRESS} />
          <div className="mt-3">
            <MetricGrid details={details} metrics={STRESS_METRICS} />
          </div>
        </Section>
      ) : null}

      {rest.length ? (
        <details className="card-soft mt-5 p-4">
          <summary className="faint cursor-pointer text-[11px] tracking-wide">
            {promotedKeys.size ? "其他原始字段" : "全部原始字段"}（{rest.length}）
          </summary>
          <div className="mt-3 grid max-h-72 grid-cols-1 gap-y-1.5 overflow-y-auto pr-1 text-[12px]">
            {rest.map(([key, value]) => (
              <div key={key} className="flex min-w-0 justify-between gap-3">
                <span className="faint truncate font-mono text-[11px]" title={key}>
                  {key}
                </span>
                <span className="num shrink-0 font-medium">
                  {typeof value === "object" && value !== null ? JSON.stringify(value) : String(value)}
                </span>
              </div>
            ))}
          </div>
        </details>
      ) : null}
    </div>
  );
}
