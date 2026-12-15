import type { ButtonHTMLAttributes, ReactNode } from "react";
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

/** Số tiền đã gọi so với soft cap và hard cap (mUSDC). Mốc soft cap là vạch đứng trên thanh. */
export function CapBar({ raised, softCap, hardCap }: { raised: number; softCap: number; hardCap: number }) {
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
        aria-label={`Đã ký quỹ ${num(raised)} trên hard cap ${num(hardCap)} mUSDC, soft cap ${num(softCap)}`}
      >
        <div className={`ds-cap-fill${reached ? "" : " below"}`} style={{ width: `${fill}%` }} />
        <div className="ds-cap-mark" style={{ left: `${soft}%` }} />
      </div>
      <dl className="ds-cap-legend">
        <div>
          <dt>Đã ký quỹ</dt>
          <dd className="num">{num(raised)}</dd>
        </div>
        <div>
          <dt>Soft cap{reached ? ", đã đạt" : ""}</dt>
          <dd className="num">{num(softCap)}</dd>
        </div>
        <div>
          <dt>Hard cap</dt>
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
