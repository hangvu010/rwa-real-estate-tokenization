import { formatUnits } from "ethers";
export { TOKEN_DECIMALS, USDC_DECIMALS, pct, shortAddr, tokens, usdc } from "@/lib/format";

/** Format raw bigint string without locale thousands separators so inputs can parse it cleanly. */
export function formatUnitsSafe(raw: string, decimals: number): string {
  try {
    const str = formatUnits(BigInt(raw), decimals);
    return str.includes(".") ? str.replace(/\.?0+$/, "") : str;
  } catch {
    return raw;
  }
}
