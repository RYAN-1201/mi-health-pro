import { useMemo, useState } from "react";
import { api, type Workout, type WorkoutDetail, type WorkoutTrackPoint } from "../lib/api";
import { useApi } from "../lib/useApi";
import { fmtNum } from "../lib/format";
import { Spinner } from "./ui";

/*
 * Per-second workout detail: heart rate over time, GPS route and, when the
 * track carries them, elevation and speed. Everything is drawn from the
 * /workouts/{id}/detail payload as-is; pauses (time gaps between consecutive
 * points) break the lines instead of being bridged.
 */

type SeriesPoint = { t: number; v: number | null };
type Band = { from: number; to: number; color: string; label: string };

const HR_COLOR = "#FF3B30";
const ROUTE_COLOR = "#0A84FF";
const ELEVATION_COLOR = "#34C759";
const SPEED_COLOR = "#FF9F0A";

/** Keep roughly <= 720 points per series: full resolution for short workouts, coarser for long ones. */
export function detailEvery(durationMinutes: number | null | undefined): number {
  const seconds = Math.max(0, (durationMinutes ?? 0) * 60);
  return Math.max(1, Math.ceil(seconds / 720));
}

function elapsedLabel(ms: number): string {
  const total = Math.max(0, Math.round(ms / 1000));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}` : `${m}:${String(s).padStart(2, "0")}`;
}

/**
 * Gap threshold for a time-ordered series: a step longer than this is a pause.
 * At least 10 s, 2.5 requested buckets, and 3x the median step (so sparser GPS fixes don't shatter the line).
 */
function gapFor(times: number[], every: number): number {
  const steps: number[] = [];
  for (let i = 1; i < times.length; i += 1) steps.push(times[i] - times[i - 1]);
  steps.sort((a, b) => a - b);
  const median = steps.length ? steps[steps.length >> 1] : 0;
  return Math.max(10_000, every * 2500, median * 3);
}

/** Split into runs of consecutive valid points; a null value or a time gap > gapMs ends a run. */
function runsOf(points: SeriesPoint[], gapMs: number): { t: number; v: number }[][] {
  const runs: { t: number; v: number }[][] = [];
  let current: { t: number; v: number }[] = [];
  let prevT: number | null = null;
  for (const point of points) {
    const broken = point.v === null || (prevT !== null && point.t - prevT > gapMs);
    if (broken && current.length) {
      runs.push(current);
      current = [];
    }
    if (point.v !== null) current.push({ t: point.t, v: point.v });
    prevT = point.t;
  }
  if (current.length) runs.push(current);
  return runs;
}

function SeriesChart({
  points,
  start,
  end,
  gapMs,
  color,
  unit,
  digits = 0,
  height = 120,
  bands = [],
}: {
  points: SeriesPoint[];
  start: number;
  end: number;
  gapMs: number;
  color: string;
  unit: string;
  digits?: number;
  height?: number;
  bands?: Band[];
}) {
  const [hover, setHover] = useState<number | null>(null);
  const valid = points.filter((p): p is { t: number; v: number } => p.v !== null && Number.isFinite(p.v));
  const span = end - start;
  if (valid.length < 2 || !(span > 0)) return null;

  let min = Math.min(...valid.map((p) => p.v));
  let max = Math.max(...valid.map((p) => p.v));
  if (min === max) {
    min -= 1;
    max += 1;
  }
  const pad = (max - min) * 0.1;
  min -= pad;
  max += pad;
  const xOf = (t: number) => ((t - start) / span) * 100;
  const yOf = (v: number) => 100 - ((v - min) / (max - min)) * 100;
  const runs = runsOf(points, gapMs);
  const hovered = hover !== null ? valid[hover] : null;

  const onMove = (event: React.PointerEvent<HTMLDivElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    const t = start + ((event.clientX - rect.left) / rect.width) * span;
    // nearest valid point (valid is time-ordered)
    let lo = 0;
    let hi = valid.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (valid[mid].t < t) lo = mid + 1;
      else hi = mid;
    }
    const best = lo > 0 && t - valid[lo - 1].t < valid[lo].t - t ? lo - 1 : lo;
    setHover(best);
  };

  return (
    <div>
      <div className="relative flex" style={{ height }}>
        <div className="relative flex-1 touch-pan-y" onPointerMove={onMove} onPointerLeave={() => setHover(null)}>
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="h-full w-full overflow-visible" aria-hidden="true">
            {bands.map((band) => {
              const top = yOf(Math.min(max, band.to));
              const bottom = yOf(Math.max(min, band.from));
              if (bottom <= top) return null;
              return <rect key={band.label} x={0} width={100} y={top} height={bottom - top} fill={band.color} opacity={0.08} />;
            })}
            {[0, 50, 100].map((y) => (
              <line key={y} x1={0} x2={100} y1={y} y2={y} stroke="var(--hairline)" strokeWidth={1} vectorEffect="non-scaling-stroke" />
            ))}
            {runs.map((run, index) =>
              run.length === 1 ? (
                <line
                  key={index}
                  x1={xOf(run[0].t)}
                  x2={xOf(run[0].t)}
                  y1={yOf(run[0].v)}
                  y2={yOf(run[0].v)}
                  stroke={color}
                  strokeWidth={3}
                  strokeLinecap="round"
                  vectorEffect="non-scaling-stroke"
                />
              ) : (
                <polyline
                  key={index}
                  points={run.map((p) => `${xOf(p.t)},${yOf(p.v)}`).join(" ")}
                  fill="none"
                  stroke={color}
                  strokeWidth={1.75}
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  vectorEffect="non-scaling-stroke"
                />
              )
            )}
            {hovered ? (
              <line
                x1={xOf(hovered.t)}
                x2={xOf(hovered.t)}
                y1={0}
                y2={100}
                stroke={color}
                strokeWidth={1}
                strokeDasharray="3 3"
                opacity={0.6}
                vectorEffect="non-scaling-stroke"
              />
            ) : null}
          </svg>
          {hovered ? (
            <>
              <span
                className="pointer-events-none absolute h-2 w-2 -translate-x-1/2 -translate-y-1/2 rounded-full"
                style={{
                  left: `${xOf(hovered.t)}%`,
                  top: `${yOf(hovered.v)}%`,
                  background: color,
                  boxShadow: "0 0 0 2px var(--card)",
                }}
              />
              <div
                className="pointer-events-none absolute bottom-full z-10 mb-1 -translate-x-1/2 whitespace-nowrap rounded-lg border px-2 py-1 text-[11px] shadow-lg"
                style={{
                  left: `${Math.min(88, Math.max(12, xOf(hovered.t)))}%`,
                  background: "var(--card)",
                  borderColor: "var(--hairline)",
                }}
              >
                <span className="faint num">{elapsedLabel(hovered.t - start)}</span>
                <span className="num ml-1.5 font-semibold">
                  {fmtNum(hovered.v, digits)} {unit}
                </span>
              </div>
            </>
          ) : null}
        </div>
        <div className="faint num pointer-events-none flex w-10 shrink-0 flex-col justify-between text-right text-[10px]">
          <span>{fmtNum(max, digits)}</span>
          <span>{fmtNum((max + min) / 2, digits)}</span>
          <span>{fmtNum(min, digits)}</span>
        </div>
      </div>
      <div className="faint num mt-1.5 flex justify-between pr-10 text-[10px]">
        <span>0:00</span>
        <span>{elapsedLabel(span / 2)}</span>
        <span>{elapsedLabel(span)}</span>
      </div>
    </div>
  );
}

const METERS_PER_DEG_LAT = 111_320;

function RouteMap({ track, gapMs }: { track: (WorkoutTrackPoint & { t: number })[]; gapMs: number }) {
  const geometry = useMemo(() => {
    const pts = track.filter(
      (p) => Number.isFinite(p.lat) && Number.isFinite(p.lon) && Math.abs(p.lat) <= 90 && Math.abs(p.lon) <= 180 && !(p.lat === 0 && p.lon === 0)
    );
    if (pts.length < 2) return null;
    const lat0 = (Math.min(...pts.map((p) => p.lat)) + Math.max(...pts.map((p) => p.lat))) / 2;
    const k = Math.cos((lat0 * Math.PI) / 180); // shrink longitude so 1 unit east == 1 unit north
    // projected units are metres (equirectangular around lat0); y grows downward, so north is up
    const proj = pts.map((p) => ({ t: p.t, x: p.lon * k * METERS_PER_DEG_LAT, y: -p.lat * METERS_PER_DEG_LAT }));
    const xs = proj.map((p) => p.x);
    const ys = proj.map((p) => p.y);
    const minX = Math.min(...xs);
    const maxX = Math.max(...xs);
    const minY = Math.min(...ys);
    const maxY = Math.max(...ys);
    const w = Math.max(maxX - minX, 1);
    const h = Math.max(maxY - minY, 1);
    const pad = Math.max(w, h) * 0.08;
    const runs = runsOf(
      proj.map((p, i) => ({ t: p.t, v: i })),
      gapMs
    ).map((run) => run.map((r) => proj[r.v]));
    return { proj, runs, minX: minX - pad, minY: minY - pad, w: w + pad * 2, h: h + pad * 2, extentW: w, extentH: h };
  }, [track, gapMs]);

  if (!geometry) return null;
  const { proj, runs, minX, minY, w, h, extentW, extentH } = geometry;
  const first = proj[0];
  const last = proj[proj.length - 1];
  const dot = Math.max(w, h) * 0.018;
  const size = (m: number) => (m >= 1000 ? `${fmtNum(m / 1000, 1)} 公里` : `${Math.round(m)} 米`);

  return (
    <div>
      <div className="card-soft overflow-hidden p-3">
        <svg
          viewBox={`${minX} ${minY} ${w} ${h}`}
          preserveAspectRatio="xMidYMid meet"
          className="block h-[220px] w-full"
          role="img"
          aria-label="运动轨迹"
        >
          {runs.map((run, index) => (
            <polyline
              key={`halo${index}`}
              points={run.map((p) => `${p.x},${p.y}`).join(" ")}
              fill="none"
              stroke="var(--card)"
              strokeWidth={6}
              strokeLinejoin="round"
              strokeLinecap="round"
              vectorEffect="non-scaling-stroke"
            />
          ))}
          {runs.map((run, index) => (
            <polyline
              key={index}
              points={run.map((p) => `${p.x},${p.y}`).join(" ")}
              fill="none"
              stroke={ROUTE_COLOR}
              strokeWidth={2.5}
              strokeLinejoin="round"
              strokeLinecap="round"
              vectorEffect="non-scaling-stroke"
            />
          ))}
          {/* start is a larger ring and end a smaller dot, so both stay visible on loop routes */}
          <circle cx={first.x} cy={first.y} r={dot * 1.6} fill="var(--card)" stroke="#34C759" strokeWidth={3} vectorEffect="non-scaling-stroke" />
          <circle cx={last.x} cy={last.y} r={dot * 0.8} fill="#FF3B30" stroke="var(--card)" strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
        </svg>
      </div>
      <div className="faint mt-1.5 flex items-center gap-3 text-[11px]">
        <span className="flex items-center gap-1">
          <span className="h-2.5 w-2.5 rounded-full border-2" style={{ borderColor: "#34C759" }} />起点
        </span>
        <span className="flex items-center gap-1">
          <span className="h-2 w-2 rounded-full" style={{ background: "#FF3B30" }} />终点
        </span>
        <span className="num ml-auto">
          范围约 {size(extentW)} × {size(extentH)} · 上为北
        </span>
      </div>
    </div>
  );
}

function hrBands(details: Record<string, unknown> | null): Band[] {
  const keys = ["one", "two", "three", "four", "five"];
  const colors = ["#8E8E93", "#0A84FF", "#34C759", "#FF9F0A", "#FF3B30"];
  const labels = ["热身", "燃脂", "有氧", "无氧", "极限"];
  const limits = keys.map((k) => details?.[`lower_limit_heartrate_zone_${k}`]);
  if (!limits.every((v): v is number => typeof v === "number" && v > 0)) return [];
  if (limits.some((v, i) => i > 0 && v <= limits[i - 1])) return [];
  return limits.map((from, i) => ({
    from,
    to: i < 4 ? limits[i + 1] : Number.POSITIVE_INFINITY,
    color: colors[i],
    label: labels[i],
  }));
}

function statusNote(detail: WorkoutDetail): string | null {
  if (detail.samples.length) return null;
  const record = detail.files.find((f) => f.file_type === "record");
  if (record?.status === "ok" && !record.parsed) return "该运动类型的逐秒数据暂未解析";
  if (record?.status === "error") return "明细数据下载失败";
  return "明细数据会在下次同步后下载";
}

function Block({ title, note, children }: { title: string; note?: string; children: React.ReactNode }) {
  return (
    <section className="mt-5">
      <div className="mb-2 flex items-baseline justify-between gap-3">
        <h4 className="text-[13px] font-semibold">{title}</h4>
        {note ? <span className="faint num text-[11px]">{note}</span> : null}
      </div>
      {children}
    </section>
  );
}

export function WorkoutDetailView({ detail, details }: { detail: WorkoutDetail; details: Record<string, unknown> | null }) {
  const every = Math.max(1, detail.every_seconds || 1);

  const samples = useMemo(
    () =>
      detail.samples
        .map((s) => ({ ...s, t: Date.parse(s.ts) }))
        .filter((s) => Number.isFinite(s.t))
        .sort((a, b) => a.t - b.t),
    [detail.samples]
  );
  const track = useMemo(
    () =>
      detail.track
        .map((p) => ({ ...p, t: Date.parse(p.ts) }))
        .filter((p) => Number.isFinite(p.t))
        .sort((a, b) => a.t - b.t),
    [detail.track]
  );

  const sampleGap = gapFor(samples.map((s) => s.t), every);
  const trackGap = gapFor(track.map((p) => p.t), every);
  const times = [...samples.map((s) => s.t), ...track.map((p) => p.t)];
  const start = times.length ? Math.min(...times) : 0;
  const end = times.length ? Math.max(...times) : 0;

  const hr = samples.map((s) => ({ t: s.t, v: typeof s.heart_rate === "number" && s.heart_rate > 0 ? s.heart_rate : null }));
  const altitude = track.map((p) => ({ t: p.t, v: typeof p.altitude_m === "number" ? p.altitude_m : null }));
  const speed = track.map((p) => ({ t: p.t, v: typeof p.speed_mps === "number" && p.speed_mps >= 0 ? p.speed_mps * 3.6 : null }));
  const count = (series: SeriesPoint[]) => series.filter((p) => p.v !== null).length;
  const altValues = altitude.flatMap((p) => (p.v === null ? [] : [p.v]));
  const hasAltitude = altValues.length >= 2 && Math.max(...altValues) - Math.min(...altValues) >= 1;

  const note = statusNote(detail);
  const { heart_rate_avg: avg, heart_rate_max: max, heart_rate_min: min } = detail.summary;
  const hrNote = [avg ? `平均 ${Math.round(avg)}` : null, min ? `最低 ${min}` : null, max ? `最高 ${max}` : null]
    .filter(Boolean)
    .join(" · ");
  const sampling = every > 1 ? `每 ${every} 秒取一点` : "逐秒";
  const bands = hrBands(details);

  return (
    <div>
      {count(hr) >= 2 ? (
        <Block title="心率" note={hrNote ? `${hrNote} bpm` : undefined}>
          <SeriesChart points={hr} start={start} end={end} gapMs={sampleGap} color={HR_COLOR} unit="bpm" bands={bands} />
          <div className="faint mt-1 text-[10px]">{sampling} · 断开处为暂停或无读数{bands.length ? " · 底色为心率区间" : ""}</div>
        </Block>
      ) : null}
      {track.length >= 2 ? (
        <Block title="路线">
          <RouteMap track={track} gapMs={trackGap} />
        </Block>
      ) : null}
      {hasAltitude ? (
        <Block title="海拔">
          <SeriesChart points={altitude} start={start} end={end} gapMs={trackGap} color={ELEVATION_COLOR} unit="米" height={90} />
        </Block>
      ) : null}
      {count(speed) >= 2 ? (
        <Block title="速度">
          <SeriesChart points={speed} start={start} end={end} gapMs={trackGap} color={SPEED_COLOR} unit="km/h" digits={1} height={90} />
        </Block>
      ) : null}
      {note ? <p className="faint mt-4 text-[12px]">{note}</p> : null}
    </div>
  );
}

export function WorkoutTimeline({ workout }: { workout: Workout }) {
  const every = detailEvery(workout.duration_minutes);
  const detail = useApi(() => api.workoutDetail(workout.id, every), [workout.id, every]);
  if (detail.loading && !detail.data) {
    return (
      <div className="mt-5 flex h-16 items-center justify-center">
        <Spinner />
      </div>
    );
  }
  if (!detail.data) {
    return <p className="faint mt-4 text-[12px]">暂时无法读取运动明细</p>;
  }
  return <WorkoutDetailView detail={detail.data} details={workout.details} />;
}
