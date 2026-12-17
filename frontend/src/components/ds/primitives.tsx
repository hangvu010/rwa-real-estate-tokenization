"use client";

import type { ButtonHTMLAttributes, ReactNode } from "react";
import { useLanguage } from "@/context/LanguageContext";
import type { Tone } from "./states";
import { num } from "./format";

export function Tag({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <span className={`ds-tag ds-tone-${tone}`}>{children}</span>;
}

type BtnProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "quiet" | "danger";
  size?: "sm" | "md" | "lg";
  block?: boolean;
};
export function Button({ variant = "secondary", size = "md", block, className = "", ...rest }: BtnProps) {
  const cls = ["ds-btn", `ds-btn-${variant}`, size !== "md" ? `ds-btn-${size}` : "", block ? "ds-block" : "", className]
    .filter(Boolean)
    .join(" ");
  return <button type="button" className={cls} {...rest} />;
}

/** Raised amount vs min/max target (mUSDC). Min target marker shown as a vertical tick. */
export function CapBar({ raised, softCap, hardCap }: { raised: number; softCap: number; hardCap: number }) {
  const { t } = useLanguage();
  const fill = hardCap > 0 ? Math.min(100, (raised / hardCap) * 100) : 0;
  const soft = hardCap > 0 ? Math.min(100, (softCap / hardCap) * 100) : 0;
  const reached = raised >= softCap;
  return (
    <div className="ds-cap">
      <div
        className="ds-cap-bar"
        role="meter"
        aria-valuemin={0}
        aria-valuemax={hardCap}
        aria-valuenow={raised}
        aria-label={t("wf.cap.aria", { raised: num(raised), hard: num(hardCap), soft: num(softCap) })}
      >
        <div className={`ds-cap-fill${reached ? "" : " below"}`} style={{ width: `${fill}%` }} />
        <div className="ds-cap-mark" style={{ left: `${soft}%` }} />
      </div>
      <dl className="ds-cap-legend">
        <div>
          <dt>{t("wf.cap.escrowed")}</dt>
          <dd className="num">{num(raised)}</dd>
        </div>
        <div>
          <dt>{reached ? t("wf.cap.minReached") : t("wf.cap.minTarget")}</dt>
          <dd className="num">{num(softCap)}</dd>
        </div>
        <div>
          <dt>{t("wf.cap.maxTarget")}</dt>
          <dd className="num">{num(hardCap)}</dd>
        </div>
      </dl>
    </div>
  );
}

export function Field({
  label,
  hint,
  error,
  children,
  id,
}: {
  label: string;
  hint?: string;
  error?: string;
  children: ReactNode;
  id: string;
}) {
  return (
    <div className="ds-field">
      <label htmlFor={id}>{label}</label>
      {children}
      {error ? <span className="ds-error" id={`${id}-err`}>{error}</span> : hint ? <span className="ds-hint">{hint}</span> : null}
    </div>
  );
}
