import { relativeTime } from "../lib/format";
import type { Meta } from "../lib/api";

export function Freshness({
  meta,
  prefix = "最后同步",
}: {
  meta: Meta | null | undefined;
  prefix?: string;
}) {
  if (!meta) return null;
  const stale = meta.stale;
  return (
    <span className="inline-flex items-center gap-1.5 text-[12px]">
      <span
        className="h-1.5 w-1.5 rounded-full"
        style={{ background: stale ? "#FF9500" : "#34C759" }}
      />
      <span className="muted">
        {prefix} {relativeTime(meta.last_synced_at)}
      </span>
      {stale ? <span style={{ color: "#FF9500" }}>· 已过期</span> : null}
    </span>
  );
}

export function DataAsOf({ value }: { value: string | null | undefined }) {
  if (!value) return null;
  return <span className="faint text-[11px]">数据截至 {relativeTime(value)}</span>;
}
