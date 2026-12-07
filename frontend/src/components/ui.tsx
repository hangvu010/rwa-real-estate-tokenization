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
    <div className="ds-pagehead">
      <div className="min-w-0">
        <h1>{title}</h1>
        {subtitle && <p>{subtitle}</p>}
      </div>
      {actions && <div className="ds-row">{actions}</div>}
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
    <section className={`ds-panel ${className}`}>
      {(title || actions) && (
        <header className="ds-panel-head">
          <h2>{title}</h2>
          {actions && <div className="ds-row">{actions}</div>}
        </header>
      )}
      <div className={flush ? "" : "ds-panel-body"}>{children}</div>
    </section>
  );
}

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: ReactNode }) {
  return (
    <div className="ds-stat">
      <div className="ds-stat-label">{label}</div>
      <div className="ds-stat-value">{value}</div>
      {hint && <div className="ds-stat-hint">{hint}</div>}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="ds-empty">{children}</div>;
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
      <div className="truncate font-medium">{name}</div>
      <div className="ds-hash ds-faint" title={address}>
        {address.slice(0, 6)}…{address.slice(-4)}
      </div>
    </div>
  );
}
