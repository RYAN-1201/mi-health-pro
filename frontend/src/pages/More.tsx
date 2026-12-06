import { Link } from "react-router-dom";
import { Card, SectionTitle } from "../components/ui";
import { PageHeader } from "../components/AppShell";
import { IconBrain, IconCalendar, IconChevron, IconDrop, IconInfo, IconScale, IconSettings, IconSync } from "../components/Icons";

const ITEMS = [
  { to: "/spo2", label: "血氧", note: "历史趋势与最近测量", icon: <IconDrop size={20} />, color: "#32ADE6" },
  { to: "/stress", label: "压力", note: "压力变化与分布", icon: <IconBrain size={20} />, color: "#AF52DE" },
  { to: "/body", label: "身体", note: "体重、BMI、体脂率", icon: <IconScale size={20} />, color: "#0A84FF" },
  { to: "/calendar", label: "日历", note: "按日期查看健康数据", icon: <IconCalendar size={20} />, color: "#FF9F0A" },
  { to: "/sync", label: "同步中心", note: "进度、失败任务、手动同步", icon: <IconSync size={20} />, color: "#34C759" },
  { to: "/diagnostics", label: "数据诊断", note: "字段覆盖与解析健康度", icon: <IconInfo size={20} />, color: "#5E5CE6" },
  { to: "/settings", label: "设置", note: "账号、同步频率、MCP", icon: <IconSettings size={20} />, color: "#8E8E93" },
];

export default function MorePage() {
  return (
    <>
      <PageHeader title="更多" subtitle="其他健康数据与设置" />
      <div className="mt-5">
        <SectionTitle title="全部功能" />
        <Card className="p-0">
          <ul>
            {ITEMS.map((item, index) => (
              <li key={item.to} className={index ? "border-t hairline" : ""}>
                <Link to={item.to} className="tap flex items-center gap-4 px-5 py-4">
                  <span
                    className="flex h-9 w-9 items-center justify-center rounded-[10px]"
                    style={{ background: `color-mix(in srgb, ${item.color} 15%, transparent)`, color: item.color }}
                  >
                    {item.icon}
                  </span>
                  <span className="flex-1">
                    <span className="block text-[14px] font-semibold">{item.label}</span>
                    <span className="faint block text-[12px]">{item.note}</span>
                  </span>
                  <IconChevron size={15} className="faint" />
                </Link>
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </>
  );
}
