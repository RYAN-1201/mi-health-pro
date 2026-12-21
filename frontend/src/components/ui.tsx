import React, { useEffect, useRef, useState } from "react";
import { IconCheck, IconClose, IconCopy } from "./Icons";

export function Card({
  className = "",
  children,
  onClick,
}: {
  className?: string;
  children: React.ReactNode;
  onClick?: () => void;
}) {
  return (
    <div
      className={`card p-5 ${onClick ? "tap cursor-pointer" : ""} ${className}`}
      onClick={onClick}
    >
      {children}
    </div>
  );
}

export function SectionTitle({
  title,
  subtitle,
  action,
}: {
  title: string;
  subtitle?: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="mb-3 flex items-end justify-between gap-4 px-1">
      <div>
        <h2 className="text-[17px] font-semibold tracking-tight">{title}</h2>
        {subtitle ? <p className="muted mt-0.5 text-[13px]">{subtitle}</p> : null}
      </div>
      {action}
    </div>
  );
}

export function Stat({
  label,
  value,
  unit,
  hint,
  tone,
}: {
  label: string;
  value: React.ReactNode;
  unit?: string;
  hint?: string;
  tone?: string;
}) {
  return (
    <div>
      <div className="label" style={tone ? { color: tone } : undefined}>
        {label}
      </div>
      <div className="mt-1 flex items-baseline gap-1">
        <span className="num text-[26px] font-semibold leading-none tracking-tight">{value}</span>
        {unit ? <span className="muted text-[13px] font-medium">{unit}</span> : null}
      </div>
      {hint ? <div className="faint mt-1 text-[12px]">{hint}</div> : null}
    </div>
  );
}

export function Badge({
  children,
  tone = "neutral",
}: {
  children: React.ReactNode;
  tone?: "neutral" | "good" | "warn" | "bad" | "info";
}) {
  const colors: Record<string, string> = {
    neutral: "var(--text-2)",
    good: "#34C759",
    warn: "#FF9500",
    bad: "#FF3B30",
    info: "#0A84FF",
  };
  return (
    <span
      className="inline-flex items-center gap-1 rounded-pill px-2 py-0.5 text-[11px] font-semibold"
      style={{
        color: colors[tone],
        background: `color-mix(in srgb, ${colors[tone]} 14%, transparent)`,
      }}
    >
      {children}
    </span>
  );
}

export function Empty({
  icon,
  title,
  note,
  action,
}: {
  icon?: React.ReactNode;
  title: string;
  note?: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-12 text-center">
      {icon ? <div className="faint mb-3">{icon}</div> : null}
      <p className="text-[15px] font-medium">{title}</p>
      {note ? <p className="muted mt-1 max-w-[320px] text-[13px] leading-relaxed">{note}</p> : null}
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  );
}

export function Spinner({ size = 18 }: { size?: number }) {
  return (
    <span
      className="inline-block animate-spin rounded-full border-2 border-current border-t-transparent opacity-60"
      style={{ width: size, height: size }}
    />
  );
}

export function Segmented<T extends string>({
  options,
  value,
  onChange,
}: {
  options: { value: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
}) {
  return (
    <div className="seg scrollbar-none" role="tablist">
      {options.map((option) => (
        <button
          key={option.value}
          role="tab"
          aria-selected={option.value === value}
          data-active={option.value === value}
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

export function Modal({
  open,
  onClose,
  title,
  children,
  footer,
  width = "max-w-md",
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: React.ReactNode;
  footer?: React.ReactNode;
  width?: string;
}) {
  useEffect(() => {
    if (!open) return;
    const handler = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", handler);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", handler);
      document.body.style.overflow = "";
    };
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center sm:items-center">
      <div
        className="absolute inset-0 bg-black/40 backdrop-blur-sm"
        onClick={onClose}
        aria-hidden="true"
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={`relative max-h-[92dvh] w-full overflow-y-auto overscroll-contain ${width} rise rounded-t-[28px] border p-6 sm:rounded-card`}
        style={{ background: "var(--card)", borderColor: "var(--hairline)" }}
      >
        <div className="mb-4 flex items-start justify-between gap-4">
          <h3 className="text-[19px] font-semibold tracking-tight">{title}</h3>
          <button
            onClick={onClose}
            className="muted rounded-full p-1.5 transition-colors hover:bg-black/5 dark:hover:bg-white/10"
            aria-label="关闭"
          >
            <IconClose size={18} />
          </button>
        </div>
        {children}
        {footer ? <div className="mt-6">{footer}</div> : null}
      </div>
    </div>
  );
}

export function DefinitionRow({
  label,
  value,
  mono,
}: {
  label: string;
  value: React.ReactNode;
  mono?: boolean;
}) {
  return (
    <div className="flex items-center justify-between gap-6 border-b py-3 last:border-0 hairline">
      <span className="muted text-[13px]">{label}</span>
      <span className={`text-right text-[13px] font-medium ${mono ? "font-mono text-[12px]" : ""}`}>
        {value}
      </span>
    </div>
  );
}

export function Button({
  children,
  onClick,
  variant = "primary",
  disabled,
  loading,
  type = "button",
  className = "",
}: {
  children: React.ReactNode;
  onClick?: () => void;
  variant?: "primary" | "secondary" | "ghost" | "danger";
  disabled?: boolean;
  loading?: boolean;
  type?: "button" | "submit";
  className?: string;
}) {
  const styles: Record<string, React.CSSProperties> = {
    primary: { background: "var(--accent)", color: "#fff" },
    secondary: { background: "var(--card-2)", color: "var(--text)", border: "1px solid var(--hairline)" },
    ghost: { color: "var(--text-2)" },
    danger: { background: "color-mix(in srgb, #FF3B30 12%, transparent)", color: "#FF3B30" },
  };
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={disabled || loading}
      className={`tap inline-flex items-center justify-center gap-2 rounded-pill px-4 py-2 text-[14px] font-semibold disabled:opacity-50 ${className}`}
      style={styles[variant]}
    >
      {loading ? <Spinner size={14} /> : null}
      {children}
    </button>
  );
}


export function CopyButton({ text, label = "复制" }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  const timer = useRef<number | null>(null);

  useEffect(
    () => () => {
      if (timer.current) window.clearTimeout(timer.current);
    },
    []
  );

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      // Clipboard API needs a secure context; fall back for plain http LAN use.
      const area = document.createElement("textarea");
      area.value = text;
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      try {
        document.execCommand("copy");
      } finally {
        document.body.removeChild(area);
      }
    }
    setCopied(true);
    if (timer.current) window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setCopied(false), 1600);
  };

  return (
    <button
      type="button"
      onClick={() => void copy()}
      className="muted inline-flex shrink-0 items-center gap-1 rounded-lg px-1.5 py-1 text-[12px] transition-colors hover:bg-black/5 dark:hover:bg-white/10"
      style={copied ? { color: "#34C759" } : undefined}
      aria-label={copied ? "已复制" : label}
    >
      {copied ? <IconCheck size={15} /> : <IconCopy size={15} />}
      {copied ? "已复制" : label}
    </button>
  );
}
