import type { ButtonHTMLAttributes, ReactNode } from "react";
import {
  ASSET_FLOW,
  ASSET_STATES,
  KYC_STATES,
  OFFERING_STATES,
  SUBSCRIPTION_STATES,
  type AssetState,
  type KycState,
  type OfferingState,
  type SubscriptionState,
  type Tone,
} from "./states";
import { num } from "./format";

export function Tag({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <span className={`ds-tag ds-tone-${tone}`}>{children}</span>;
}

export function AssetTag({ state }: { state: AssetState }) {
  const s = ASSET_STATES[state];
  return <Tag tone={s.tone}>{s.label}</Tag>;
}
export function OfferingTag({ state }: { state: OfferingState }) {
  const s = OFFERING_STATES[state];
  return <Tag tone={s.tone}>{s.label}</Tag>;
}
export function KycTag({ state }: { state: KycState }) {
  const s = KYC_STATES[state];
  return <Tag tone={s.tone}>{s.label}</Tag>;
}
export function SubscriptionTag({ state }: { state: SubscriptionState }) {
  const s = SUBSCRIPTION_STATES[state];
  return <Tag tone={s.tone}>{s.label}</Tag>;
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

/**
 * Vị trí của hồ sơ trên đường đi Nháp → Đang vận hành. Trạng thái lệch luồng
 * (Cần bổ sung, Từ chối, Rút niêm yết) giữ nguyên ô đang dừng và tô màu theo lý do.
 */
export function ProcessTrack({ state, stoppedAt }: { state: AssetState; stoppedAt?: AssetState }) {
  const offFlow = !ASSET_FLOW.includes(state);
  const at = ASSET_FLOW.indexOf(offFlow ? (stoppedAt ?? (state === "needs_info" ? "legal_review" : state === "offering_failed" ? "offering" : "draft")) : state);
  const mark = state === "needs_info" ? "stuck" : state === "rejected" || state === "offering_failed" ? "fail" : "now";
  return (
    <div>
      <div className="ds-track" role="img" aria-label={`Bước ${at + 1} trên ${ASSET_FLOW.length}: ${ASSET_STATES[state].label}`}>
        {ASSET_FLOW.map((s, i) => (
          <i key={s} className={i < at ? "done" : i === at ? (state === "operating" ? "done" : mark) : ""} />
        ))}
      </div>
      <div className="ds-track-label">
        Bước {at + 1}/{ASSET_FLOW.length}
      </div>
    </div>
  );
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
