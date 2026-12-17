import { formatUnits, parseUnits } from "ethers";
import type { AppLang } from "@/i18n/translations";

export const TOKEN_DECIMALS = 18;
export const USDC_DECIMALS = 6;

function currentLang(lang?: AppLang): AppLang {
  if (lang) return lang;
  if (typeof window === "undefined") return "vi";
  try {
    return window.localStorage.getItem("rwa_platform_lang") === "en" ? "en" : "vi";
  } catch {
    return "vi";
  }
}

function localeFor(lang?: AppLang): string {
  return currentLang(lang) === "en" ? "en-US" : "vi-VN";
}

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

/** Human number formatted for the active locale. */
export function amount(raw: string | null | undefined, decimals: number, symbol = "", lang?: AppLang): string {
  if (raw == null) return "—";
  try {
    const n = Number(formatUnits(BigInt(raw), decimals));
    const text = n.toLocaleString(localeFor(lang), { maximumFractionDigits: 4 });
    return symbol ? `${text} ${symbol}` : text;
  } catch {
    return raw;
  }
}

export const tokens = (raw: string | null | undefined, symbol = "", lang?: AppLang) =>
  amount(raw, TOKEN_DECIMALS, symbol, lang);
export const usdc = (raw: string | null | undefined, withUnit = true, lang?: AppLang) =>
  amount(raw, USDC_DECIMALS, withUnit ? "mUSDC" : "", lang);

export function shortAddr(addr: string | null | undefined): string {
  if (!addr) return "—";
  return `${addr.slice(0, 6)}…${addr.slice(-4)}`;
}

export const ROLE_LABEL: Record<string, string> = {
  admin: "Quản trị",
  compliance: "Tuân thủ",
  issuer: "Phát hành",
  investor: "Nhà đầu tư",
  appraiser: "Thẩm định viên",
  property_manager: "Quản lý vận hành",
  auditor: "Kiểm toán",
};

const ROLE_LABELS_I18N: Record<string, { vi: string; en: string }> = {
  admin: { vi: "Quản trị", en: "Admin" },
  compliance: { vi: "Tuân thủ", en: "Compliance" },
  issuer: { vi: "Phát hành", en: "Issuer" },
  investor: { vi: "Nhà đầu tư", en: "Investor" },
  appraiser: { vi: "Thẩm định viên", en: "Appraiser" },
  property_manager: { vi: "Quản lý vận hành", en: "Property Manager" },
  auditor: { vi: "Kiểm toán", en: "Auditor" },
  system: { vi: "Hệ thống", en: "System" },
};

export function roleLabel(role: string, lang?: AppLang): string {
  const entry = ROLE_LABELS_I18N[role];
  return entry ? entry[currentLang(lang)] : role;
}

export const SUBTYPE_LABEL: Record<string, string> = {
  apartment: "Căn hộ",
  townhouse: "Nhà phố",
  land: "Đất nền",
  house: "Nhà ở",
  office: "Văn phòng",
  building: "Tòa nhà",
  shophouse: "Nhà phố thương mại",
};

const SUBTYPE_LABELS_I18N: Record<string, { vi: string; en: string }> = {
  apartment: { vi: "Căn hộ", en: "Apartment" },
  townhouse: { vi: "Nhà phố", en: "Townhouse" },
  land: { vi: "Đất nền", en: "Land" },
  house: { vi: "Nhà ở", en: "House" },
  office: { vi: "Văn phòng", en: "Office" },
  building: { vi: "Tòa nhà", en: "Building" },
  shophouse: { vi: "Nhà phố thương mại", en: "Shophouse" },
};

export function subtypeLabel(subtype: string, lang?: AppLang): string {
  const entry = SUBTYPE_LABELS_I18N[subtype];
  return entry ? entry[currentLang(lang)] : subtype;
}

export function verifyLabel(status: string, lang?: AppLang): string {
  const l = currentLang(lang);
  switch (status) {
    case "verified":
      return l === "en" ? "Verified" : "Đã xác thực";
    case "mismatch":
      return l === "en" ? "Mismatch" : "Không khớp";
    case "unavailable":
      return l === "en" ? "Storage unavailable" : "Kho lưu trữ tạm gián đoạn";
    default:
      return l === "en" ? "No document" : "Chưa có hồ sơ";
  }
}

const REVERTS: Array<[string, { vi: string; en: string }]> = [
  ["0xb12c8f91", { vi: "Tài khoản chưa được xác minh KYC", en: "Account is not KYC verified" }],
  ["0x4f2a367e", { vi: "Tài khoản đang bị tạm khóa", en: "Account is frozen" }],
  ["0xd93c0665", { vi: "Tài sản đang tạm dừng giao dịch", en: "Trading is currently paused for this property" }],
  ["0xe2517d3f", { vi: "Tài khoản không có quyền thực hiện thao tác này", en: "Your account is not permitted to perform this action" }],
  ["0x0e4bdb37", { vi: "Tài khoản quản trị không thể giữ vai trò nghiệp vụ", en: "Admin accounts cannot hold operational roles" }],
  ["0xc06a830f", { vi: "Chỉ bộ phận Tuân thủ mới được thực hiện thao tác này", en: "Only Compliance can perform this action" }],
  ["0xe450d38c", { vi: "Số dư không đủ (token hoặc mUSDC)", en: "Insufficient balance (tokens or mUSDC)" }],
  ["0xb99e2ab7", { vi: "Số dư mUSDC không đủ", en: "Insufficient mUSDC balance" }],
  ["0x24033fa7", { vi: "Đợt chào bán đã đóng", en: "Offering is closed" }],
  ["0x749b5939", { vi: "Số lượng không hợp lệ", en: "Invalid amount" }],
  ["0x521d4ec0", { vi: "Bên bán không đủ số lượng token", en: "Seller does not hold enough tokens" }],
  ["0xbe67f4f7", { vi: "Vượt giới hạn sở hữu của nhà đầu tư nước ngoài đối với tài sản này", en: "Exceeds the foreign ownership cap for this property" }],
  ["0xd370acbd", { vi: "Tài sản đã đạt số lượng nhà đầu tư nắm giữ tối đa", en: "This property has reached its maximum number of investors" }],
  ["0xac87f20a", { vi: "Token đang trong thời gian khóa chuyển nhượng", en: "Tokens are still within their lockup period" }],
  ["0x91c7d22b", { vi: "Thông số quy tắc tuân thủ không hợp lệ", en: "Invalid compliance rule parameters" }],
  ["0xd9a8a00a", { vi: "Tài khoản bên bán đang bị tạm khóa với tài sản này", en: "Seller's account is frozen for this property" }],
  ["0xbc15cc62", { vi: "Tài khoản bên bán chưa được xác minh KYC", en: "Seller's account is not KYC verified" }],
  ["0x56fb86b9", { vi: "Tài khoản của bạn đang bị tạm khóa đối với tài sản này", en: "Your account is frozen for this property" }],
];

export function friendlyError(err: unknown, lang?: AppLang): string {
  const l = currentLang(lang);
  const text = err instanceof Error ? err.message : String(err);
  const lower = text.toLowerCase();
  for (const [sel, label] of REVERTS) {
    if (lower.includes(sel)) return label[l];
  }
  if (lower.includes("is below listed") || lower.includes("insufficient")) {
    return l === "en" ? "Insufficient balance" : "Số dư không đủ";
  }
  if (lower.includes("requires role")) {
    return l === "en" ? "Your role does not have permission for this action" : "Vai trò của bạn không có quyền thực hiện thao tác này";
  }
  if (lower.includes("failed to fetch")) {
    return l === "en" ? "Unable to reach the server" : "Không thể kết nối máy chủ";
  }
  if (lower.includes("invalid fixednumber") || lower.includes("invalid_argument") || lower.includes("numeric_fault")) {
    return l === "en" ? "Invalid number format" : "Số lượng không hợp lệ";
  }
  if (text.trim().startsWith("{") || text.trim().startsWith("[")) {
    return l === "en" ? "Unexpected server error" : "Máy chủ trả về lỗi không xác định";
  }
  return text.length > 160 ? `${text.slice(0, 160)}…` : text;
}

/** Basis points to a formatted percent: 3000 -> "30%", 1250 -> "12,5%" / "12.5%". */
export function pct(bps: number, lang?: AppLang): string {
  return `${(bps / 100).toLocaleString(localeFor(lang), { maximumFractionDigits: 2 })}%`;
}

/** Seconds to a concise duration: 0 -> "Không khóa" / "No lockup", 90000 -> "1 ngày 1 giờ" / "1d 1h". */
export function duration(seconds: number, lang?: AppLang): string {
  const l = currentLang(lang);
  if (!seconds) return l === "en" ? "No lockup" : "Không khóa";
  const parts: string[] = [];
  const units: [number, string, string][] = [
    [86400, "ngày", "days"],
    [3600, "giờ", "hrs"],
    [60, "phút", "min"],
    [1, "giây", "sec"],
  ];
  let left = seconds;
  for (const [size, viLabel, enLabel] of units) {
    const n = Math.floor(left / size);
    if (n > 0) parts.push(`${n} ${l === "en" ? enLabel : viLabel}`);
    left -= n * size;
    if (parts.length === 2) break;
  }
  return parts.join(" ");
}

/** Unix seconds to local date/time in active locale. */
export function dateTime(unix: number, lang?: AppLang): string {
  return new Date(unix * 1000).toLocaleString(localeFor(lang), {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** ISO timestamp from the API (UTC, with or without Z) shown in the user's locale. */
export function isoTime(iso: string | null | undefined, lang?: AppLang): string {
  if (!iso) return "—";
  const normalized = /[zZ]|[+-]\d{2}:\d{2}$/.test(iso) ? iso : `${iso}Z`;
  const d = new Date(normalized);
  if (isNaN(d.getTime())) return iso;
  return d.toLocaleString(localeFor(lang), {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}
