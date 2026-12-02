"use client";

import { AlertTriangle, Calculator, Clock, ShieldAlert } from "lucide-react";
import { TOKEN_DECIMALS, duration, pct, toRaw, tokens, usdc } from "@/lib/format";

const ONE_TOKEN = BigInt("1000000000000000000");
const BPS = BigInt(10000);

type Props = {
  amountInput: string;
  pricePerTokenRaw: string;
  symbol: string;
  availableRaw: string;
  usdcBalanceRaw: string | null;
  totalSupplyRaw?: string | null;
  foreignCapBps?: number | null;
  foreignHeldRaw?: string | null;
  isForeignBuyer?: boolean | null;
  lockupSeconds?: number | null;
  compact?: boolean;
};

export function PurchaseCalculator({
  amountInput,
  pricePerTokenRaw,
  symbol,
  availableRaw,
  usdcBalanceRaw,
  totalSupplyRaw,
  foreignCapBps,
  foreignHeldRaw,
  isForeignBuyer,
  lockupSeconds,
  compact = false,
}: Props) {
  const trimmed = amountInput.trim();
  if (!trimmed) return null;

  let qtyRaw: bigint;
  try {
    qtyRaw = BigInt(toRaw(trimmed, TOKEN_DECIMALS));
  } catch {
    return null;
  }
  if (qtyRaw <= BigInt(0)) return null;

  const priceRaw = BigInt(pricePerTokenRaw || "0");
  const costRaw = (qtyRaw * priceRaw) / ONE_TOKEN;
  const available = BigInt(availableRaw || "0");
  const exceedsInventory = qtyRaw > available;

  const balance = usdcBalanceRaw != null ? BigInt(usdcBalanceRaw) : null;
  const insufficientFunds = balance != null && balance < costRaw;
  const remainingUsdc = balance != null ? balance - costRaw : null;

  const supply = totalSupplyRaw ? BigInt(totalSupplyRaw) : BigInt(0);
  const sharePctText =
    supply > BigInt(0)
      ? `${(Number((qtyRaw * BigInt(1000000)) / supply) / 10000).toLocaleString("vi-VN", {
          maximumFractionDigits: 2,
        })}%`
      : null;

  let projectedForeignBps: number | null = null;
  let exceedsForeignCap = false;
  if (isForeignBuyer && foreignCapBps && foreignCapBps > 0 && supply > BigInt(0) && foreignHeldRaw != null) {
    projectedForeignBps = Number(((BigInt(foreignHeldRaw) + qtyRaw) * BPS) / supply);
    exceedsForeignCap = projectedForeignBps > foreignCapBps;
  }

  return (
    <div
      className={`rounded-xl border text-left ${
        insufficientFunds || exceedsInventory || exceedsForeignCap
          ? "border-[#A63A3A]/30 bg-[#FBF4F3]"
          : "border-[#1B2A24]/12 bg-[#F8F6F1]"
      } ${compact ? "mt-2 px-3 py-2.5 text-[12px]" : "mt-3 px-3.5 py-3 text-[12.5px]"}`}
    >
      <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
        <span className="inline-flex shrink-0 items-center gap-1.5 font-semibold text-[#1B2A24] whitespace-nowrap">
          <Calculator className="h-3.5 w-3.5 text-[#B8844A]" strokeWidth={1.8} />
          Ước tính giao dịch
        </span>
        {sharePctText && (
          <span className="shrink-0 whitespace-nowrap rounded-full bg-white px-2 py-0.5 font-mono text-[11px] font-semibold text-[#1B2A24] border border-[#1B2A24]/10">
            Tỷ lệ sở hữu: {sharePctText}
          </span>
        )}
      </div>

      <dl className="grid gap-1.5">
        <div className="flex items-center justify-between gap-3">
          <dt className="text-[var(--muted)]">Tổng chi phí thanh toán</dt>
          <dd className="shrink-0 whitespace-nowrap font-semibold tabular-nums text-[#141413]">{usdc(costRaw.toString())}</dd>
        </div>

        {balance != null && (
          <div className="flex items-center justify-between gap-3">
            <dt className="text-[var(--muted)]">Số dư USD sau giao dịch</dt>
            <dd className={`shrink-0 whitespace-nowrap font-semibold tabular-nums ${insufficientFunds ? "text-[#A63A3A]" : "text-[#256D49]"}`}>
              {insufficientFunds
                ? `Thiếu ${usdc((costRaw - balance).toString())}`
                : usdc(remainingUsdc!.toString())}
            </dd>
          </div>
        )}

        {projectedForeignBps != null && foreignCapBps != null && (
          <div className="flex items-center justify-between gap-3">
            <dt className="text-[var(--muted)]">Tỷ lệ nước ngoài sau mua</dt>
            <dd className={`shrink-0 whitespace-nowrap font-semibold tabular-nums ${exceedsForeignCap ? "text-[#A63A3A]" : "text-[#1B2A24]"}`}>
              {pct(projectedForeignBps)} / hạn mức {pct(foreignCapBps)}
            </dd>
          </div>
        )}
      </dl>

      {exceedsInventory && (
        <p className="mt-2 flex items-start gap-1.5 text-[11.5px] font-medium text-[#A63A3A]">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" strokeWidth={2} />
          <span>Số lượng vượt quá mức còn lại ({tokens(availableRaw, symbol)}).</span>
        </p>
      )}

      {insufficientFunds && (
        <p className="mt-1.5 flex items-start gap-1.5 text-[11.5px] font-medium text-[#A63A3A]">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" strokeWidth={2} />
          <span>Số dư USD chưa đủ — hãy nhấn nhận tiền thử nghiệm trước khi mua.</span>
        </p>
      )}

      {exceedsForeignCap && (
        <p className="mt-1.5 flex items-start gap-1.5 text-[11.5px] font-medium text-[#A63A3A]">
          <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" strokeWidth={2} />
          <span>Lệnh này vượt trần sở hữu dành cho nhà đầu tư nước ngoài.</span>
        </p>
      )}

      {lockupSeconds != null && lockupSeconds > 0 && (
        <p className="mt-1.5 flex items-center gap-1.5 text-[11px] text-[#8F622C]">
          <Clock className="h-3 w-3 shrink-0" strokeWidth={2} />
          <span>Hạn chế chuyển nhượng sau mua đợt đầu: {duration(lockupSeconds)}</span>
        </p>
      )}
    </div>
  );
}
