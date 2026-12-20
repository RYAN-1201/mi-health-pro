import React from "react";
import { NavLink, useLocation } from "react-router-dom";
import {
  IconBrain,
  IconCalendar,
  IconDrop,
  IconGrid,
  IconHeart,
  IconHome,
  IconInfo,
  IconMoon,
  IconRun,
  IconScale,
  IconSettings,
  IconSync,
  IconSun,
} from "./Icons";
import { relativeTime } from "../lib/format";

export type NavItem = { to: string; label: string; icon: React.ReactNode };

export const NAV: NavItem[] = [
  { to: "/", label: "摘要", icon: <IconHome size={21} /> },
  { to: "/heart", label: "心率", icon: <IconHeart size={21} /> },
  { to: "/sleep", label: "睡眠", icon: <IconMoon size={21} /> },
  { to: "/spo2", label: "血氧", icon: <IconDrop size={21} /> },
  { to: "/stress", label: "压力", icon: <IconBrain size={21} /> },
  { to: "/workouts", label: "运动", icon: <IconRun size={21} /> },
  { to: "/body", label: "身体", icon: <IconScale size={21} /> },
  { to: "/calendar", label: "日历", icon: <IconCalendar size={21} /> },
  { to: "/sync", label: "同步", icon: <IconSync size={21} /> },
  { to: "/diagnostics", label: "数据诊断", icon: <IconInfo size={21} /> },
  { to: "/settings", label: "设置", icon: <IconSettings size={21} /> },
];

const MOBILE: NavItem[] = [
  { to: "/", label: "摘要", icon: <IconHome size={22} /> },
  { to: "/heart", label: "心率", icon: <IconHeart size={22} /> },
  { to: "/sleep", label: "睡眠", icon: <IconMoon size={22} /> },
  { to: "/workouts", label: "运动", icon: <IconRun size={22} /> },
  { to: "/more", label: "更多", icon: <IconGrid size={22} /> },
];

function NavRow({ item, onClick }: { item: NavItem; onClick?: () => void }) {
  return (
    <NavLink
      to={item.to}
      end={item.to === "/"}
      onClick={onClick}
      className={({ isActive }) =>
        `tap flex items-center gap-3 rounded-xl px-3 py-2.5 text-[14px] font-medium ${
          isActive ? "bg-black/[0.06] dark:bg-white/[0.09]" : "hover:bg-black/[0.03] dark:hover:bg-white/[0.05]"
        }`
      }
      style={({ isActive }) => ({ color: isActive ? "var(--text)" : "var(--text-2)" })}
    >
      {item.icon}
      <span>{item.label}</span>
    </NavLink>
  );
}

export function AppShell({
  children,
  account,
  lastSyncedAt,
  stale,
  themeMode,
  onCycleTheme,
  updateTag = null,
}: {
  children: React.ReactNode;
  account: { connected: boolean; configured: boolean; user_id_masked: string | null } | null;
  lastSyncedAt: string | null;
  stale: boolean;
  themeMode: string;
  onCycleTheme: () => void;
  updateTag?: string | null;
}) {
  const location = useLocation();
  const current = NAV.find((item) => item.to === location.pathname) ?? NAV[0];

  return (
    <div className="min-h-full">
      {/* desktop sidebar */}
      <aside
        className="fixed inset-y-0 left-0 z-30 hidden w-[248px] flex-col border-r px-4 py-6 lg:flex hairline"
        style={{ background: "var(--bg)" }}
      >
        <div className="mb-8 flex items-center gap-2.5 px-2">
          <img
            src="/logo.png"
            alt=""
            width={32}
            height={32}
            className="h-8 w-8 rounded-[10px]"
          />
          <div>
            <div className="text-[15px] font-semibold leading-tight tracking-tight">Mi Health Pro</div>
            <div className="faint text-[11px]">小米运动健康</div>
          </div>
        </div>

        <nav className="flex flex-1 flex-col gap-0.5">
          {NAV.map((item) => (
            <NavRow key={item.to} item={item} />
          ))}
        </nav>

        {updateTag ? (
          <NavLink
            to="/settings#update"
            className="tap mt-4 flex items-center justify-between rounded-xl px-3 py-2 text-[12px] font-semibold"
            style={{ color: "var(--accent)", background: "color-mix(in srgb, var(--accent) 10%, transparent)" }}
          >
            <span>有新版本 {updateTag}</span>
            <span aria-hidden>→</span>
          </NavLink>
        ) : null}

        <div className="mt-4 rounded-xl border p-3 hairline" style={{ background: "var(--card)" }}>
          <div className="flex items-center gap-2">
            <span
              className="h-2 w-2 rounded-full"
              style={{ background: account?.connected ? "#34C759" : account?.configured ? "#FF9500" : "#8E8E93" }}
            />
            <span className="truncate text-[12px] font-medium">
              {account?.configured ? account.user_id_masked : "未登录小米账号"}
            </span>
          </div>
          <div className="faint mt-1 text-[11px]">
            {stale ? "数据可能已过期" : "同步正常"} · {relativeTime(lastSyncedAt)}
          </div>
        </div>

        <button
          onClick={onCycleTheme}
          className="tap muted mt-2 flex items-center gap-2 rounded-xl px-3 py-2 text-[13px] hover:bg-black/[0.03] dark:hover:bg-white/[0.05]"
        >
          <IconSun size={17} />
          外观：{themeMode === "system" ? "跟随系统" : themeMode === "dark" ? "深色" : "浅色"}
        </button>
      </aside>

      {/* mobile header */}
      <header
        className="sticky top-0 z-30 flex items-center justify-between px-5 py-3 lg:hidden"
        style={{ background: "var(--nav)", backdropFilter: "blur(20px) saturate(180%)" }}
      >
        <div>
          <div className="text-[11px] font-medium uppercase tracking-wider faint">Mi Health Pro</div>
          <div className="text-[17px] font-semibold tracking-tight">{current.label}</div>
        </div>
        <div className="flex items-center gap-2">
          {updateTag ? (
            <NavLink
              to="/settings#update"
              className="rounded-pill px-2 py-0.5 text-[11px] font-semibold"
              style={{ color: "var(--accent)", background: "color-mix(in srgb, var(--accent) 12%, transparent)" }}
            >
              新版本
            </NavLink>
          ) : null}
          <span
            className="h-2 w-2 rounded-full"
            style={{ background: stale ? "#FF9500" : account?.connected ? "#34C759" : "#8E8E93" }}
          />
          <span className="faint text-[11px]">{relativeTime(lastSyncedAt)}</span>
          <button onClick={onCycleTheme} className="muted p-1.5" aria-label="切换外观">
            <IconSun size={18} />
          </button>
        </div>
      </header>

      <main className="px-4 pb-28 pt-5 sm:px-6 lg:ml-[248px] lg:px-10 lg:pb-16 lg:pt-10">
        <div className="mx-auto w-full max-w-[1080px]">{children}</div>
      </main>

      {/* mobile tab bar */}
      <nav
        className="fixed inset-x-0 bottom-0 z-30 flex justify-around border-t px-2 pb-[max(env(safe-area-inset-bottom),8px)] pt-2 lg:hidden hairline"
        style={{ background: "var(--nav)", backdropFilter: "blur(20px) saturate(180%)" }}
      >
        {MOBILE.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.to === "/"}
            className="flex flex-1 flex-col items-center gap-1 rounded-xl py-1"
            style={({ isActive }) => ({ color: isActive ? "var(--accent)" : "var(--text-3)" })}
          >
            {item.icon}
            <span className="text-[10px] font-medium">{item.label}</span>
          </NavLink>
        ))}
      </nav>
    </div>
  );
}

export function PageHeader({
  title,
  subtitle,
  action,
}: {
  title: string;
  subtitle?: React.ReactNode;
  action?: React.ReactNode;
}) {
  return (
    <div className="mb-1 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 className="text-[28px] font-semibold leading-tight tracking-[-0.03em] sm:text-[32px]">
          {title}
        </h1>
        {subtitle ? <div className="muted mt-1 text-[13px]">{subtitle}</div> : null}
      </div>
      {action}
    </div>
  );
}
