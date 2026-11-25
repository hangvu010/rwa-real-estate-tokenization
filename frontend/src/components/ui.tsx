"use client";

import type { ReactNode } from "react";

export function PageHeader({
  title,
  subtitle,
  actions,
}: {
  title: string;
  subtitle?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-xl font-bold tracking-tight text-[#141413]">{title}</h1>
        {subtitle && <p className="mt-1 text-[13px] text-[#141413]/60">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

export function Card({
  title,
  actions,
  children,
  flush = false,
  className = "",
}: {
  title?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  flush?: boolean;
  className?: string;
}) {
  return (
    <section className={`card overflow-hidden ${className}`}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-3 border-b border-[#1B2A24]/10 bg-[#FAF8F4]/90 px-5 py-3.5">
          <h2 className="text-sm font-semibold text-[#141413]">{title}</h2>
          {actions}
        </header>
      )}
      <div className={flush ? "" : "p-5"}>{children}</div>
    </section>
  );
}

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: ReactNode }) {
  return (
    <div className="card px-4 py-3.5">
      <div className="font-mono text-[10.5px] font-semibold tracking-[0.14em] text-[#141413]/55 uppercase">{label}</div>
      <div className="mt-1.5 text-xl font-bold text-[#141413] tabular-nums">{value}</div>
      {hint && <div className="mt-0.5 text-xs text-[#141413]/55">{hint}</div>}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="px-5 py-9 text-center text-sm text-[#141413]/55">{children}</div>;
}

export function Field({ label, children, className = "" }: { label: string; children: ReactNode; className?: string }) {
  return (
    <label className={`block ${className}`}>
      <span className="label">{label}</span>
      {children}
    </label>
  );
}

export function Badge({
  tone = "plain",
  dot = false,
  children,
}: {
  tone?: "plain" | "ok" | "bad" | "warn" | "info";
  dot?: boolean;
  children: ReactNode;
}) {
  const cls =
    tone === "ok"
      ? "badge badge-ok"
      : tone === "bad"
        ? "badge badge-bad"
        : tone === "warn"
          ? "badge badge-warn"
          : tone === "info"
            ? "badge badge-info"
            : "badge";
  return (
    <span className={cls}>
      {dot && <span className="h-1.5 w-1.5 rounded-full bg-current opacity-80" />}
      {children}
    </span>
  );
}

export function Who({ name, address }: { name: string; address: string }) {
  return (
    <div className="min-w-0">
      <div className="truncate font-medium text-[#141413]">{name}</div>
      <div className="mono text-[#141413]/55" title={address}>
        {address.slice(0, 6)}…{address.slice(-4)}
      </div>
    </div>
  );
}
