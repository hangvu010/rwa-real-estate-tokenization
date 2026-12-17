/**
 * Shared business lifecycle states and tones.
 * Each state carries both VI and EN labels plus a semantic tone.
 */
export type Tone = "neutral" | "review" | "action" | "good" | "live" | "bad" | "legal" | "closed";

type StateDef = { label: string; labelEn: string; tone: Tone };

export const ASSET_STATES = {
  draft: { label: "Nháp", labelEn: "Draft", tone: "neutral" },
  submitted: { label: "Đã nộp", labelEn: "Submitted", tone: "review" },
  legal_review: { label: "Thẩm định pháp lý", labelEn: "Legal review", tone: "legal" },
  needs_info: { label: "Cần bổ sung", labelEn: "Changes requested", tone: "action" },
  listing_review: { label: "Chờ duyệt niêm yết", labelEn: "Listing review", tone: "review" },
  approved: { label: "Đã duyệt niêm yết", labelEn: "Approved for listing", tone: "good" },
  offering: { label: "Đang chào bán", labelEn: "Offering", tone: "live" },
  operating: { label: "Đang vận hành", labelEn: "Operating", tone: "good" },
  offering_failed: { label: "Chào bán không đạt", labelEn: "Offering unsuccessful", tone: "bad" },
  liquidating: { label: "Đang thanh lý", labelEn: "Liquidating", tone: "action" },
  closed: { label: "Đã đóng", labelEn: "Closed", tone: "closed" },
  rejected: { label: "Từ chối", labelEn: "Declined", tone: "bad" },
} satisfies Record<string, StateDef>;
export type AssetState = keyof typeof ASSET_STATES;

/** Standard linear progression of a dossier for progress tracks. */
export const ASSET_FLOW: AssetState[] = [
  "draft",
  "submitted",
  "legal_review",
  "listing_review",
  "approved",
  "offering",
  "operating",
];

export const OFFERING_STATES = {
  draft: { label: "Nháp", labelEn: "Draft", tone: "neutral" },
  scheduled: { label: "Đã lên lịch", labelEn: "Scheduled", tone: "review" },
  open: { label: "Đang mở bán", labelEn: "Open", tone: "live" },
  paused: { label: "Tạm dừng", labelEn: "Paused", tone: "action" },
  succeeded: { label: "Đạt mục tiêu, chờ phân bổ", labelEn: "Target met, awaiting allocation", tone: "good" },
  settled: { label: "Đã phân bổ token", labelEn: "Tokens allocated", tone: "good" },
  failed: { label: "Chưa đạt mục tiêu, hoàn tiền", labelEn: "Target not met, refunding", tone: "bad" },
  cancelled: { label: "Đã hủy, hoàn tiền", labelEn: "Cancelled, refunding", tone: "bad" },
} satisfies Record<string, StateDef>;
export type OfferingState = keyof typeof OFFERING_STATES;

export const KYC_STATES = {
  none: { label: "Chưa xác minh", labelEn: "Not verified", tone: "neutral" },
  pending: { label: "Chờ duyệt KYC", labelEn: "KYC pending", tone: "review" },
  tier1: { label: "Bậc 1 — Phổ thông", labelEn: "Tier 1 — Retail", tone: "good" },
  tier2: { label: "Bậc 2 — Chuyên nghiệp", labelEn: "Tier 2 — Professional", tone: "good" },
  expired: { label: "KYC hết hạn", labelEn: "KYC expired", tone: "action" },
  suspended: { label: "Tạm khóa tài khoản", labelEn: "Account Frozen", tone: "bad" },
} satisfies Record<string, StateDef>;
export type KycState = keyof typeof KYC_STATES;

/** Escrow subscription position states. */
export const SUBSCRIPTION_STATES = {
  None: { label: "Chưa đăng ký", labelEn: "Not subscribed", tone: "neutral" },
  Escrowed: { label: "Đã ký quỹ", labelEn: "In escrow", tone: "review" },
  Held: { label: "Tạm giữ, chờ Tuân thủ", labelEn: "Held for compliance", tone: "action" },
  Allocated: { label: "Đã nhận token", labelEn: "Allocated", tone: "good" },
  Refunded: { label: "Đã hoàn tiền", labelEn: "Refunded", tone: "closed" },
} satisfies Record<string, StateDef>;
export type SubscriptionState = keyof typeof SUBSCRIPTION_STATES;
