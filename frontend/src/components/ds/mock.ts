/**
 * Dữ liệu mẫu cho trang xem trước hệ thiết kế. Không phải tài sản thật; địa chỉ dùng tên
 * phường/xã sau sắp xếp đơn vị hành chính 2025. Đơn vị tiền: mUSDC, giá mặc định 50 mUSDC/token.
 */
import type { AssetState, KycState, OfferingState, SubscriptionState } from "./states";

export type MockAsset = {
  id: string;
  name: string;
  kind: string;
  address: string;
  parcel: string;
  valuation: number | null;
  state: AssetState;
  stoppedAt?: AssetState;
  next: string;
  handler: string;
  updated: string;
};

export const ASSETS: MockAsset[] = [
  { id: "LSR-02", name: "Căn hộ 2PN Lam Sơn Residence, B-1207", kind: "Căn hộ", address: "Phường An Khánh, TP. Hồ Chí Minh", parcel: "Thửa 128, tờ bản đồ 42", valuation: 168000, state: "offering", next: "Đợt 1 đóng 22/12/2026", handler: "Hệ thống", updated: "2026-12-07" },
  { id: "KMA-04", name: "Nhà phố 4 tầng Kim Mã", kind: "Nhà phố", address: "Phường Giảng Võ, Hà Nội", parcel: "Thửa 56, tờ bản đồ 7", valuation: 412000, state: "operating", next: "Báo cáo thu chi tháng 11", handler: "Quản lý vận hành", updated: "2026-12-05" },
  { id: "BDG-11", name: "Shophouse Bạch Đằng", kind: "Nhà phố thương mại", address: "Phường Hải Châu, Đà Nẵng", parcel: "Thửa 311, tờ bản đồ 19", valuation: 236000, state: "listing_review", next: "Admin duyệt khóa 2 qua multisig", handler: "Admin", updated: "2026-12-06" },
  { id: "TMY-07", name: "Căn hộ 3PN Riverside Tân Mỹ", kind: "Căn hộ", address: "Phường Tân Mỹ, TP. Hồ Chí Minh", parcel: "Thửa 902, tờ bản đồ 3", valuation: 198500, state: "spv_setup", next: "Đăng ký biến động sang tên SPV", handler: "Pháp lý", updated: "2026-12-04" },
  { id: "CGY-03", name: "Căn hộ dịch vụ Dịch Vọng", kind: "Căn hộ dịch vụ", address: "Phường Cầu Giấy, Hà Nội", parcel: "Thửa 47, tờ bản đồ 12", valuation: null, state: "valuation", next: "Chờ thẩm định viên thứ hai ký", handler: "Thẩm định viên", updated: "2026-12-07" },
  { id: "ECP-01", name: "Căn hộ 1PN Ecopark Sky Oasis", kind: "Căn hộ", address: "Xã Nghĩa Trụ, Hưng Yên", parcel: "Thửa 15, tờ bản đồ 88", valuation: null, state: "submitted", next: "Compliance nhận hồ sơ", handler: "Compliance", updated: "2026-12-07" },
  { id: "TUY-02", name: "Kho xưởng Tân Uyên", kind: "Kho xưởng", address: "Phường Tân Uyên, TP. Hồ Chí Minh", parcel: "Thửa 1204, tờ bản đồ 31", valuation: null, state: "needs_info", stoppedAt: "legal_review", next: "Tên chủ sở hữu trên GCN khác hồ sơ KYB", handler: "Bạn", updated: "2026-12-03" },
  { id: "BDI-01", name: "Biệt thự Bãi Dài", kind: "Biệt thự", address: "Xã Cam Lâm, Khánh Hòa", parcel: "Chưa nhập", valuation: null, state: "draft", next: "Tải Giấy chứng nhận", handler: "Bạn", updated: "2026-12-08" },
  { id: "NTR-05", name: "Đất nền Nhơn Trạch", kind: "Đất ở", address: "Xã Nhơn Trạch, Đồng Nai", parcel: "Thửa 733, tờ bản đồ 25", valuation: null, state: "rejected", stoppedAt: "legal_review", next: "Đang thế chấp, chưa có văn bản giải chấp", handler: "Compliance", updated: "2026-11-28" },
];

export const ASSET_GROUPS: { key: string; label: string; states: AssetState[] | null }[] = [
  { key: "all", label: "Tất cả", states: null },
  { key: "mine", label: "Cần bạn xử lý", states: ["draft", "needs_info"] },
  { key: "review", label: "Đang thẩm định", states: ["submitted", "legal_review", "valuation", "spv_setup", "listing_review"] },
  { key: "live", label: "Chào bán và vận hành", states: ["approved", "offering", "operating"] },
  { key: "closed", label: "Đã đóng", states: ["rejected", "withdrawn"] },
];

/** Đợt chào bán 1 của Lam Sơn B-1207. Mọi con số dưới đây suy ra từ nhau. */
export const OFFERING = (() => {
  const price = 50;
  const valuation = 168000;
  const maxSupply = valuation / price; // 3.360 token
  const offeredBps = 8000; // chào bán 80%, chủ tài sản giữ 20%
  const offeredTokens = (maxSupply * offeredBps) / 10000; // 2.688
  const retainedTokens = maxSupply - offeredTokens; // 672
  const hardCap = offeredTokens * price; // 134.400
  const softCap = hardCap * 0.6; // 80.640
  const soldTokens = 1925;
  const raised = soldTokens * price; // 96.250
  return {
    id: "LSR-02 / Đợt 1",
    state: "soft_cap_reached" as OfferingState,
    price,
    valuation,
    maxSupply,
    offeredTokens,
    retainedTokens,
    hardCap,
    softCap,
    soldTokens,
    raised,
    investors: 41,
    opens: "2026-11-24",
    closes: "2026-12-22",
    cancelUntil: "2026-12-20",
    lockupMonths: 12,
    feeBps: 150,
    minTokens: 2,
    tier1Max: 200,
    tier2Max: 800,
    foreignOnly: false,
  };
})();

export type MockSubscription = { who: string; kyc: KycState; tokens: number; at: string; state: SubscriptionState; foreign: boolean };
export const SUBSCRIPTIONS: MockSubscription[] = [
  { who: "Nguyễn T. Minh Anh", kyc: "tier2", tokens: 600, at: "07/12/2026 21:14", state: "escrowed", foreign: false },
  { who: "Trần Q. Huy", kyc: "tier1", tokens: 200, at: "07/12/2026 18:02", state: "escrowed", foreign: false },
  { who: "Kim Ji-woo", kyc: "tier1", tokens: 120, at: "07/12/2026 09:41", state: "escrowed", foreign: true },
  { who: "Lê H. Phương", kyc: "tier1", tokens: 40, at: "06/12/2026 22:30", state: "withdrawn", foreign: false },
  { who: "Phạm V. Đức", kyc: "expired", tokens: 80, at: "06/12/2026 15:05", state: "held", foreign: false },
  { who: "Đỗ T. Ngọc Hân", kyc: "tier1", tokens: 15, at: "06/12/2026 08:47", state: "escrowed", foreign: false },
];

export const RENT = {
  monthly: 560,
  gross: 6720,
  lines: [
    { label: "Tiền thuê thu được (12 tháng)", value: 6720 },
    { label: "Phí quản lý vận hành 10%", value: -672 },
    { label: "Bảo trì và sửa chữa", value: -230 },
    { label: "Bảo hiểm, phí quản lý tòa nhà", value: -310 },
    { label: "Trích quỹ dự phòng trống phòng 4%", value: -269 },
  ],
};
export const RENT_NET = RENT.lines.reduce((a, l) => a + l.value, 0);
