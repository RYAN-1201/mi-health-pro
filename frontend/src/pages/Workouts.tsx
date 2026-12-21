import { useMemo, useState } from "react";
import { api, type Workout } from "../lib/api";
import { useApi } from "../lib/useApi";
import { useApp } from "../lib/context";
import { Card, Empty, Modal, Segmented, Spinner, Stat } from "../components/ui";
import { Freshness } from "../components/Freshness";
import { PageHeader } from "../components/AppShell";
import {
  fmtDayWithWeek,
  fmtDuration,
  fmtInt,
  fmtKm,
  fmtNum,
  fmtTime,
  isoDay,
} from "../lib/format";
import { activityMeta } from "../lib/activities";
import { IconRun } from "../components/Icons";

type Range = "30d" | "90d";

function pace(workout: Workout): string {
  if (!workout.distance_m || !workout.duration_minutes) return "—";
  const secondsPerKm = (workout.duration_minutes * 60) / (workout.distance_m / 1000);
  if (!Number.isFinite(secondsPerKm) || secondsPerKm <= 0) return "—";
  const minutes = Math.floor(secondsPerKm / 60);
  const seconds = Math.round(secondsPerKm % 60);
  return `${minutes}'${String(seconds).padStart(2, "0")}"`;
}

export default function WorkoutsPage() {
  const { refreshKey } = useApp();
  const [range, setRange] = useState<Range>("30d");
  const [selected, setSelected] = useState<Workout | null>(null);
  const days = range === "30d" ? 29 : 89;
  const start = isoDay(-days);
  const end = isoDay();

  const workouts = useApi(() => api.workouts(start, end), [start, end, refreshKey]);
  const summary = (workouts.data?.summary ?? {}) as {
    count?: number;
    total_minutes?: number;
    total_km?: number;
    total_kcal?: number;
    by_type?: Record<string, { count: number; minutes: number; km: number }>;
  };
  const items = workouts.data?.workouts ?? [];

  const grouped = useMemo(() => {
    const map = new Map<string, Workout[]>();
    for (const workout of items) {
      const day = workout.local_date;
      if (!map.has(day)) map.set(day, []);
      map.get(day)!.push(workout);
    }
    return [...map.entries()].sort((a, b) => (a[0] < b[0] ? 1 : -1));
  }, [items]);

  return (
    <>
      <PageHeader
        title="运动"
        subtitle={<Freshness meta={workouts.meta} />}
        action={
          <Segmented
            options={[
              { value: "30d", label: "30 天" },
              { value: "90d", label: "90 天" },
            ]}
            value={range}
            onChange={setRange}
          />
        }
      />

      <Card className="rise rise-1 mt-5">
        <div className="grid grid-cols-4 gap-4">
          <Stat label="次数" value={fmtInt(summary.count ?? 0)} unit="次" />
          <Stat label="总时长" value={fmtInt(summary.total_minutes ?? 0)} unit="分钟" />
          <Stat label="总距离" value={fmtNum(summary.total_km ?? 0, 2)} unit="公里" />
          <Stat label="总消耗" value={fmtInt(summary.total_kcal ?? 0)} unit="千卡" />
        </div>
        {summary.by_type && Object.keys(summary.by_type).length > 0 ? (
          <div className="mt-5 flex flex-wrap gap-2 border-t pt-4 hairline">
            {Object.entries(summary.by_type).map(([type, value]) => (
              <span key={type} className="card-soft rounded-pill px-3 py-1 text-[12px]">
                {activityMeta(type).label} · {value.count} 次
              </span>
            ))}
          </div>
        ) : null}
      </Card>

      {workouts.loading && !workouts.data ? (
        <div className="flex h-64 items-center justify-center">
          <Spinner />
        </div>
      ) : grouped.length === 0 ? (
        <Card className="mt-4">
          <Empty
            icon={<IconRun size={26} />}
            title="这段时间没有运动记录"
            note="在小米运动健康里手动记录或由设备自动识别的运动会同步到这里。"
          />
        </Card>
      ) : (
        <div className="mt-6 space-y-6">
          {grouped.map(([day, list]) => (
            <div key={day}>
              <h2 className="mb-2 px-1 text-[13px] font-semibold uppercase tracking-wide faint">
                {fmtDayWithWeek(`${day}T12:00:00`)}
              </h2>
              <div className="space-y-2">
                {list.map((workout) => {
                  const meta = activityMeta(workout.activity_type);
                  const Icon = meta.icon;
                  return (
                  <Card
                    key={workout.id}
                    className="rise rise-2"
                    onClick={() => setSelected(workout)}
                  >
                    <div className="flex items-center gap-4">
                      <div
                        className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full"
                        style={{
                          background: `color-mix(in srgb, ${meta.color} 16%, transparent)`,
                          color: meta.color,
                        }}
                      >
                        <Icon size={20} />
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="text-[15px] font-semibold">{meta.label}</div>
                        <div className="faint mt-0.5 text-[12px]">
                          {fmtTime(workout.start_at)} · {fmtDuration(workout.duration_minutes)}
                          {workout.distance_m ? ` · ${fmtKm(workout.distance_m)} 公里` : ""}
                        </div>
                      </div>
                      <div className="grid grid-cols-2 gap-x-5 text-right">
                        <div>
                          <div className="num text-[14px] font-semibold">{fmtInt(workout.calories_kcal ?? 0)}</div>
                          <div className="faint text-[10px]">千卡</div>
                        </div>
                        <div>
                          <div className="num text-[14px] font-semibold">
                            {workout.avg_heart_rate_bpm ?? "—"}
                          </div>
                          <div className="faint text-[10px]">平均心率</div>
                        </div>
                      </div>
                    </div>
                  </Card>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      )}

      <Modal open={selected !== null} onClose={() => setSelected(null)} title={selected ? activityMeta(selected.activity_type).label : "运动详情"}>
        {selected ? (
          <div>
            <div className="muted mb-1 text-[13px]">
              {fmtDayWithWeek(selected.start_at)} · {fmtTime(selected.start_at)} – {fmtTime(selected.end_at)}
            </div>
            {activityMeta(selected.activity_type).recognised ? null : (
              <div className="faint mb-4 font-mono text-[11px]">
                原始类型：{selected.activity_type}
              </div>
            )}
            <div className="grid grid-cols-2 gap-4">
              <Stat label="时长" value={fmtDuration(selected.duration_minutes)} />
              <Stat label="距离" value={fmtKm(selected.distance_m)} unit="公里" />
              <Stat label="消耗" value={fmtInt(selected.calories_kcal ?? 0)} unit="千卡" />
              <Stat label="平均配速" value={pace(selected)} unit="/公里" />
              <Stat label="平均心率" value={selected.avg_heart_rate_bpm ?? "—"} unit="bpm" />
              <Stat label="最高心率" value={selected.max_heart_rate_bpm ?? "—"} unit="bpm" />
              <Stat label="步数" value={fmtInt(selected.total_steps ?? 0)} unit="步" />
            </div>
            {selected.details && Object.keys(selected.details).length ? (
              <details className="card-soft mt-5 p-4">
                <summary className="faint cursor-pointer text-[11px] uppercase tracking-wide">
                  全部原始字段（{Object.keys(selected.details).length}）
                </summary>
                <div className="mt-3 grid max-h-72 grid-cols-2 gap-2 overflow-y-auto text-[12px]">
                  {Object.entries(selected.details).map(([key, value]) => (
                    <div key={key} className="flex justify-between gap-3">
                      <span className="faint">{key}</span>
                      <span className="num font-medium">{String(value)}</span>
                    </div>
                  ))}
                </div>
              </details>
            ) : null}
          </div>
        ) : null}
      </Modal>
    </>
  );
}
