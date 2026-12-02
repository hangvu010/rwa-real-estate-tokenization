import { formatUnits, parseUnits } from "ethers";

export const TOKEN_DECIMALS = 18;
export const USDC_DECIMALS = 6;

export function toRaw(human: string, decimals: number): string {
  return parseUnits(human.trim().replace(",", ".") || "0", decimals).toString();
}

export function fromRaw(raw: string, decimals: number, symbol = ""): string {
  try {
    const value = formatUnits(BigInt(raw), decimals);
    return symbol ? `${value} ${symbol}` : value;
  } catch {
    return raw;
  }
}

/** Human number with Vietnamese grouping: 1.234,5 */
export function amount(raw: string | null | undefined, decimals: number, symbol = ""): string {
  if (raw == null) return "—";
  try {
    const n = Number(formatUnits(BigInt(raw), decimals));
    const text = n.toLocaleString("vi-VN", { maximumFractionDigits: 4 });
    return symbol ? `${text} ${symbol}` : text;
  } catch {
    return raw;
  }
}

export const tokens = (raw: string | null | undefined, symbol = "") => amount(raw, TOKEN_DECIMALS, symbol);
export const usdc = (raw: string | null | undefined, withUnit = true) =>
  amount(raw, USDC_DECIMALS, withUnit ? "USD" : "");

export function shortAddr(addr: string | null | undefined): string {
  if (!addr) return "—";
  return `${addr.slice(0, 6)}…${addr.slice(-4)}`;
}

export const ROLE_LABEL: Record<string, string> = {
  admin: "Quản trị viên",
  compliance: "Bộ phận tuân thủ",
  issuer: "Đơn vị phát hành",
  investor: "Nhà đầu tư",
};

export const SUBTYPE_LABEL: Record<string, string> = {
  apartment: "Căn hộ",
  land: "Đất nền",
  house: "Nhà ở",
  building: "Tòa nhà",
};

export const CONTRACT_LABEL: Record<string, string> = {
  IdentityRegistry: "Hệ thống quản lý danh tính",
  AssetFactory: "Hệ thống phát hành bất động sản",
  AssetToken: "Sổ quản lý cổ phần tài sản",
  MockUSDC: "Hệ thống tiền thanh toán USD",
  Marketplace: "Sàn chuyển nhượng thứ cấp",
  PrimarySale: "Hệ thống mở bán lần đầu",
  DocumentRegistry: "Sổ lưu xác nhận hồ sơ pháp lý",
  RiskAnchor: "Sổ lưu quyết định kiểm soát rủi ro",
};

export const AUDIT_ACTION_LABEL: Record<string, string> = {
  attestDocument: "Ký xác nhận hồ sơ pháp lý",
  acknowledgePurchase: "Xác nhận hồ sơ trước khi mua",
  amlAnchor: "Lưu quyết định xử lý cảnh báo",
  approveMarketPayment: "Cấp phép thanh toán chuyển nhượng",
  approveMarketplace: "Cấp phép niêm yết chuyển nhượng",
  approvePrimarySale: "Cấp phép mở bán lần đầu",
  approveSalePayment: "Cấp phép thanh toán mua lần đầu",
  buyListing: "Mua cổ phần trên sàn chuyển nhượng",
  buyPrimary: "Mua cổ phần đợt mở bán lần đầu",
  cancelListing: "Hủy lệnh bán",
  closeSale: "Đóng đợt mở bán lần đầu",
  createAsset: "Phát hành tài sản bất động sản",
  deleteDraft: "Xóa bản nháp tài sản",
  dividendPayout: "Chi trả cổ tức",
  faucet: "Nhận tiền thử nghiệm",
  forced_transfer: "Thu hồi & chuyển cổ phần bắt buộc",
  freeze: "Cập nhật trạng thái tạm khóa tài khoản",
  list: "Đăng bán cổ phần",
  mint: "Phát hành thêm cổ phần",
  openSale: "Mở bán lần đầu",
  pause: "Tạm dừng / mở lại giao dịch tài sản",
  reconcileChainDb: "Đồng bộ lại dữ liệu hệ thống",
  removeFromWhitelist: "Thu hồi xác minh danh tính",
  revealCccd: "Xem số CCCD (có ghi nhật ký)",
  revealOcrCccd: "Xem số CCCD từ hồ sơ quét",
  setComplianceRules: "Cập nhật quy định đầu tư",
  setForeign: "Cập nhật quốc tịch nhà đầu tư",
  setMetadata: "Cập nhật hồ sơ pháp lý tài sản",
  syncForeignStatus: "Đồng bộ trạng thái quốc tịch",
  transfer: "Chuyển nhượng cổ phần trực tiếp",
  updateValuation: "Cập nhật định giá bất động sản",
  uploadCover: "Cập nhật ảnh đại diện dự án",
};

export const AML_FEATURE_LABEL: Record<string, string> = {
  price_deviation: "Chênh lệch giá so với định giá",
  log_amount: "Quy mô số lượng cổ phần",
  log_cost: "Giá trị giao dịch (USD)",
  hour_of_day: "Khung giờ thực hiện giao dịch",
  day_of_week: "Ngày trong tuần",
  tx_count_1h: "Số giao dịch trong 1 giờ qua",
  tx_count_24h: "Số giao dịch trong 24 giờ qua",
  value_24h_log: "Tổng giá trị giao dịch 24 giờ",
  unique_counterparties_7d: "Số đối tác giao dịch trong 7 ngày",
  wallet_age_hours: "Thời gian hoạt động của tài khoản",
  is_new_wallet: "Tài khoản mới tạo",
  p2p_ratio_7d: "Tỷ lệ chuyển trực tiếp trong 7 ngày",
  near_threshold_count_24h: "Số lệnh sát ngưỡng khai báo (24 giờ)",
  foreign_share_bps: "Tỷ lệ sở hữu nước ngoài hiện tại",
  foreign_headroom_bps: "Mức còn lại so với trần nước ngoài",
  is_market: "Giao dịch trên sàn chuyển nhượng",
  is_p2p: "Chuyển nhượng trực tiếp giữa hai tài khoản",
  cycle2: "Giao dịch qua lại giữa hai tài khoản",
  cycle3: "Giao dịch vòng qua ba tài khoản",
  opposite_pair_24h: "Giao dịch đảo chiều trong 24 giờ",
};

export const AML_RULE_LABEL: Record<string, string> = {
  price_deviation: "Giá giao dịch chênh lệch lớn so với định giá",
  velocity: "Tần suất giao dịch tăng đột biến trong 1 giờ",
  wash: "Dấu hiệu giao dịch vòng qua lại (A → B → A)",
  cycle3: "Dấu hiệu giao dịch vòng qua 3 tài khoản (A → B → C → A)",
  new_wallet_burst: "Tài khoản mới thực hiện dồn dập nhiều giao dịch",
  structuring: "Chia nhỏ nhiều lệnh sát dưới ngưỡng khai báo",
  foreign_cap_edge: "Giao dịch đẩy tỷ lệ sở hữu nước ngoài sát mức trần",
  odd_hour: "Giao dịch thực hiện vào khung giờ bất thường",
  IF: "Điểm bất thường tự động",
};

export const OCR_FIELD_LABEL: Record<string, string> = {
  serial: "Số giấy chứng nhận",
  parcel_number: "Số thửa đất",
  map_sheet: "Tờ bản đồ số",
  area_m2: "Diện tích (m²)",
  area_raw: "Diện tích ghi trên giấy",
  address: "Địa chỉ bất động sản",
  owner: "Chủ sở hữu",
  owner_name: "Chủ sở hữu",
  metadata_sha256: "Mã đối chiếu hồ sơ",
  metadata_sha256_source: "Nguồn đọc mã đối chiếu",
};

export function labelContract(name: string | null | undefined): string {
  if (!name) return "—";
  return CONTRACT_LABEL[name] ?? name;
}

export function labelAuditAction(action: string | null | undefined): string {
  if (!action) return "—";
  return AUDIT_ACTION_LABEL[action] ?? action;
}

export function labelAmlFeature(name: string): string {
  return AML_FEATURE_LABEL[name] ?? name;
}

export function labelAmlRule(code: string, fallback?: string): string {
  return AML_RULE_LABEL[code] ?? (fallback ? friendlyBackendText(fallback) : code);
}

export function labelOcrField(key: string): string {
  return OCR_FIELD_LABEL[key] ?? key;
}

export function verifyLabel(status: string): string {
  switch (status) {
    case "verified":
      return "Đã xác thực khớp";
    case "mismatch":
      return "Hồ sơ chưa khớp";
    case "unavailable":
      return "Kho hồ sơ tạm gián đoạn";
    default:
      return "Chưa có hồ sơ";
  }
}

const REVERTS: [string, string][] = [
  ["0xb12c8f91", "Tài khoản chưa được xác minh danh tính"],
  ["0x4f2a367e", "Tài khoản đang bị tạm khóa"],
  ["0xd93c0665", "Giao dịch tài sản này đang tạm dừng"],
  ["0xe2517d3f", "Tài khoản không có quyền thực hiện thao tác này"],
  ["0x0e4bdb37", "Tài khoản quản trị không thể kiêm nhiệm vai trò nghiệp vụ"],
  ["0xc06a830f", "Chỉ bộ phận tuân thủ mới được phép thực hiện thao tác này"],
  ["0xe450d38c", "Số lượng cổ phần hiện có không đủ"],
  ["0xb99e2ab7", "Số dư USD không đủ để thanh toán"],
  ["0x24033fa7", "Đợt mở bán lần đầu đã đóng"],
  ["0x749b5939", "Số lượng nhập vào không hợp lệ"],
  ["0x521d4ec0", "Bên bán không còn đủ cổ phần"],
  ["0xbe67f4f7", "Vượt hạn mức sở hữu dành cho nhà đầu tư nước ngoài của bất động sản này"],
  ["0xd370acbd", "Bất động sản đã đạt số lượng nhà đầu tư tối đa"],
  ["0xac87f20a", "Cổ phần mua đợt đầu đang trong thời gian hạn chế chuyển nhượng"],
  ["0x91c7d22b", "Thông số quy định đầu tư không hợp lệ"],
  ["0xd9a8a00a", "Tài khoản bên bán đang bị tạm khóa với tài sản này, tạm thời chưa thể giao dịch"],
  ["0xbc15cc62", "Tài khoản bên bán chưa hoàn tất xác minh danh tính, chưa thể mở bán"],
  ["0x56fb86b9", "Tài khoản của bạn đang bị tạm khóa đối với bất động sản này"],
];

/** Clean technical jargon out of dynamic backend strings (errors, notifications, OCR/AML notes). */
export function friendlyBackendText(raw: string): string {
  if (!raw) return "";
  let s = raw.trim();

  // Common whole-message translations from backend services
  if (/tesseract chưa sẵn sàng/i.test(s)) {
    return "Tính năng quét giấy tờ tự động hiện chưa sẵn sàng trên máy chủ. Bạn có thể nhập thông tin thủ công.";
  }
  if (/ipfs node is not running|kubo/i.test(s) && /not running|unavailable|failed|error/i.test(s)) {
    return "Kho lưu trữ hồ sơ pháp lý tạm thời chưa kết nối được. Vui lòng thử lại sau.";
  }
  if (/cannot connect to chain rpc/i.test(s)) {
    return "Hệ thống sổ cái đang tạm gián đoạn kết nối. Vui lòng thử lại sau.";
  }
  if (/đã hết ví lab để cấp/i.test(s)) {
    return "Hệ thống dùng thử hiện đã cấp hết suất tài khoản đăng ký mới. Vui lòng đăng nhập bằng tài khoản có sẵn hoặc đặt lại dữ liệu dùng thử.";
  }
  if (/sai pii_enc_key/i.test(s)) {
    return "Không thể giải mã số CCCD do cấu hình bảo mật thay đổi.";
  }
  if (/sai mạng: cấu hình/i.test(s)) {
    return "Cấu hình kết nối hệ thống sổ cái chưa khớp. Vui lòng kiểm tra và khởi động lại dịch vụ.";
  }
  if (/chưa có đủ chữ ký eip-712/i.test(s)) {
    return "Hồ sơ pháp lý của bất động sản cần được Đơn vị phát hành và Bộ phận tuân thủ ký xác nhận đầy đủ trước khi mở bán.";
  }
  if (/cần ký xác nhận đã đọc hồ sơ pháp lý.*purchaseack/i.test(s)) {
    return "Vui lòng ký xác nhận đã đọc hồ sơ pháp lý đúng số lượng và đơn giá trước khi thanh toán.";
  }
  if (/không đọc được mã qr cccd/i.test(s)) {
    return "Không đọc được mã QR trên thẻ CCCD — hệ thống đã tự động chuyển sang đọc chữ trên ảnh.";
  }
  if (/sai check digit/i.test(s)) {
    return "Dòng mã ở mặt sau CCCD có thể bị mờ — vui lòng kiểm tra lại ngày sinh và số CCCD.";
  }
  if (/sha-256 metadata trong hồ sơ khác/i.test(s)) {
    return "Mã đối chiếu trong tài liệu không khớp với hồ sơ đã đăng ký của bất động sản.";
  }

  // Strip trailing hex revert selectors like [0xbe67f4f7]
  s = s.replace(/\s*\[0x[0-9a-fA-F]{6,}\]/g, "");

  // Phrase-level friendly replacements
  const rules: Array<[RegExp, string]> = [
    [/chữ ký\s*EIP-712\s*đã hết hạn\s*\(deadline\)/gi, "Xác nhận điện tử đã hết hạn, vui lòng ký lại"],
    [/chữ ký\s*ECDSA[^.]*/gi, "Chữ ký xác nhận không hợp lệ, vui lòng thử lại"],
    [/\(valuationPerToken\)/gi, ""],
    [/\(structuring\)/gi, ""],
    [/\(EIP-712(?:\s+PurchaseAck)?\)/gi, ""],
    [/EIP-712/gi, "xác nhận điện tử"],
    [/PurchaseAck/gi, "xác nhận mua"],
    [/DocumentRegistry/gi, "hệ thống xác nhận hồ sơ"],
    [/RiskAnchor/gi, "sổ lưu quyết định rủi ro"],
    [/AssetToken/gi, "cổ phần tài sản"],
    [/IdentityRegistry/gi, "hệ thống quản lý danh tính"],
    [/ISSUER_ROLE/g, "Đơn vị phát hành"],
    [/COMPLIANCE_ROLE/g, "Bộ phận tuân thủ"],
    [/DEFAULT_ADMIN_ROLE/g, "Quản trị viên"],
    [/IPFS\s*\(?Kubo\)?/gi, "kho lưu trữ hồ sơ"],
    [/\bIPFS\b/gi, "kho lưu trữ hồ sơ"],
    [/\bKubo\b/gi, "kho lưu trữ hồ sơ"],
    [/\bMockUSDC\b|\bmUSDC\b/gi, "USD"],
    [/\bwhitelist\s*KYC\b|\bKYC\s*\/\s*whitelist\b/gi, "xác minh danh tính"],
    [/\bwhitelist\s*on-chain\b/gi, "danh sách đã xác minh"],
    [/\bwhitelist\b/gi, "danh sách được duyệt"],
    [/\bmint\b/gi, "phát hành thêm"],
    [/\bon-chain\b/gi, "trên hệ thống"],
    [/\boff-chain\b/gi, "lưu nội bộ"],
    [/\bví lab\b/gi, "tài khoản dùng thử"],
    [/\bmetadataHash\b/gi, "mã đối chiếu hồ sơ"],
    [/\bSHA-256\b/gi, "mã xác thực tài liệu"],
    [/\bfallback\b/gi, "chuyển dự phòng"],
    [/\bcheck digit\b/gi, "mã kiểm tra"],
    [/\bOCR\/MRZ\b/gi, "đọc chữ từ ảnh"],
    [/\bMRZ\b/gi, "mã mặt sau thẻ"],
    [/\bOCR\b/gi, "quét tự động"],
    [/\bTransaction would revert:\s*/gi, "Giao dịch không thể thực hiện: "],
    [/\bTransaction reverted:\s*/gi, "Giao dịch không thành công: "],
  ];
  for (const [re, rep] of rules) {
    s = s.replace(re, rep);
  }
  return s.replace(/\s{2,}/g, " ").trim();
}

/** Format and localize dynamic backend notification titles and bodies cleanly for VI or EN. */
export function formatNotificationText(raw: string, lang: "vi" | "en"): string {
  const cleaned = friendlyBackendText(raw);
  if (lang !== "en" || !cleaned) return cleaned;

  const translatePeriod = (p: string) => p.replace(/Quý\s*([1-4])\s*\/\s*(\d{4})/gi, "Q$1/$2");
  const enPatterns: Array<[RegExp, (...args: string[]) => string]> = [
    // Primary sale (buyer & seller)
    [/^Mua sơ cấp\s+(.+?)\s+thành công$/i, (_, sym) => `Primary purchase of ${sym} succeeded`],
    [/^Đợt bán\s+(.+?)\s+có giao dịch mới$/i, (_, sym) => `New primary sale order for ${sym}`],
    [
      /^Bạn đã mua\s+(.+?)\s+của\s+[«"](.+?)[»"]\s+với giá\s+(.+?)\.?$/i,
      (_, amt, title, cost) => `You purchased ${amt} of “${title}” for ${cost}.`,
    ],
    [
      /^(.+?)\s+đã mua\s+(.+?)\s+của\s+[«"](.+?)[»"]\s+với giá\s+(.+?)\.?$/i,
      (_, buyer, amt, title, cost) => `${buyer} purchased ${amt} of “${title}” for ${cost}.`,
    ],

    // Secondary marketplace (buyer & seller)
    [/^Mua thứ cấp\s+(.+?)\s+thành công$/i, (_, sym) => `Marketplace purchase of ${sym} succeeded`],
    [/^Lệnh bán\s+(.+?)\s+đã được khớp$/i, (_, sym) => `${sym} marketplace listing filled`],
    [
      /^Bạn đã mua\s+(.+?)\s+\(lệnh\s+#(\d+)\)\s+với giá\s+(.+?)\.?$/i,
      (_, amt, id, cost) => `You purchased ${amt} (listing #${id}) for ${cost}.`,
    ],
    [
      /^(.+?)\s+đã mua\s+(.+?)\s+\(lệnh\s+#(\d+)\)\s+với giá\s+(.+?)\.?$/i,
      (_, buyer, amt, id, cost) => `${buyer} purchased ${amt} (listing #${id}) for ${cost}.`,
    ],

    // Dividends
    [
      /^Nhận cổ tức\s+(.+?)\s+\((.+?)\)$/i,
      (_, sym, period) => `Dividend received for ${sym} (${translatePeriod(period)})`,
    ],
    [
      /^Bạn nhận\s+(.+?)\s+từ\s+[«"](.+?)[»"],\s*tương ứng\s+(.+?)\s+\((.+?)%\s+phần hợp lệ\)\s+tại khối\s+#(\d+)\.?$/i,
      (_, usdcAmt, title, tokAmt, pctVal, blk) =>
        `You received ${usdcAmt} from “${title}” for ${tokAmt} (${pctVal}% eligible share) at snapshot #${blk}.`,
    ],

    // Valuation updates
    [/^Định giá mới cho\s+(.+)$/i, (_, sym) => `New valuation for ${sym}`],
    [
      /^[«"](.+?)[»"]\s+được định giá lại:\s*(.+?)\s*→\s*(.+?)\.?$/i,
      (_, title, oldV, newV) =>
        `“${title}” was revalued: ${/^chưa định giá$/i.test(oldV) ? "unvalued" : oldV} → ${newV}.`,
    ],

    // Onboarding & KYC
    [/^Chào mừng bạn đến với RWA Bất động sản$/i, () => "Welcome to RWA Real Estate"],
    [
      /^Tài khoản đã được cấp\s+.+?\s+(0x[0-9a-fA-F]+)\.\s*Hồ sơ KYC đang chờ bộ phận tuân thủ duyệt\.?$/i,
      (_, addr) => `Your account has been assigned wallet ${addr}. Your KYC application is pending Compliance review.`,
    ],
    [/^Hồ sơ KYC mới chờ duyệt$/i, () => "New KYC application pending"],
    [
      /^(.+?)\s+vừa tự đăng ký và nộp hồ sơ KYC\.?$/i,
      (_, who) => `${who} registered and submitted a KYC application.`,
    ],
    [/^(.+?)\s+vừa nộp hồ sơ KYC\.?$/i, (_, who) => `${who} submitted a KYC application.`],
    [/^Hồ sơ KYC đã được duyệt$/i, () => "KYC application approved"],
    [
      /^Ví của bạn đã vào\s+.+?,\s*bạn có thể mua và nhận token\.?$/i,
      () => "Your account is KYC-verified — you can now purchase and receive property tokens.",
    ],
    [/^Hồ sơ KYC bị từ chối$/i, () => "KYC application rejected"],
    [
      /^Bộ phận tuân thủ đã từ chối hồ sơ\.\s*Hãy kiểm tra thông tin và nộp lại\.?$/i,
      () => "Compliance rejected your application. Please review your details and resubmit.",
    ],
    [/^Ví đã bị gỡ khỏi\s+.+$/i, () => "Account verification revoked"],
    [
      /^Bộ phận tuân thủ đã gỡ ví của bạn khỏi\s+.+?;\s*bạn tạm thời không giao dịch được\.?$/i,
      () => "Compliance removed your account from the verified list; trading is temporarily disabled.",
    ],

    // Freeze / Unfreeze / AML Freeze
    [/^Ví bị đóng băng với\s+(.+)$/i, (_, sym) => `Account frozen for ${sym}`],
    [/^Ví được mở băng với\s+(.+)$/i, (_, sym) => `Account unfrozen for ${sym}`],
    [
      /^Bộ phận tuân thủ đã đóng băng ví của bạn với tài sản\s+[«"](.+?)[»"]\.?$/i,
      (_, title) => `Compliance froze your account for property “${title}”.`,
    ],
    [
      /^Bộ phận tuân thủ đã đóng băng ví của bạn sau cảnh báo AML\s+#(\d+)\.?$/i,
      (_, id) => `Compliance froze your account following AML alert #${id}.`,
    ],
    [
      /^Ví của bạn đã giao dịch lại được với tài sản\s+[«"](.+?)[»"]\.?$/i,
      (_, title) => `Your account can now trade property “${title}” again.`,
    ],

    // Forced transfer
    [/^Chuyển giao cưỡng chế\s+(.+)$/i, (_, sym) => `Forced recovery transfer for ${sym}`],
    [/^Nhận chuyển giao cưỡng chế\s+(.+)$/i, (_, sym) => `Received forced recovery transfer for ${sym}`],
    [
      /^Bộ phận tuân thủ đã chuyển\s+(.+?)\s+khỏi ví của bạn\.\s*Lý do:\s*(.+)$/i,
      (_, amt, reason) => `Compliance transferred ${amt} from your account. Reason: ${reason}`,
    ],
    [
      /^Ví của bạn nhận\s+(.+?)\s+theo quyết định của bộ phận tuân thủ\.\s*Lý do:\s*(.+)$/i,
      (_, amt, reason) => `Your account received ${amt} by Compliance decision. Reason: ${reason}`,
    ],

    // Legal deed signing
    [/^(.+?):\s*hồ sơ chờ thẩm định$/i, (_, sym) => `${sym}: legal deed pending review`],
    [/^(.+?):\s*Compliance đã ký thẩm định$/i, (_, sym) => `${sym}: Compliance countersigned deed`],
    [
      /^Issuer đã ký\s+.+?\s+tệp\s+(.+?)\.\s*Hãy kiểm tra và ký thẩm định\.?$/i,
      (_, file) => `Issuer digitally signed ${file}. Please review and countersign.`,
    ],
    [
      /^Tệp\s+(.+?)\s+đã đủ chữ ký Issuer \+ Compliance\.?$/i,
      (_, file) => `${file} now carries both Issuer and Compliance signatures.`,
    ],
  ];

  for (const [re, fmt] of enPatterns) {
    const m = cleaned.match(re);
    if (m) return fmt(...m);
  }
  return translatePeriod(cleaned);
}

export function friendlyError(err: unknown): string {
  const text = err instanceof Error ? err.message : String(err);
  const lower = text.toLowerCase();
  for (const [sel, label] of REVERTS) if (lower.includes(sel)) return label;
  if (lower.includes("is below listed") || lower.includes("insufficient")) return "Số dư không đủ để thực hiện giao dịch";
  if (lower.includes("requires role")) return "Tài khoản của bạn không có quyền thực hiện thao tác này";
  if (lower.includes("failed to fetch")) return "Không thể kết nối đến máy chủ. Vui lòng thử lại sau.";
  if (lower.includes("invalid fixednumber") || lower.includes("invalid_argument") || lower.includes("numeric_fault"))
    return "Số lượng hoặc đơn giá nhập vào không hợp lệ";
  if (text.trim().startsWith("{") || text.trim().startsWith("[")) return "Hệ thống gặp lỗi không xác định, vui lòng thử lại";
  const cleaned = friendlyBackendText(text);
  return cleaned.length > 180 ? `${cleaned.slice(0, 180)}…` : cleaned;
}

/** Basis points to a Vietnamese percent: 3000 -> "30%", 1250 -> "12,5%". */
export function pct(bps: number): string {
  return `${(bps / 100).toLocaleString("vi-VN", { maximumFractionDigits: 2 })}%`;
}

/** Seconds to a short Vietnamese duration: 0 -> "Không khóa", 90000 -> "1 ngày 1 giờ". */
export function duration(seconds: number): string {
  if (!seconds) return "Không áp dụng";
  const parts: string[] = [];
  const units: [number, string][] = [
    [86400, "ngày"],
    [3600, "giờ"],
    [60, "phút"],
    [1, "giây"],
  ];
  let left = seconds;
  for (const [size, label] of units) {
    const n = Math.floor(left / size);
    if (n > 0) parts.push(`${n} ${label}`);
    left -= n * size;
    if (parts.length === 2) break;
  }
  return parts.join(" ");
}

/** Split locale-aware date and HH:mm:ss time for compact 2-line table cells. */
export function dateParts(unix: number, lang: "vi" | "en" = "vi"): { date: string; time: string } {
  if (!unix) return { date: "—", time: "" };
  const d = new Date(unix * 1000);
  const date =
    lang === "en"
      ? d.toLocaleString("en-US", { month: "short", day: "2-digit", year: "numeric" })
      : d.toLocaleString("vi-VN", { day: "2-digit", month: "2-digit", year: "numeric" });
  const time = d.toLocaleTimeString(lang === "en" ? "en-US" : "vi-VN", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
  return { date, time };
}

/** Unix seconds to locale-aware date + time with seconds (consistent across VI & EN). */
export function dateTime(unix: number, lang: "vi" | "en" = "vi"): string {
  if (!unix) return "—";
  const { date, time } = dateParts(unix, lang);
  return `${date}, ${time}`;
}

/** ISO timestamp from the API (UTC, with or without Z) shown in the user's locale. */
export function isoTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const normalized = /[zZ]|[+-]\d{2}:\d{2}$/.test(iso) ? iso : `${iso}Z`;
  const d = new Date(normalized);
  if (isNaN(d.getTime())) return iso;
  return d.toLocaleString("vi-VN", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
}
