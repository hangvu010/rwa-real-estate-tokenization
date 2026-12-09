"use client";

import type { ReactNode } from "react";
import type { Dossier, OfferingView, TransitionRow } from "@/lib/api";
import { isoTime, shortAddr } from "@/lib/format";
import { ASSET_STATES, OFFERING_STATES, type AssetState, type OfferingState, type Tone } from "./states";
import { Tag } from "./primitives";

/** Keys of LEGAL_CHECKLIST in backend/app/services/workflow.py, with what compliance checks. */
export const LEGAL_ITEMS: { key: string; label: string }[] = [
  { key: "original_certificate", label: "GCN bản gốc khớp bản scan" },
  { key: "owner_matches", label: "Chủ sở hữu trên GCN khớp hồ sơ và SPV" },
  { key: "land_use_plan", label: "Không vướng quy hoạch" },
  { key: "no_dispute", label: "Không tranh chấp" },
  { key: "no_mortgage", label: "Không thế chấp, hoặc đã giải chấp" },
  { key: "tax_obligations", label: "Đã hoàn thành nghĩa vụ tài chính" },
];

export const SUBTYPES: { value: string; label: string }[] = [
  { value: "apartment", label: "Căn hộ" },
  { value: "townhouse", label: "Nhà phố" },
  { value: "land", label: "Đất nền" },
  { value: "office", label: "Tòa văn phòng" },
  { value: "building", label: "Tòa nhà" },
  { value: "shophouse", label: "Nhà phố thương mại" },
];

/** Issuer-side owner legal papers (wizard step 3); keys match backend OWNER_LEGAL_KEYS. */
export const OWNER_LEGAL_ITEMS: { key: string; label: string }[] = [
  { key: "id_card", label: "CCCD / ĐKKD chủ sở hữu" },
  { key: "co_owner_consent", label: "Đồng ý của đồng sở hữu" },
  { key: "no_dispute", label: "Không tranh chấp" },
  { key: "no_seizure", label: "Không kê biên" },
  { key: "mortgage_cleared", label: "Thế chấp đã giải chấp / không thế chấp" },
  { key: "planning_ok", label: "Không vướng quy hoạch" },
  { key: "building_permit", label: "Giấy phép xây dựng" },
  { key: "lease_contract", label: "Hợp đồng thuê hiện hữu (nếu có)" },
];

/** Button text for each requested transition (verb first, what happens). */
export const MOVE_LABEL: Record<string, string> = {
  submitted: "Nộp hồ sơ",
  legal_review: "Nhận thẩm định pháp lý",
  needs_info: "Yêu cầu bổ sung",
  listing_review: "Chuyển duyệt niêm yết",
  approved: "Duyệt niêm yết",
  rejected: "Từ chối hồ sơ",
  offering: "Mở giai đoạn chào bán",
  liquidating: "Bắt đầu thanh lý",
  closed: "Đóng tài sản",
  scheduled: "Lên lịch trên chain",
  paused: "Tạm dừng đợt",
  open: "Mở lại đợt",
  cancelled: "Hủy đợt chào bán",
};

/** Moves that need a written reason (Rule.reason in the backend machines). */
export const NEEDS_REASON = new Set(["needs_info", "rejected", "liquidating", "closed", "paused", "cancelled"]);
export const NEEDS_REASON_CODE = new Set(["rejected"]);

export function AssetStateTag({ state }: { state: string }) {
  const s = ASSET_STATES[state as AssetState];
  return <Tag tone={s?.tone ?? "neutral"}>{s?.label ?? state}</Tag>;
}

export function OfferingStateTag({ state }: { state: string }) {
  const s = OFFERING_STATES[state as OfferingState];
  return <Tag tone={s?.tone ?? "neutral"}>{s?.label ?? state}</Tag>;
}

export function stateLabel(entity: "asset" | "offering", state: string): string {
  const map = entity === "asset" ? ASSET_STATES : OFFERING_STATES;
  return (map as Record<string, { label: string }>)[state]?.label ?? state;
}

const ROLE_WORD: Record<string, string> = {
  issuer: "Issuer",
  compliance: "Compliance",
  admin: "Admin",
  investor: "Nhà đầu tư",
  appraiser: "Thẩm định viên",
  property_manager: "Quản lý vận hành",
  auditor: "Kiểm toán",
  system: "Chain",
};

/** Hash-chained audit rows for one entity, newest last. */
export function Timeline({ rows, entity }: { rows: TransitionRow[]; entity: "asset" | "offering" }) {
  if (!rows.length) return <p className="ds-faint">Chưa có bước nào.</p>;
  return (
    <ol className="ds-timeline">
      {rows.map((r) => (
        <li key={r.id}>
          <span className="ds-faint num">{isoTime(r.created_at)}</span>
          <span>
            <strong>{stateLabel(entity, r.to_state)}</strong>
            <span className="ds-muted">, {ROLE_WORD[r.actor_role] ?? r.actor_role}</span>
            {r.reason && <span className="block ds-muted">{r.reason}</span>}
            {r.tx_hash && (
              <span className="block ds-hash" title={r.tx_hash}>
                tx {shortAddr(r.tx_hash)}
              </span>
            )}
          </span>
        </li>
      ))}
    </ol>
  );
}

export function PageHead({ title, sub, crumbs, actions, tags }: {
  title: string;
  sub?: ReactNode;
  crumbs?: ReactNode;
  actions?: ReactNode;
  tags?: ReactNode;
}) {
  return (
    <>
      {crumbs && <div className="ds-crumbs">{crumbs}</div>}
      <div className="ds-pagehead">
        <div>
          {tags && <div className="ds-row" style={{ marginBottom: 8 }}>{tags}</div>}
          <h1>{title}</h1>
          {sub && <p>{sub}</p>}
        </div>
        {actions && <div className="ds-row">{actions}</div>}
      </div>
    </>
  );
}

export function Notice({ tone = "neutral", children }: { tone?: Tone | "warn"; children: ReactNode }) {
  const cls = tone === "legal" ? "ds-note legal" : tone === "action" || tone === "warn" ? "ds-note warn" : "ds-note";
  return <p className={cls}>{children}</p>;
}

/** SHA-256 hex of a file, in the browser (the file itself never leaves the device here). */
export async function sha256File(file: File): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

const nf = new Intl.NumberFormat("vi-VN");
export const n0 = (v: number | null | undefined) => (v == null ? "—" : nf.format(v));
/** mUSDC raw (6 decimals) as a whole-number string with grouping. */
export const musdc = (raw: string | number | null | undefined) => {
  if (raw == null || raw === "") return "—";
  const v = Number(raw) / 1e6;
  if (!Number.isFinite(v)) return "—";
  return new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 }).format(v);
};

/** <input type="datetime-local"> value (local time) -> naive UTC ISO for the API. */
export function localToUtcIso(v: string): string {
  if (!v || !v.trim()) return "";
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? "" : d.toISOString().slice(0, 19);
}
/** API ISO (UTC) -> datetime-local value in the user's zone. */
export function utcToLocalInput(iso: string | null | undefined): string {
  if (!iso || !iso.trim()) return "";
  const norm = /[zZ]$|[+-]\d{2}:\d{2}$/.test(iso) ? iso : `${iso}Z`;
  const d = new Date(norm);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (x: number) => String(x).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/**
 * The nine steps an asset goes through, as the issuer sees them (approved preview 02). The backend
 * machine has one "legal_review" state; inside it Compliance clears three gates in order (legal
 * checklist, independent valuation, SPV registered), which are shown here as their own steps.
 */
export const DOSSIER_STEPS = [
  "Hồ sơ nháp",
  "Đã nộp",
  "Thẩm định pháp lý",
  "Định giá độc lập",
  "SPV và sang tên",
  "Duyệt niêm yết",
  "Đã duyệt, token hóa",
  "Chào bán",
  "Vận hành",
] as const;

const legalDone = (d: Dossier) => LEGAL_ITEMS.every((i) => d.legal_checklist?.[i.key]?.passed);
const valuationDone = (d: Dossier) => !!d.valuation_raw && d.valuation_raw !== "0";

/** Index into DOSSIER_STEPS where the dossier is now, and how that step looks. */
export function dossierStep(d: Dossier): { at: number; mark: "now" | "stuck" | "fail" | "done" } {
  const inReview = () => (!legalDone(d) ? 2 : !valuationDone(d) ? 3 : 4);
  switch (d.state) {
    case "draft":
      return { at: 0, mark: "now" };
    case "submitted":
      return { at: 1, mark: "now" };
    case "legal_review":
      return { at: inReview(), mark: "now" };
    case "needs_info":
      return { at: inReview(), mark: "stuck" };
    case "rejected":
      return { at: Math.max(1, inReview()), mark: "fail" };
    case "listing_review":
      return { at: 5, mark: "now" };
    case "approved":
      return { at: 6, mark: "now" };
    case "offering":
      return { at: 7, mark: "now" };
    case "offering_failed":
      return { at: 7, mark: "fail" };
    case "operating":
    case "liquidating":
    case "closed":
      return { at: 8, mark: d.state === "operating" ? "done" : "now" };
    default:
      return { at: 0, mark: "now" };
  }
}

export function DossierTrack({ d }: { d: Dossier }) {
  const { at, mark } = dossierStep(d);
  return (
    <div>
      <div className="ds-track ds-track-9" role="img" aria-label={`Bước ${at + 1} trên ${DOSSIER_STEPS.length}: ${DOSSIER_STEPS[at]}`}>
        {DOSSIER_STEPS.map((s, i) => (
          <i key={s} className={i < at ? "done" : i === at ? mark : ""} />
        ))}
      </div>
      <div className="ds-track-label">
        Bước {at + 1}/{DOSSIER_STEPS.length}
      </div>
    </div>
  );
}

/** The issuer's next action on one asset row: what, who has the ball, and where to do it. */
export function issuerNext(d: Dossier): { label: string; who: string; href: string; mine: boolean } {
  const dossier = `/dashboard/dossiers/${d.id}`;
  const offering = d.offering ? `/dashboard/offerings/${d.offering.id}` : dossier;
  const asset = d.real_estate_id ? `/dashboard/assets/${d.real_estate_id}` : dossier;
  switch (d.state) {
    case "draft":
      return { label: "Hoàn thiện và nộp", who: "Bạn", href: dossier, mine: true };
    case "needs_info":
      return { label: "Bổ sung theo yêu cầu", who: "Bạn", href: dossier, mine: true };
    case "submitted":
      return { label: "Chờ Compliance nhận hồ sơ", who: "Compliance", href: dossier, mine: false };
    case "legal_review":
      return {
        label: !legalDone(d) ? "Chờ thẩm định pháp lý" : !valuationDone(d) ? "Chờ định giá độc lập" : "Chờ xác nhận SPV",
        who: "Compliance",
        href: dossier,
        mine: false,
      };
    case "listing_review":
      return { label: "Chờ Admin duyệt niêm yết", who: "Admin", href: dossier, mine: false };
    case "approved":
      if (!d.token_address) return { label: "Token hóa", who: "Bạn", href: dossier, mine: true };
      if (!d.offering || ["cancelled", "failed"].includes(d.offering.state))
        return { label: "Lập đợt chào bán", who: "Bạn", href: dossier, mine: true };
      if (d.offering.state === "draft") return { label: "Lên lịch đợt chào bán", who: "Bạn", href: dossier, mine: true };
      return { label: "Theo dõi đợt chào bán", who: "Hệ thống", href: offering, mine: false };
    case "offering":
      if (d.offering?.state === "succeeded") return { label: "Phân bổ token", who: "Bạn", href: offering, mine: true };
      return { label: "Theo dõi đợt chào bán", who: "Nhà đầu tư", href: offering, mine: false };
    case "offering_failed":
      return { label: "Xem hoàn tiền", who: "Hệ thống", href: offering, mine: false };
    case "operating":
      return { label: "Vận hành tài sản", who: "Bạn", href: asset, mine: false };
    case "liquidating":
      return { label: "Theo dõi thanh lý", who: "Admin", href: asset, mine: false };
    case "rejected":
      return { label: "Xem lý do từ chối", who: "Compliance", href: dossier, mine: false };
    default:
      return { label: "Mở hồ sơ", who: "", href: dossier, mine: false };
  }
}

/** What the signed-in role should do next with a dossier (list column). */
export function nextStep(d: Dossier, role: string): string {
  if (role === "auditor" || role === "appraiser") return "Xem hồ sơ";
  if (role === "issuer") {
    if (d.state === "draft") return "Hoàn thiện và nộp";
    if (d.state === "needs_info") return "Bổ sung theo yêu cầu";
    if (d.state === "approved" && !d.token_address) return "Token hóa";
    if (d.state === "approved") return "Lập đợt chào bán";
    if (d.state === "offering") return "Theo dõi đợt chào bán";
    return "Chờ xét duyệt";
  }
  if (d.state === "submitted") return "Nhận thẩm định";
  if (d.state === "legal_review") return "Thẩm định pháp lý";
  if (d.state === "listing_review") return role === "admin" ? "Duyệt niêm yết" : "Chờ admin duyệt";
  return "Không cần thao tác";
}


/** Slim progress track with the soft-cap tick, for offering tables. */
export function MiniCap({ o }: { o: OfferingView }) {
  const fill = o.hard_cap_tokens ? Math.min(100, (o.sold_tokens / o.hard_cap_tokens) * 100) : 0;
  const soft = o.hard_cap_tokens ? (o.soft_cap_tokens / o.hard_cap_tokens) * 100 : 0;
  return (
    <div title={`Soft cap ${n0(o.soft_cap_tokens)}, hard cap ${n0(o.hard_cap_tokens)} token`}>
      <div className="ds-minicap" role="img" aria-label={`Đã đăng ký ${n0(o.sold_tokens)} trên ${n0(o.hard_cap_tokens)} token, soft cap ${n0(o.soft_cap_tokens)}`}>
        <i className={o.soft_cap_reached ? "ok" : ""} style={{ width: `${fill}%` }} />
        <b style={{ left: `${soft}%` }} />
      </div>
      <div className="ds-minicap-label">
        {n0(o.sold_tokens)} / {n0(o.hard_cap_tokens)}
      </div>
    </div>
  );
}

