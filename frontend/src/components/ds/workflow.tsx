"use client";

import type { ReactNode } from "react";
import { useLanguage } from "@/context/LanguageContext";
import type { AppLang } from "@/i18n/translations";
import type { Dossier, OfferingView, TransitionRow } from "@/lib/api";
import { isoTime, roleLabel, shortAddr } from "@/lib/format";
import { ASSET_STATES, OFFERING_STATES, type AssetState, type OfferingState, type Tone } from "./states";
import { Tag } from "./primitives";

function activeLang(lang?: AppLang): AppLang {
  if (lang) return lang;
  if (typeof window === "undefined") return "vi";
  try {
    return window.localStorage.getItem("rwa_platform_lang") === "en" ? "en" : "vi";
  } catch {
    return "vi";
  }
}

/** Keys of LEGAL_CHECKLIST in backend/app/services/workflow.py, with what compliance checks. */
export const LEGAL_ITEMS: { key: string; label: string; labelEn: string }[] = [
  { key: "original_certificate", label: "Giấy chứng nhận bản gốc khớp bản scan", labelEn: "Original title certificate matches scan" },
  { key: "owner_matches", label: "Chủ sở hữu trên GCN khớp hồ sơ và SPV", labelEn: "Title owner matches dossier and SPV" },
  { key: "land_use_plan", label: "Không vướng quy hoạch", labelEn: "Clear of zoning restrictions" },
  { key: "no_dispute", label: "Không tranh chấp", labelEn: "No legal disputes" },
  { key: "no_mortgage", label: "Không thế chấp hoặc đã giải chấp", labelEn: "Unencumbered or mortgage released" },
  { key: "tax_obligations", label: "Đã hoàn thành nghĩa vụ tài chính", labelEn: "Tax and fee obligations fulfilled" },
];

export const SUBTYPES: { value: string; label: string; labelEn: string }[] = [
  { value: "apartment", label: "Căn hộ", labelEn: "Apartment" },
  { value: "townhouse", label: "Nhà phố", labelEn: "Townhouse" },
  { value: "land", label: "Đất nền", labelEn: "Land" },
  { value: "office", label: "Văn phòng", labelEn: "Office" },
  { value: "building", label: "Tòa nhà", labelEn: "Building" },
  { value: "shophouse", label: "Nhà phố thương mại", labelEn: "Shophouse" },
];

/** Issuer-side owner legal papers (wizard step 3); keys match backend OWNER_LEGAL_KEYS. */
export const OWNER_LEGAL_ITEMS: { key: string; label: string; labelEn: string }[] = [
  { key: "id_card", label: "CCCD / ĐKKD chủ sở hữu", labelEn: "Owner ID / Business registration" },
  { key: "co_owner_consent", label: "Đồng ý của đồng sở hữu", labelEn: "Co-owner consent" },
  { key: "no_dispute", label: "Không tranh chấp", labelEn: "No disputes" },
  { key: "no_seizure", label: "Không kê biên", labelEn: "No legal seizure" },
  { key: "mortgage_cleared", label: "Không thế chấp / đã giải chấp", labelEn: "No mortgage / released" },
  { key: "planning_ok", label: "Không vướng quy hoạch", labelEn: "Clear of zoning issues" },
  { key: "building_permit", label: "Giấy phép xây dựng", labelEn: "Building permit" },
  { key: "lease_contract", label: "Hợp đồng thuê hiện hữu (nếu có)", labelEn: "Existing lease agreement (if any)" },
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
  scheduled: "Lên lịch chào bán",
  paused: "Tạm dừng đợt bán",
  open: "Mở lại đợt bán",
  cancelled: "Hủy đợt chào bán",
};

const MOVE_LABEL_EN: Record<string, string> = {
  submitted: "Submit dossier",
  legal_review: "Start legal review",
  needs_info: "Request updates",
  listing_review: "Send for listing approval",
  approved: "Approve listing",
  rejected: "Decline dossier",
  offering: "Start offering",
  liquidating: "Start liquidation",
  closed: "Close property",
  scheduled: "Schedule offering",
  paused: "Pause offering",
  open: "Resume offering",
  cancelled: "Cancel offering",
};

export function moveLabel(state: string, lang?: AppLang): string {
  const l = activeLang(lang);
  return l === "en" ? (MOVE_LABEL_EN[state] ?? state) : (MOVE_LABEL[state] ?? state);
}

/** Moves that need a written reason (Rule.reason in the backend machines). */
export const NEEDS_REASON = new Set(["needs_info", "rejected", "liquidating", "closed", "paused", "cancelled"]);
export const NEEDS_REASON_CODE = new Set(["rejected"]);

export function AssetStateTag({ state }: { state: string }) {
  const { lang } = useLanguage();
  const s = ASSET_STATES[state as AssetState];
  const text = s ? (lang === "en" ? s.labelEn : s.label) : state;
  return <Tag tone={s?.tone ?? "neutral"}>{text}</Tag>;
}

export function OfferingStateTag({ state }: { state: string }) {
  const { lang } = useLanguage();
  const s = OFFERING_STATES[state as OfferingState];
  const text = s ? (lang === "en" ? s.labelEn : s.label) : state;
  return <Tag tone={s?.tone ?? "neutral"}>{text}</Tag>;
}

export function stateLabel(entity: "asset" | "offering", state: string, lang?: AppLang): string {
  const l = activeLang(lang);
  const map = entity === "asset" ? ASSET_STATES : OFFERING_STATES;
  const entry = (map as Record<string, { label: string; labelEn: string }>)[state];
  if (!entry) return state;
  return l === "en" ? entry.labelEn : entry.label;
}

/** Audit timeline rows for one entity, newest last. */
export function Timeline({ rows, entity }: { rows: TransitionRow[]; entity: "asset" | "offering" }) {
  const { lang, t } = useLanguage();
  if (!rows.length) return <p className="ds-faint">{t("wf.timelineEmpty")}</p>;
  return (
    <ol className="ds-timeline">
      {rows.map((r) => (
        <li key={r.id}>
          <span className="ds-faint num">{isoTime(r.created_at, lang)}</span>
          <span>
            <strong>{stateLabel(entity, r.to_state, lang)}</strong>
            <span className="ds-muted">, {roleLabel(r.actor_role, lang)}</span>
            {r.reason && <span className="block ds-muted">{r.reason}</span>}
            {r.tx_hash && (
              <span className="block ds-hash" title={r.tx_hash}>
                {t("common.tx")}: {shortAddr(r.tx_hash)}
              </span>
            )}
          </span>
        </li>
      ))}
    </ol>
  );
}

export function PageHead({
  title,
  sub,
  crumbs,
  actions,
  tags,
}: {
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

export const n0 = (v: number | null | undefined, lang?: AppLang) =>
  v == null ? "—" : new Intl.NumberFormat(activeLang(lang) === "en" ? "en-US" : "vi-VN").format(v);

/** mUSDC raw (6 decimals) as a whole-number string with grouping. */
export const musdc = (raw: string | number | null | undefined, lang?: AppLang) => {
  if (raw == null || raw === "") return "—";
  const v = Number(raw) / 1e6;
  if (!Number.isFinite(v)) return "—";
  return new Intl.NumberFormat(activeLang(lang) === "en" ? "en-US" : "vi-VN", { maximumFractionDigits: 2 }).format(v);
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
 * The nine steps an asset goes through, as the issuer sees them.
 */
export const DOSSIER_STEPS = [
  "Hồ sơ nháp",
  "Đã nộp",
  "Thẩm định pháp lý",
  "Định giá độc lập",
  "SPV và sang tên",
  "Duyệt niêm yết",
  "Đã duyệt, phát hành token",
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
  const { t } = useLanguage();
  const { at, mark } = dossierStep(d);
  const stepName = t(`wf.step.${at}`, DOSSIER_STEPS[at]);
  return (
    <div>
      <div
        className="ds-track ds-track-9"
        role="img"
        aria-label={t("wf.trackAria", { step: at + 1, total: DOSSIER_STEPS.length, name: stepName })}
      >
        {DOSSIER_STEPS.map((s, i) => (
          <i key={s} className={i < at ? "done" : i === at ? mark : ""} />
        ))}
      </div>
      <div className="ds-track-label">
        {t("wf.trackLabel", { step: at + 1, total: DOSSIER_STEPS.length })}
      </div>
    </div>
  );
}

/** The issuer's next action on one asset row: what, who has the ball, and where to do it. */
export function issuerNext(d: Dossier, lang?: AppLang): { label: string; who: string; href: string; mine: boolean } {
  const l = activeLang(lang);
  const tr = (vi: string, en: string) => (l === "en" ? en : vi);
  const dossier = `/dashboard/dossiers/${d.id}`;
  const offering = d.offering ? `/dashboard/offerings/${d.offering.id}` : dossier;
  const asset = d.real_estate_id ? `/dashboard/assets/${d.real_estate_id}` : dossier;
  const you = tr("Bạn", "You");
  const compliance = roleLabel("compliance", l);
  const admin = roleLabel("admin", l);
  const system = tr("Hệ thống", "System");
  const investor = roleLabel("investor", l);

  switch (d.state) {
    case "draft":
      return { label: tr("Hoàn thiện và nộp", "Complete & submit"), who: you, href: dossier, mine: true };
    case "needs_info":
      return { label: tr("Bổ sung theo yêu cầu", "Submit requested updates"), who: you, href: dossier, mine: true };
    case "submitted":
      return { label: tr("Chờ Tuân thủ tiếp nhận", "Awaiting Compliance intake"), who: compliance, href: dossier, mine: false };
    case "legal_review":
      return {
        label: !legalDone(d)
          ? tr("Chờ thẩm định pháp lý", "Awaiting legal review")
          : !valuationDone(d)
            ? tr("Chờ định giá độc lập", "Awaiting independent valuation")
            : tr("Chờ xác nhận SPV", "Awaiting SPV confirmation"),
        who: compliance,
        href: dossier,
        mine: false,
      };
    case "listing_review":
      return { label: tr("Chờ Quản trị duyệt niêm yết", "Awaiting Admin listing approval"), who: admin, href: dossier, mine: false };
    case "approved":
      if (!d.token_address) return { label: tr("Khởi tạo token", "Create token"), who: you, href: dossier, mine: true };
      if (!d.offering || ["cancelled", "failed"].includes(d.offering.state))
        return { label: tr("Lập đợt chào bán", "Create offering"), who: you, href: dossier, mine: true };
      if (d.offering.state === "draft") return { label: tr("Lên lịch đợt chào bán", "Schedule offering"), who: you, href: dossier, mine: true };
      return { label: tr("Theo dõi đợt chào bán", "Track offering"), who: system, href: offering, mine: false };
    case "offering":
      if (d.offering?.state === "succeeded") return { label: tr("Phân bổ token", "Allocate tokens"), who: you, href: offering, mine: true };
      return { label: tr("Theo dõi đợt chào bán", "Track offering"), who: investor, href: offering, mine: false };
    case "offering_failed":
      return { label: tr("Xem hoàn tiền", "View refunds"), who: system, href: offering, mine: false };
    case "operating":
      return { label: tr("Vận hành tài sản", "Manage operations"), who: you, href: asset, mine: false };
    case "liquidating":
      return { label: tr("Theo dõi thanh lý", "Track liquidation"), who: admin, href: asset, mine: false };
    case "rejected":
      return { label: tr("Xem lý do từ chối", "View decline reason"), who: compliance, href: dossier, mine: false };
    default:
      return { label: tr("Mở hồ sơ", "Open dossier"), who: "", href: dossier, mine: false };
  }
}

/** What the signed-in role should do next with a dossier (list column). */
export function nextStep(d: Dossier, role: string, lang?: AppLang): string {
  const l = activeLang(lang);
  const tr = (vi: string, en: string) => (l === "en" ? en : vi);
  if (role === "auditor" || role === "appraiser") return tr("Xem hồ sơ", "View dossier");
  if (role === "issuer") {
    if (d.state === "draft") return tr("Hoàn thiện và nộp", "Complete & submit");
    if (d.state === "needs_info") return tr("Bổ sung theo yêu cầu", "Submit requested updates");
    if (d.state === "approved" && !d.token_address) return tr("Khởi tạo token", "Create token");
    if (d.state === "approved") return tr("Lập đợt chào bán", "Create offering");
    if (d.state === "offering") return tr("Theo dõi đợt chào bán", "Track offering");
    return tr("Chờ xét duyệt", "Awaiting review");
  }
  if (d.state === "submitted") return tr("Nhận thẩm định", "Start review");
  if (d.state === "legal_review") return tr("Thẩm định pháp lý", "Legal review");
  if (d.state === "listing_review") return role === "admin" ? tr("Duyệt niêm yết", "Approve listing") : tr("Chờ Quản trị duyệt", "Awaiting Admin");
  return tr("Không cần thao tác", "No action needed");
}

/** Slim progress track with the minimum-target tick, for offering tables. */
export function MiniCap({ o }: { o: OfferingView }) {
  const { lang, t } = useLanguage();
  const fill = o.hard_cap_tokens ? Math.min(100, (o.sold_tokens / o.hard_cap_tokens) * 100) : 0;
  const soft = o.hard_cap_tokens ? (o.soft_cap_tokens / o.hard_cap_tokens) * 100 : 0;
  return (
    <div title={t("wf.minicap.title", { soft: n0(o.soft_cap_tokens, lang), hard: n0(o.hard_cap_tokens, lang) })}>
      <div
        className="ds-minicap"
        role="img"
        aria-label={t("wf.minicap.aria", {
          sold: n0(o.sold_tokens, lang),
          hard: n0(o.hard_cap_tokens, lang),
          soft: n0(o.soft_cap_tokens, lang),
        })}
      >
        <i className={o.soft_cap_reached ? "ok" : ""} style={{ width: `${fill}%` }} />
        <b style={{ left: `${soft}%` }} />
      </div>
      <div className="ds-minicap-label">
        {n0(o.sold_tokens, lang)} / {n0(o.hard_cap_tokens, lang)}
      </div>
    </div>
  );
}
