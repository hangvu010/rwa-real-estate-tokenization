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
  amount(raw, USDC_DECIMALS, withUnit ? "mUSDC" : "");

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

export const SUBTYPE_LABEL: Record<string, string> = {
  apartment: "Căn hộ",
  land: "Đất nền",
  house: "Nhà",
  building: "Tòa nhà",
  shophouse: "Nhà phố thương mại",
};

export function verifyLabel(status: string): string {
  switch (status) {
    case "verified":
      return "Đã khớp";
    case "mismatch":
      return "Không khớp";
    case "unavailable":
      return "IPFS không phản hồi";
    default:
      return "Chưa có hồ sơ";
  }
}

const REVERTS: [string, string][] = [
  ["0xb12c8f91", "Ví chưa được KYC / whitelist"],
  ["0x4f2a367e", "Ví đang bị đóng băng"],
  ["0xd93c0665", "Token đang tạm dừng"],
  ["0xe2517d3f", "Ví không có quyền thực hiện"],
  ["0x0e4bdb37", "Ví quản trị không được giữ vai trò nghiệp vụ"],
  ["0xc06a830f", "Chỉ ví tuân thủ được thực hiện"],
  // ERC20InsufficientBalance(sender, balance, needed): raised by MockUSDC as well as the asset token,
  // so the generic wording must not claim it is the asset token (S5 leftover).
  ["0xe450d38c", "Số dư không đủ (token hoặc mUSDC)"],
  ["0xb99e2ab7", "Số dư mUSDC không đủ"],
  ["0x24033fa7", "Đợt bán đã đóng"],
  ["0x749b5939", "Số lượng không hợp lệ"],
  ["0x521d4ec0", "Bên bán không đủ token"],
  ["0xbe67f4f7", "Vượt trần sở hữu của người nước ngoài đối với tài sản này"],
  ["0xd370acbd", "Tài sản đã đủ số người nắm giữ tối đa"],
  ["0xac87f20a", "Token mua sơ cấp đang trong thời gian khóa, chưa được chuyển"],
  ["0x91c7d22b", "Thông số luật không hợp lệ"],
  ["0xd9a8a00a", "Ví bên bán đang bị đóng băng với tài sản này, đợt bán tạm thời không giao dịch được"],
  ["0xbc15cc62", "Ví bên bán chưa được KYC / whitelist, không thể mở đợt bán"],
  ["0x56fb86b9", "Ví của bạn đang bị đóng băng với tài sản này"],
];

export function friendlyError(err: unknown): string {
  const text = err instanceof Error ? err.message : String(err);
  const lower = text.toLowerCase();
  for (const [sel, label] of REVERTS) if (lower.includes(sel)) return label;
  if (lower.includes("is below listed") || lower.includes("insufficient")) return "Số dư không đủ";
  if (lower.includes("requires role")) return "Vai trò của bạn không được phép thao tác này";
  if (lower.includes("failed to fetch")) return "Không kết nối được máy chủ";
  // ethers parseUnits on a bad number ("abc", "1..2", too many decimals).
  if (lower.includes("invalid fixednumber") || lower.includes("invalid_argument") || lower.includes("numeric_fault"))
    return "Số lượng không hợp lệ";
  if (text.trim().startsWith("{") || text.trim().startsWith("[")) return "Máy chủ trả về lỗi không xác định";
  return text.length > 160 ? `${text.slice(0, 160)}…` : text;
}

/** Basis points to a Vietnamese percent: 3000 -> "30%", 1250 -> "12,5%". */
export function pct(bps: number): string {
  return `${(bps / 100).toLocaleString("vi-VN", { maximumFractionDigits: 2 })}%`;
}

/** Seconds to a short Vietnamese duration: 0 -> "Không khóa", 90000 -> "1 ngày 1 giờ". */
export function duration(seconds: number): string {
  if (!seconds) return "Không khóa";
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

/** Unix seconds to dd/mm/yyyy hh:mm (local time). */
export function dateTime(unix: number): string {
  return new Date(unix * 1000).toLocaleString("vi-VN", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** ISO timestamp from the API (UTC, with or without Z) shown in the user's locale. */
export function isoTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const normalized = /[zZ]|[+-]\d{2}:\d{2}$/.test(iso) ? iso : `${iso}Z`;
  const d = new Date(normalized);
  if (isNaN(d.getTime())) return iso;
  return d.toLocaleString("vi-VN", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

