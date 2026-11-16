import { formatUnits, parseUnits } from "ethers";

export const TOKEN_DECIMALS = 18;
export const USDC_DECIMALS = 6;

export function toRaw(human: string, decimals: number): string {
  return parseUnits(human.trim() || "0", decimals).toString();
}

export function fromRaw(raw: string, decimals: number, symbol = ""): string {
  try {
    const value = formatUnits(BigInt(raw), decimals);
    return symbol ? `${value} ${symbol}` : value;
  } catch {
    return raw;
  }
}

export function verifyLabel(status: string): string {
  switch (status) {
    case "verified":
      return "Đã khớp";
    case "mismatch":
      return "Không khớp";
    case "unavailable":
      return "IPFS không phản hồi";
    default:
      return "Chưa có hash";
  }
}
