import { useState } from "react";
import { api } from "../lib/api";
import { useApi } from "../lib/useApi";
import { useApp } from "../lib/context";
import { Card, Empty, Segmented, Spinner, Stat } from "../components/ui";
import { LineChart } from "../components/Charts";
import { Freshness } from "../components/Freshness";
import { PageHeader } from "../components/AppShell";
import { fmtDay, fmtNum, fmtTime, isoDay } from "../lib/format";
import { IconScale } from "../components/Icons";

type Metric = "weight_kg" | "bmi" | "body_fat_pct";

const METRICS: { value: Metric; label: string; unit: string; color: string; digits: number }[] = [
  { value: "weight_kg", label: "体重", unit: " kg", color: "#0A84FF", digits: 1 },
  { value: "bmi", label: "BMI", unit: "", color: "#5E5CE6", digits: 1 },
  { value: "body_fat_pct", label: "体脂率", unit: "%", color: "#FF9500", digits: 1 },
];

export default function BodyPage() {
  const { refreshKey } = useApp();
  const [metric, setMetric] = useState<Metric>("weight_kg");
  const [range, setRange] = useState<"90d" | "365d">("90d");
  const days = range === "90d" ? 89 : 364;
  const start = isoDay(-days);
  const end = isoDay();

  const body = useApi(() => api.body(start, end), [start, end, refreshKey]);
  const trend = useApi(() => api.trends(metric, start, end, "day"), [metric, start, end, refreshKey]);

  const latest = body.data?.latest ?? null;
  const measurements = body.data?.measurements ?? [];
  const active = METRICS.find((item) => item.value === metric)!;
  const points = (trend.data?.points ?? []).map((point) => ({
    label: fmtDay(point.bucket),
    value: point.value,
  }));

  return (
    <>
      <PageHeader
        title="身体"
        subtitle={<Freshness meta={body.meta} />}
        action={
          <Segmented
            options={[
              { value: "90d", label: "90 天" },
              { value: "365d", label: "1 年" },
            ]}
            value={range}
            onChange={setRange}
          />
        }
      />

      <Card className="rise rise-1 mt-5">
        <div className="grid grid-cols-2 gap-5 sm:grid-cols-4">
          <div>
            <div className="label">体重</div>
            <div className="num mt-1 text-[30px] font-semibold leading-none">
              {fmtNum(latest?.weight_kg, 2)}
            </div>
            <div className="faint text-[11px]">kg</div>
          </div>
          <div>
            <div className="label">BMI</div>
            <div className="num mt-1 text-[30px] font-semibold leading-none">{fmtNum(latest?.bmi, 1)}</div>
            <div className="faint text-[11px]">指数</div>
          </div>
          <div>
            <div className="label">体脂率</div>
            <div className="num mt-1 text-[30px] font-semibold leading-none">
              {fmtNum(latest?.body_fat_pct, 1)}
            </div>
            <div className="faint text-[11px]">%</div>
          </div>
          <div>
            <div className="label">肌肉量</div>
            <div className="num mt-1 text-[30px] font-semibold leading-none">
              {fmtNum(latest?.muscle_mass_kg, 1)}
            </div>
            <div className="faint text-[11px]">kg</div>
          </div>
        </div>
        <div className="faint mt-5 text-[11px]">
          {latest ? `最近测量 ${fmtDay(latest.local_date)} ${fmtTime(latest.ts)}` : "暂无测量记录"}
        </div>
      </Card>

      <Card className="rise rise-2 mt-4">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <h3 className="text-[15px] font-semibold">{active.label}趋势</h3>
          <Segmented
            options={METRICS.map((item) => ({ value: item.value, label: item.label }))}
            value={metric}
            onChange={(value) => setMetric(value)}
          />
        </div>
        {trend.loading && !trend.data ? (
          <div className="flex h-48 items-center justify-center">
            <Spinner />
          </div>
        ) : points.some((point) => point.value !== null) ? (
          <LineChart
            points={points}
            color={active.color}
            height={220}
            unit={active.unit}
            digits={active.digits}
          />
        ) : (
          <Empty
            icon={<IconScale size={26} />}
            title={`没有${active.label}数据`}
            note="体成分数据来自小米体脂秤或支持体成分的设备。"
          />
        )}
      </Card>

      <div className="mt-4 grid gap-4 sm:grid-cols-2">
        <Card className="rise rise-3">
          <h3 className="mb-3 text-[15px] font-semibold">其他指标</h3>
          <div className="grid grid-cols-2 gap-4">
            <Stat label="水分" value={fmtNum(latest?.water_pct, 1)} unit="%" />
            <Stat label="骨量" value={fmtNum(latest?.bone_mass_kg, 1)} unit="kg" />
            <Stat label="内脏脂肪" value={latest?.visceral_fat_score ?? "—"} unit="级" />
            <Stat label="基础代谢" value={latest?.basal_metabolism_kcal ?? "—"} unit="kcal" />
            <Stat label="代谢年龄" value={latest?.metabolic_age ?? "—"} unit="岁" />
          </div>
        </Card>

        <Card className="rise rise-4 p-0">
          <div className="p-5 pb-2">
            <h3 className="text-[15px] font-semibold">测量记录</h3>
          </div>
          {measurements.length === 0 ? (
            <Empty title="暂无记录" />
          ) : (
            <ul className="max-h-[280px] overflow-auto">
              {[...measurements].reverse().map((row, index) => (
                <li
                  key={row.id}
                  className={`flex items-center justify-between px-5 py-3 ${index ? "border-t hairline" : ""}`}
                >
                  <span className="muted text-[12px]">
                    {fmtDay(row.local_date)} {fmtTime(row.ts)}
                  </span>
                  <span className="num text-[13px] font-semibold">
                    {fmtNum(row.weight_kg, 2)} kg
                    {row.body_fat_pct ? <span className="faint font-normal"> · {fmtNum(row.body_fat_pct, 1)}%</span> : null}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </>
  );
}
