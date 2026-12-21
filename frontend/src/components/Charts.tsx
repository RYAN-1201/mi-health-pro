import React, { useId, useMemo, useRef, useState } from "react";
import { SLEEP_STAGE_COLORS, SLEEP_STAGE_LABELS, fmtNum, fmtTime } from "../lib/format";

export type Point = { label: string; value: number | null };

function extent(points: Point[], pad = 0.08): [number, number] {
  const values = points.map((p) => p.value).filter((v): v is number => v !== null);
  if (values.length === 0) return [0, 1];
  let min = Math.min(...values);
  let max = Math.max(...values);
  if (min === max) {
    min -= 1;
    max += 1;
  }
  const span = max - min;
  return [min - span * pad, max + span * pad];
}

function smoothPath(pts: { x: number; y: number }[]): string {
  if (pts.length === 0) return "";
  if (pts.length === 1) return `M ${pts[0].x} ${pts[0].y} L ${pts[0].x} ${pts[0].y}`;
  let d = `M ${pts[0].x} ${pts[0].y}`;
  for (let i = 0; i < pts.length - 1; i += 1) {
    const p0 = pts[i - 1] ?? pts[i];
    const p1 = pts[i];
    const p2 = pts[i + 1];
    const p3 = pts[i + 2] ?? p2;
    const c1x = p1.x + (p2.x - p0.x) / 6;
    const c1y = p1.y + (p2.y - p0.y) / 6;
    const c2x = p2.x - (p3.x - p1.x) / 6;
    const c2y = p2.y - (p3.y - p1.y) / 6;
    d += ` C ${c1x} ${c1y}, ${c2x} ${c2y}, ${p2.x} ${p2.y}`;
  }
  return d;
}

function segments(points: Point[], yOf: (v: number) => number, xOf: (i: number) => number) {
  const runs: { x: number; y: number }[][] = [];
  let current: { x: number; y: number }[] = [];
  points.forEach((point, index) => {
    if (point.value === null) {
      if (current.length) runs.push(current);
      current = [];
      return;
    }
    current.push({ x: xOf(index), y: yOf(point.value) });
  });
  if (current.length) runs.push(current);
  return runs;
}

export function Sparkline({
  points,
  color,
  height = 40,
}: {
  points: Point[];
  color: string;
  height?: number;
}) {
  const valid = points.map((p) => p.value).filter((v): v is number => v !== null);
  if (valid.length < 2) return <div style={{ height }} />;
  const [min, max] = extent(points, 0.16);
  const xOf = (i: number) => (i / Math.max(1, points.length - 1)) * 100;
  const yOf = (v: number) => height - ((v - min) / (max - min)) * height;
  const runs = segments(points, yOf, xOf);
  return (
    <svg
      viewBox={`0 0 100 ${height}`}
      preserveAspectRatio="none"
      className="h-full w-full"
      style={{ height }}
      aria-hidden="true"
    >
      {runs.map((run, index) => (
        <path
          key={index}
          d={smoothPath(run)}
          fill="none"
          stroke={color}
          strokeWidth={2}
          strokeLinecap="round"
          vectorEffect="non-scaling-stroke"
          opacity={0.9}
        />
      ))}
    </svg>
  );
}

export function LineChart({
  points,
  color,
  height = 190,
  unit = "",
  digits = 0,
  showAxis = true,
  formatValue,
}: {
  points: Point[];
  color: string;
  height?: number;
  unit?: string;
  digits?: number;
  showAxis?: boolean;
  formatValue?: (value: number) => string;
}) {
  const gradientId = useId().replace(/:/g, "");
  const wrapper = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<number | null>(null);
  const [min, max] = useMemo(() => extent(points), [points]);
  const xOf = (i: number) => (i / Math.max(1, points.length - 1)) * 100;
  const yOf = (v: number) => 100 - ((v - min) / (max - min)) * 100;
  const runs = useMemo(() => segments(points, yOf, xOf), [points, min, max]);
  const label = (value: number) => (formatValue ? formatValue(value) : fmtNum(value, digits));

  const onMove = (event: React.PointerEvent<HTMLDivElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    const ratio = (event.clientX - rect.left) / rect.width;
    const index = Math.round(ratio * (points.length - 1));
    setHover(Math.max(0, Math.min(points.length - 1, index)));
  };

  const hovered = hover !== null ? points[hover] : null;
  const hoverX = hover !== null ? xOf(hover) : 0;

  return (
    <div className="relative" style={{ height }}>
      <div className={`absolute inset-y-0 left-0 ${showAxis ? "right-10" : "right-0"}`}>
        <div
          ref={wrapper}
          className="relative h-full w-full touch-pan-y"
          onPointerMove={onMove}
          onPointerLeave={() => setHover(null)}
        >
          <svg
            viewBox="0 0 100 100"
            preserveAspectRatio="none"
            className="h-full w-full overflow-visible"
            aria-hidden="true"
          >
            <defs>
              <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={color} stopOpacity="0.28" />
                <stop offset="100%" stopColor={color} stopOpacity="0.02" />
              </linearGradient>
            </defs>
            {[0, 25, 50, 75, 100].map((y) => (
              <line
                key={y}
                x1="0"
                x2="100"
                y1={y}
                y2={y}
                stroke="var(--hairline)"
                strokeWidth={1}
                vectorEffect="non-scaling-stroke"
              />
            ))}
            {runs.map((run, index) => {
              const line = smoothPath(run);
              const area =
                run.length > 1
                  ? `${line} L ${run[run.length - 1].x} 100 L ${run[0].x} 100 Z`
                  : "";
              return (
                <g key={index}>
                  {area ? <path d={area} fill={`url(#${gradientId})`} /> : null}
                  <path
                    d={line}
                    fill="none"
                    stroke={color}
                    strokeWidth={2}
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    vectorEffect="non-scaling-stroke"
                  />
                </g>
              );
            })}
            {hover !== null && hovered && hovered.value !== null ? (
              <>
                <line
                  x1={hoverX}
                  x2={hoverX}
                  y1="0"
                  y2="100"
                  stroke={color}
                  strokeWidth={1}
                  strokeDasharray="3 3"
                  vectorEffect="non-scaling-stroke"
                  opacity={0.6}
                />
                <circle
                  cx={hoverX}
                  cy={yOf(hovered.value!)}
                  r={3}
                  fill={color}
                  stroke="var(--card)"
                  strokeWidth={2}
                  vectorEffect="non-scaling-stroke"
                />
              </>
            ) : null}
          </svg>
        </div>
      </div>

      {showAxis ? (
        <div className="pointer-events-none absolute inset-y-0 right-0 flex w-10 flex-col justify-between py-0 text-right text-[10px] faint">
          <span>{label(max)}</span>
          <span>{label((max + min) / 2)}</span>
          <span>{label(min)}</span>
        </div>
      ) : null}

      {hovered ? (
        <div
          className="pointer-events-none absolute z-10 -translate-x-1/2 rounded-xl border px-2.5 py-1.5 text-[11px] shadow-lg"
          style={{
            left: `${Math.min(88, Math.max(12, hoverX))}%`,
            top: 0,
            background: "var(--card)",
            borderColor: "var(--hairline)",
          }}
        >
          <div className="faint whitespace-nowrap">{hovered.label}</div>
          <div className="font-semibold">
            {hovered.value === null ? "无数据" : `${label(hovered.value)}${unit}`}
          </div>
        </div>
      ) : null}
    </div>
  );
}

export function BarChart({
  points,
  color,
  height = 160,
  unit = "",
  digits = 0,
  showAverage = true,
}: {
  points: Point[];
  color: string;
  height?: number;
  unit?: string;
  digits?: number;
  showAverage?: boolean;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const values = points.map((p) => p.value).filter((v): v is number => v !== null);
  const max = values.length ? Math.max(...values) : 1;
  const average = values.length ? values.reduce((a, b) => a + b, 0) / values.length : null;

  return (
    <div className="relative" style={{ height }}>
      {showAverage && average !== null && max > 0 ? (
        <div
          className="pointer-events-none absolute inset-x-0 border-t border-dashed"
          style={{
            bottom: `${(average / max) * 100}%`,
            borderColor: "var(--hairline)",
          }}
        >
          <span className="faint absolute -top-4 right-0 text-[10px]">均值 {fmtNum(average, digits)}</span>
        </div>
      ) : null}
      <div className="flex h-full items-end gap-[3px]">
        {points.map((point, index) => {
          const ratio = point.value === null ? 0 : Math.max(0.02, point.value / max);
          const active = hover === index;
          return (
            <div
              key={point.label + index}
              className="group relative flex h-full flex-1 items-end"
              onPointerEnter={() => setHover(index)}
              onPointerLeave={() => setHover(null)}
            >
              <div
                className="w-full rounded-t-[5px] transition-opacity"
                style={{
                  height: `${ratio * 100}%`,
                  background: point.value === null ? "var(--ring-track)" : color,
                  opacity: point.value === null ? 0.5 : active ? 1 : 0.82,
                  minHeight: point.value === null ? 2 : 3,
                }}
              />
              {active ? (
                <div
                  className="pointer-events-none absolute bottom-full left-1/2 z-10 mb-2 -translate-x-1/2 whitespace-nowrap rounded-lg border px-2 py-1 text-[11px] shadow-lg"
                  style={{ background: "var(--card)", borderColor: "var(--hairline)" }}
                >
                  <div className="faint">{point.label}</div>
                  <div className="font-semibold">
                    {point.value === null ? "无数据" : `${fmtNum(point.value, digits)}${unit}`}
                  </div>
                </div>
              ) : null}
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function Rings({
  rings,
  size = 168,
}: {
  rings: { steps: number; active_kcal: number; active_minutes: number };
  size?: number;
}) {
  const shells = [
    { value: rings.steps, color: "#FF3B30", radius: 64, width: 13 },
    { value: rings.active_kcal, color: "#34C759", radius: 47, width: 13 },
    { value: rings.active_minutes, color: "#0A84FF", radius: 30, width: 13 },
  ];
  const center = size / 2;
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-label="活动圆环">
      <g transform={`rotate(-90 ${center} ${center})`}>
        {shells.map((shell) => {
          const circumference = 2 * Math.PI * shell.radius;
          const progress = Math.min(1, Math.max(0, shell.value));
          return (
            <g key={shell.color}>
              <circle
                cx={center}
                cy={center}
                r={shell.radius}
                fill="none"
                stroke="var(--ring-track)"
                strokeWidth={shell.width}
              />
              <circle
                cx={center}
                cy={center}
                r={shell.radius}
                fill="none"
                stroke={shell.color}
                strokeWidth={shell.width}
                strokeLinecap="round"
                strokeDasharray={`${circumference * progress} ${circumference}`}
                style={{ transition: "stroke-dasharray 600ms cubic-bezier(0.32,0.72,0,1)" }}
              />
            </g>
          );
        })}
      </g>
    </svg>
  );
}

export function SleepStages({
  stages,
  height = 14,
  showLegend = false,
}: {
  stages: { stage: string; minutes: number }[];
  height?: number;
  showLegend?: boolean;
}) {
  const total = stages.reduce((sum, stage) => sum + stage.minutes, 0);
  if (!total) {
    return <div className="rounded-pill" style={{ height, background: "var(--ring-track)" }} />;
  }
  return (
    <div>
      <div className="flex overflow-hidden rounded-pill" style={{ height, background: "var(--ring-track)" }}>
        {stages.map((stage) => (
          <div
            key={stage.stage}
            title={`${SLEEP_STAGE_LABELS[stage.stage] ?? stage.stage} ${stage.minutes} 分钟`}
            style={{
              width: `${(stage.minutes / total) * 100}%`,
              background: SLEEP_STAGE_COLORS[stage.stage] ?? "#8E8E93",
            }}
          />
        ))}
      </div>
      {showLegend ? (
        <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1.5">
          {stages.map((stage) => (
            <div key={stage.stage} className="flex items-center gap-1.5 text-[12px]">
              <span
                className="h-2 w-2 rounded-full"
                style={{ background: SLEEP_STAGE_COLORS[stage.stage] ?? "#8E8E93" }}
              />
              <span className="muted">{SLEEP_STAGE_LABELS[stage.stage] ?? stage.stage}</span>
              <span className="num font-medium">{stage.minutes} 分</span>
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}

const HYPNO_LANES = ["awake", "rem", "light", "deep"] as const;
const HYPNO_LABEL_W = 60;
const HYPNO_GAP = 12;

export function Hypnogram({
  segments,
  laneHeight = 24,
}: {
  segments: { start_at: string; end_at: string; stage: string }[];
  laneHeight?: number;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const parsed = segments
    .map((seg) => ({ ...seg, start: Date.parse(seg.start_at), end: Date.parse(seg.end_at) }))
    .filter((seg) => Number.isFinite(seg.start) && Number.isFinite(seg.end) && seg.end > seg.start)
    .sort((a, b) => a.start - b.start);
  if (!parsed.length) return null;
  const first = parsed[0].start;
  const last = Math.max(...parsed.map((seg) => seg.end));
  const span = last - first;
  const lanes: string[] = parsed.some((seg) => seg.stage === "unknown") ? [...HYPNO_LANES, "unknown"] : [...HYPNO_LANES];
  const laneOf = (stage: string) => Math.max(0, lanes.indexOf(stage));
  const centerOf = (stage: string) => laneOf(stage) * laneHeight + laneHeight / 2;
  const xOf = (t: number) => ((t - first) / span) * 100;
  const height = laneHeight * lanes.length;
  const barH = laneHeight - 8;

  // Step connectors: a thin vertical line wherever the stage changes, so the night reads as one curve.
  const connectors = parsed.slice(1).flatMap((seg, i) => {
    const prev = parsed[i];
    if (prev.stage === seg.stage) return [];
    return [{ x: xOf(seg.start), y1: centerOf(prev.stage), y2: centerOf(seg.stage) }];
  });

  const ticks = [0, 0.25, 0.5, 0.75, 1].map((ratio) => new Date(first + span * ratio).toISOString());
  const hovered = hover !== null ? parsed[hover] : null;

  return (
    <div>
      <div className="flex" style={{ gap: HYPNO_GAP }}>
        <div className="flex shrink-0 flex-col" style={{ width: HYPNO_LABEL_W }}>
          {lanes.map((lane) => (
            <div
              key={lane}
              className="faint flex items-center gap-1.5 whitespace-nowrap text-[11px]"
              style={{ height: laneHeight }}
            >
              <span
                className="h-1.5 w-1.5 shrink-0 rounded-full"
                style={{ background: SLEEP_STAGE_COLORS[lane] ?? "#8E8E93" }}
              />
              {SLEEP_STAGE_LABELS[lane] ?? lane}
            </div>
          ))}
        </div>
        <div className="relative flex-1" style={{ height }} onPointerLeave={() => setHover(null)}>
          {lanes.map((lane, index) => (
            <div
              key={lane}
              className="absolute inset-x-0 border-t hairline"
              style={{ top: index * laneHeight + laneHeight / 2 }}
            />
          ))}
          <svg
            viewBox={`0 0 100 ${height}`}
            preserveAspectRatio="none"
            className="pointer-events-none absolute inset-0 h-full w-full"
            aria-hidden="true"
          >
            {connectors.map((line, index) => (
              <line
                key={index}
                x1={line.x}
                x2={line.x}
                y1={line.y1}
                y2={line.y2}
                stroke="var(--text-3)"
                strokeWidth={1}
                strokeOpacity={0.6}
                vectorEffect="non-scaling-stroke"
              />
            ))}
          </svg>
          {parsed.map((seg, index) => {
            const active = hover === index;
            const color = SLEEP_STAGE_COLORS[seg.stage] ?? "#8E8E93";
            return (
              <div
                key={seg.start_at}
                aria-label={`${SLEEP_STAGE_LABELS[seg.stage] ?? seg.stage} ${fmtTime(seg.start_at)}–${fmtTime(seg.end_at)}`}
                className="absolute rounded-[3px] transition-opacity"
                onPointerEnter={() => setHover(index)}
                style={{
                  left: `${xOf(seg.start)}%`,
                  width: `max(2px, ${((seg.end - seg.start) / span) * 100}%)`,
                  top: laneOf(seg.stage) * laneHeight + (laneHeight - barH) / 2,
                  height: barH,
                  background: color,
                  opacity: hover === null || active ? 1 : 0.5,
                }}
              />
            );
          })}
          {hovered ? (
            <div
              className="pointer-events-none absolute z-10 -translate-x-1/2 whitespace-nowrap rounded-lg border px-2 py-1 text-[11px] shadow-lg"
              style={{
                left: `${Math.min(85, Math.max(15, xOf((hovered.start + hovered.end) / 2)))}%`,
                bottom: "calc(100% + 6px)",
                background: "var(--card)",
                borderColor: "var(--hairline)",
              }}
            >
              <span className="font-semibold">{SLEEP_STAGE_LABELS[hovered.stage] ?? hovered.stage}</span>
              <span className="faint num ml-1.5">
                {fmtTime(hovered.start_at)}–{fmtTime(hovered.end_at)} ·{" "}
                {Math.round((hovered.end - hovered.start) / 60000)} 分钟
              </span>
            </div>
          ) : null}
        </div>
      </div>
      <div
        className="faint num mt-2 flex justify-between text-[10px]"
        style={{ marginLeft: HYPNO_LABEL_W + HYPNO_GAP }}
      >
        {ticks.map((tick) => (
          <span key={tick}>{fmtTime(tick)}</span>
        ))}
      </div>
    </div>
  );
}

export type MinuteRow = {
  ts: string;
  steps: number | null;
  distance_m: number | null;
  calories_kcal: number | null;
};

type MinuteBin = { steps: number | null; distance: number | null; kcal: number | null; rows: number };

function clockLabel(minute: number): string {
  return `${String(Math.floor(minute / 60)).padStart(2, "0")}:${String(minute % 60).padStart(2, "0")}`;
}

/** Steps across one local day. Minute rows are binned for legibility; bins without any row are gaps, not zero. */
export function DaySteps({
  date,
  minutes,
  binMinutes = 15,
  color = "#FF3B30",
  height = 132,
}: {
  date: string;
  minutes: MinuteRow[];
  binMinutes?: number;
  color?: string;
  height?: number;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const bins = useMemo(() => {
    const count = Math.ceil(1440 / binMinutes);
    const out: MinuteBin[] = Array.from({ length: count }, () => ({ steps: null, distance: null, kcal: null, rows: 0 }));
    const dayStart = new Date(`${date}T00:00:00`).getTime();
    const add = (prev: number | null, value: number | null | undefined) =>
      value === null || value === undefined || Number.isNaN(value) ? prev : (prev ?? 0) + value;
    for (const row of minutes) {
      const t = Date.parse(row.ts);
      if (!Number.isFinite(t)) continue;
      const index = Math.floor((t - dayStart) / (binMinutes * 60000));
      if (index < 0 || index >= count) continue;
      const bin = out[index];
      bin.rows += 1;
      bin.steps = add(bin.steps, row.steps);
      bin.distance = add(bin.distance, row.distance_m);
      bin.kcal = add(bin.kcal, row.calories_kcal);
    }
    return out;
  }, [date, minutes, binMinutes]);

  const max = Math.max(1, ...bins.map((bin) => bin.steps ?? 0));
  const hovered = hover !== null ? bins[hover] : null;
  const hoverX = hover !== null ? ((hover + 0.5) / bins.length) * 100 : 0;

  return (
    <div>
      <div className="relative" style={{ height }} onPointerLeave={() => setHover(null)}>
        {[0, 0.5, 1].map((ratio) => (
          <div
            key={ratio}
            className="pointer-events-none absolute inset-x-0 border-t hairline"
            style={{ bottom: `${ratio * 100}%` }}
          />
        ))}
        <div className="relative flex h-full items-end gap-px">
          {bins.map((bin, index) => {
            const active = hover === index;
            const ratio = bin.steps ? Math.max(0.025, bin.steps / max) : 0;
            return (
              <div key={index} className="flex h-full flex-1 items-end" onPointerEnter={() => setHover(index)}>
                {bin.rows > 0 ? (
                  <div
                    className="w-full rounded-t-[2px]"
                    style={{
                      height: bin.steps ? `${ratio * 100}%` : 2,
                      background: bin.steps ? color : "var(--ring-track)",
                      opacity: hover === null || active ? 0.9 : 0.4,
                    }}
                  />
                ) : null}
              </div>
            );
          })}
        </div>
        {hovered && hover !== null ? (
          <div
            className="pointer-events-none absolute bottom-full z-10 mb-2 -translate-x-1/2 whitespace-nowrap rounded-lg border px-2 py-1 text-[11px] shadow-lg"
            style={{
              left: `${Math.min(90, Math.max(10, hoverX))}%`,
              background: "var(--card)",
              borderColor: "var(--hairline)",
            }}
          >
            <div className="faint num">
              {clockLabel(hover * binMinutes)}–{clockLabel(Math.min(1440, (hover + 1) * binMinutes))}
            </div>
            {hovered.rows === 0 ? (
              <div className="font-semibold">无数据</div>
            ) : (
              <>
                <div className="font-semibold">
                  {hovered.steps === null ? "步数 —" : `${fmtNum(hovered.steps, 0)} 步`}
                </div>
                {hovered.distance !== null || hovered.kcal !== null ? (
                  <div className="faint num">
                    {[
                      hovered.distance !== null ? `${fmtNum(hovered.distance, 0)} 米` : null,
                      hovered.kcal !== null ? `${fmtNum(hovered.kcal, 1)} 千卡` : null,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </div>
                ) : null}
              </>
            )}
          </div>
        ) : null}
      </div>
      <div className="faint num mt-2 flex justify-between text-[10px]">
        {[0, 6, 12, 18, 24].map((hour) => (
          <span key={hour}>{String(hour).padStart(2, "0")}:00</span>
        ))}
      </div>
    </div>
  );
}

export function LevelBar({ level, score }: { level: string | null; score: number | null }) {
  const value = score ?? 0;
  const color = level === "high" ? "#FF3B30" : level === "medium" ? "#FF9500" : "#34C759";
  return (
    <div>
      <div className="relative h-2 overflow-hidden rounded-pill" style={{ background: "var(--ring-track)" }}>
        <div
          className="h-full rounded-pill transition-[width] duration-500"
          style={{ width: `${Math.min(100, value)}%`, background: color }}
        />
      </div>
      <div className="faint mt-1.5 flex justify-between text-[10px]">
        <span>放松</span>
        <span>中度</span>
        <span>高压</span>
      </div>
    </div>
  );
}
