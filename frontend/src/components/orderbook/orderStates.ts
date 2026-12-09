import { parseUnits } from "ethers";
import type { Tone } from "@/components/ds/states";

export const E18 = BigInt("1000000000000000000");
export const BPS = BigInt(10_000);

export const ORDER_STATUS_TONE: Record<string, Tone> = {
  open: "live",
  partially_filled: "review",
  filled: "good",
  expired: "closed",
  cancelled: "neutral",
  halted: "action",
};

export const ORDER_STATUS_I18N_KEY: Record<string, string> = {
  open: "trading.status.open",
  partially_filled: "trading.status.partially_filled",
  filled: "trading.status.filled",
  expired: "trading.status.expired",
  cancelled: "trading.status.cancelled",
  halted: "trading.status.halted",
};

export const ORDER_ERROR_I18N_KEY: Record<string, string> = {
  insufficient_allowance: "trading.err.insufficient_allowance",
  insufficient_balance: "trading.err.insufficient_balance",
  tokens_locked: "trading.err.tokens_locked",
  trading_paused: "trading.err.trading_paused",
  enforced_pause: "trading.err.enforced_pause",
  price_outside_band: "trading.err.price_outside_band",
  oracle_expired: "trading.err.oracle_expired",
  oracle_flagged: "trading.err.oracle_flagged",
  not_foreign_resident: "trading.err.not_foreign_resident",
  foreign_cap_exceeded: "trading.err.foreign_cap_exceeded",
  max_holders_reached: "trading.err.max_holders_reached",
  order_expired: "trading.err.order_expired",
  order_cancelled: "trading.err.order_cancelled",
  invalid_nonce: "trading.err.invalid_nonce",
  nonce_invalidated: "trading.err.nonce_invalidated",
  invalid_signature: "trading.err.invalid_signature",
  not_verified: "trading.err.not_verified",
  account_frozen: "trading.err.account_frozen",
  settle_reverted: "trading.err.settle_reverted",
};

/** Parse a human decimal input string into raw integer units, returning null when invalid or <= 0. */
export function tryParseRaw(human: string, decimals: number): bigint | null {
  const clean = human.trim().replace(",", ".");
  if (!clean || !/^\d+(\.\d+)?$/.test(clean)) return null;
  try {
    const val = parseUnits(clean, decimals);
    return val > BigInt(0) ? val : null;
  } catch {
    return null;
  }
}

/** Quote settlement breakdown matching OrderSettlement.quoteSettlement. */
export function quoteOrder(
  amountRaw: bigint,
  priceRaw: bigint,
  feeBps: number,
  taxBps: number,
): { costRaw: bigint; feeRaw: bigint; taxRaw: bigint; sellerProceedsRaw: bigint } {
  const costRaw = (amountRaw * priceRaw) / E18;
  const feeRaw = (costRaw * BigInt(feeBps)) / BPS;
  const taxRaw = (costRaw * BigInt(taxBps)) / BPS;
  const deducted = feeRaw + taxRaw;
  const sellerProceedsRaw = costRaw > deducted ? costRaw - deducted : BigInt(0);
  return { costRaw, feeRaw, taxRaw, sellerProceedsRaw };
}

/** Total mUSDC value at an orderbook level: (remainingRaw * priceRaw) / 1e18. */
export function levelTotalRaw(remainingRaw: string, priceRaw: string): string {
  try {
    return ((BigInt(remainingRaw) * BigInt(priceRaw)) / E18).toString();
  } catch {
    return "0";
  }
}
