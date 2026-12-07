/**
 * Trạng thái nghiệp vụ dùng chung cho giao diện mới (theo đặc tả P0).
 * Mỗi trạng thái có nhãn tiếng Việt và một "tông" quyết định màu thẻ:
 * neutral = chưa bắt đầu, review = đang chờ người khác xử lý, action = cần mình làm,
 * good = đã qua, live = đang hoạt động, bad = thất bại, legal = giấy tờ pháp lý, closed = đã kết thúc.
 */
export type Tone = "neutral" | "review" | "action" | "good" | "live" | "bad" | "legal" | "closed";

type StateDef = { label: string; tone: Tone };

export const ASSET_STATES = {
  draft: { label: "Nháp", tone: "neutral" },
  submitted: { label: "Đã nộp", tone: "review" },
  legal_review: { label: "Thẩm định pháp lý", tone: "legal" },
  needs_info: { label: "Cần bổ sung", tone: "action" },
  listing_review: { label: "Chờ duyệt niêm yết", tone: "review" },
  approved: { label: "Đã duyệt niêm yết", tone: "good" },
  offering: { label: "Đang chào bán", tone: "live" },
  operating: { label: "Đang vận hành", tone: "good" },
  offering_failed: { label: "Chào bán không đạt", tone: "bad" },
  liquidating: { label: "Đang thanh lý", tone: "action" },
  closed: { label: "Đã đóng", tone: "closed" },
  rejected: { label: "Từ chối", tone: "bad" },
} satisfies Record<string, StateDef>;
export type AssetState = keyof typeof ASSET_STATES;

/** Thứ tự các bước của hồ sơ (máy trạng thái backend), dùng cho thanh tiến trình. */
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
  draft: { label: "Nháp", tone: "neutral" },
  scheduled: { label: "Đã lên lịch", tone: "review" },
  open: { label: "Đang mở", tone: "live" },
  paused: { label: "Tạm dừng", tone: "action" },
  succeeded: { label: "Thành công, chờ phân bổ", tone: "good" },
  settled: { label: "Đã phân bổ token", tone: "good" },
  failed: { label: "Không đạt soft cap, hoàn tiền", tone: "bad" },
  cancelled: { label: "Đã hủy, hoàn tiền", tone: "bad" },
} satisfies Record<string, StateDef>;
export type OfferingState = keyof typeof OFFERING_STATES;

export const KYC_STATES = {
  none: { label: "Chưa định danh", tone: "neutral" },
  pending: { label: "eKYC chờ duyệt", tone: "review" },
  tier1: { label: "Cấp 1, cơ bản", tone: "good" },
  tier2: { label: "Cấp 2, chuyên nghiệp", tone: "good" },
  expired: { label: "KYC hết hạn", tone: "action" },
  suspended: { label: "Tạm khóa", tone: "bad" },
} satisfies Record<string, StateDef>;
export type KycState = keyof typeof KYC_STATES;

/** OfferingEscrow.PositionState */
export const SUBSCRIPTION_STATES = {
  None: { label: "Chưa đăng ký", tone: "neutral" },
  Escrowed: { label: "Đã ký quỹ", tone: "review" },
  Held: { label: "Bị giữ, chờ Compliance", tone: "action" },
  Allocated: { label: "Đã nhận token", tone: "good" },
  Refunded: { label: "Đã hoàn tiền", tone: "closed" },
} satisfies Record<string, StateDef>;
export type SubscriptionState = keyof typeof SUBSCRIPTION_STATES;
