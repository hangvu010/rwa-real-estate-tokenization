"use client";

import type { AiValuation, ModelCard, ValContribution } from "@/lib/api";

/** 4.540.000.000 -> "4,54 tỷ" ; 850.000.000 -> "850 triệu". */
export function vnd(value: string | number | null | undefined): string {
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  if (Math.abs(n) >= 1e9) return `${(n / 1e9).toLocaleString("vi-VN", { maximumFractionDigits: 2 })} tỷ`;
  return `${(n / 1e6).toLocaleString("vi-VN", { maximumFractionDigits: 0 })} triệu`;
}

/** Whole-property amounts are large: show whole mUSDC ("572.705 mUSDC"), the 6-decimal raw stays in the API. */
export function usdcWhole(raw: string | number | null | undefined): string {
  const n = Number(raw);
  if (!Number.isFinite(n)) return "—";
  return `${Math.round(n / 1e6).toLocaleString("vi-VN")} mUSDC`;
}

const pctFmt = (x: number, digits = 1) => `${(x * 100).toLocaleString("vi-VN", { maximumFractionDigits: digits })}%`;

/**
 * One horizontal scale: 90% interval (light), 80% interval (darker), AI point estimate (tick),
 * and optionally the appraised value on-chain (bronze diamond). All in mUSDC raw units.
 */
export function RangeBar({
  ai,
  appraised,
}: {
  ai: Pick<AiValuation, "estimate_usdc" | "low_usdc" | "high_usdc" | "vnd_per_usdc"> & { low90_vnd?: string; high90_vnd?: string };
  appraised?: string | null;
}) {
  const est = Number(ai.estimate_usdc);
  const lo = Number(ai.low_usdc);
  const hi = Number(ai.high_usdc);
  const rate = ai.vnd_per_usdc || 1;
  const lo90 = ai.low90_vnd ? (Number(ai.low90_vnd) / rate) * 1e6 : lo;
  const hi90 = ai.high90_vnd ? (Number(ai.high90_vnd) / rate) * 1e6 : hi;
  const ap = appraised ? Number(appraised) : null;
  const min = Math.min(lo90, ap ?? lo90) * 0.92;
  const max = Math.max(hi90, ap ?? hi90) * 1.05;
  const span = max - min || 1;
  const at = (v: number) => `${((v - min) / span) * 100}%`;
  const width = (a: number, b: number) => `${((b - a) / span) * 100}%`;
  return (
    <div>
      <div className="relative h-9" role="img" aria-label={`Khoảng 80%: ${usdcWhole(lo)} đến ${usdcWhole(hi)}`}>
        <div className="absolute inset-x-0 top-4 h-px bg-[var(--line)]" />
        <div className="absolute top-2.5 h-4 rounded-sm bg-[var(--bronze-light)]/45" style={{ left: at(lo90), width: width(lo90, hi90) }} title="Khoảng 90%" />
        <div className="absolute top-2.5 h-4 rounded-sm bg-[var(--estate)]/25" style={{ left: at(lo), width: width(lo, hi) }} title="Khoảng 80%" />
        <div className="absolute top-1 h-7 w-0.5 bg-[var(--estate)]" style={{ left: at(est) }} title="Ước tính AI" />
        {ap != null && (
          <div
            className="absolute top-2.5 h-4 w-4 -translate-x-1/2 rotate-45 border-2 border-[var(--panel)] bg-[var(--bronze)]"
            style={{ left: at(ap) }}
            title="Giá thẩm định on-chain"
          />
        )}
      </div>
      <div className="mt-1 flex justify-between text-xs text-[var(--muted)] tabular-nums">
        <span>Thấp {usdcWhole(lo)}</span>
        <span>Cao {usdcWhole(hi)}</span>
      </div>
      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-[var(--muted)]">
        <span>
          <span className="mr-1 inline-block h-3 w-0.5 bg-[var(--estate)] align-middle" />
          Ước tính AI
        </span>
        <span>
          <span className="mr-1 inline-block h-2.5 w-4 rounded-sm bg-[var(--estate)]/25 align-middle" />
          80% số căn tương tự rơi vào đây
        </span>
        <span>
          <span className="mr-1 inline-block h-2.5 w-4 rounded-sm bg-[var(--bronze-light)]/45 align-middle" />
          90%
        </span>
        {ap != null && (
          <span>
            <span className="mr-1 inline-block h-2 w-2 rotate-45 bg-[var(--bronze)] align-middle" />
            Giá thẩm định on-chain
          </span>
        )}
      </div>
    </div>
  );
}

/** Factor contributions: exact additive split of log(price) vs the average training listing. */
export function Factors({ items, baselineVnd }: { items: ValContribution[]; baselineVnd?: string }) {
  const shown = items.filter((c) => Math.abs(c.percent) >= 0.5);
  const maxAbs = Math.max(...shown.map((c) => Math.abs(c.log_contribution)), 0.01);
  return (
    <div>
      <p className="mb-3 text-xs text-[var(--muted)]">
        So với một tin đăng trung bình trong dữ liệu huấn luyện{baselineVnd ? ` (${vnd(baselineVnd)})` : ""}, mỗi yếu tố đẩy giá lên
        hoặc xuống bao nhiêu. Các hệ số nhân với nhau ra đúng ước tính.
      </p>
      <ul className="grid gap-1.5">
        {shown.map((c) => {
          const w = (Math.abs(c.log_contribution) / maxAbs) * 50;
          const up = c.log_contribution >= 0;
          return (
            <li key={c.factor} className="grid grid-cols-[150px_1fr_64px] items-center gap-3 text-[13px]">
              <span className="truncate">{c.label}</span>
              <span className="relative h-3">
                <span className="absolute inset-y-0 left-1/2 w-px bg-[var(--line)]" />
                <span
                  className={`absolute inset-y-0 rounded-sm ${up ? "bg-[var(--ok)]/70" : "bg-[var(--danger)]/60"}`}
                  style={up ? { left: "50%", width: `${w}%` } : { right: "50%", width: `${w}%` }}
                />
              </span>
              <span className={`text-right tabular-nums ${up ? "text-[var(--ok)]" : "text-[var(--danger)]"}`}>
                {up ? "+" : ""}
                {c.percent.toLocaleString("vi-VN", { maximumFractionDigits: 1 })}%
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export function ModelFacts({ card }: { card: ModelCard }) {
  const t = card.metrics.test;
  const o = card.metrics.out_of_time;
  return (
    <div className="grid gap-4 text-[13px]">
      <p>
        <b>{card.version}</b> · hồi quy ridge trên log(giá), giải thích được từng yếu tố. Dữ liệu thật:{" "}
        <a className="underline decoration-[var(--line)] underline-offset-2 hover:text-[var(--accent)]" href={card.data.source} target="_blank" rel="noreferrer">
          {card.data.name}
        </a>{" "}
        ({card.data.license}), {card.data.kind === "asking prices from sale listings (not transaction prices)" ? "giá rao bán trên tin đăng, không phải giá giao dịch" : card.data.kind}.
      </p>
      <table className="table">
        <thead>
          <tr>
            <th>Tập đánh giá</th>
            <th className="text-right">Số tin</th>
            <th className="text-right">MAPE</th>
            <th className="text-right">Trung vị</th>
            <th className="text-right">Trong ±20%</th>
            <th className="text-right">Trúng khoảng 80%</th>
          </tr>
        </thead>
        <tbody>
          {[
            [`Test ${card.data.published_range.train[0].slice(0, 7)}`, t],
            [`Tháng sau ${card.data.published_range.out_of_time[0].slice(0, 7)}`, o],
          ].map(([name, m]) => {
            const mm = m as typeof t;
            return (
              <tr key={name as string}>
                <td>{name as string}</td>
                <td className="text-right tabular-nums">{mm.n.toLocaleString("vi-VN")}</td>
                <td className="text-right tabular-nums">{pctFmt(mm.mape)}</td>
                <td className="text-right tabular-nums">{pctFmt(mm.median_ape)}</td>
                <td className="text-right tabular-nums">{pctFmt(mm.within_20pct, 0)}</td>
                <td className="text-right tabular-nums">{pctFmt(mm.coverage_80, 0)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="-mt-2 text-xs text-[var(--muted)]">
        Hai tập này không dùng để học. MAPE: sai số phần trăm trung bình; trung vị: một nửa số tin có sai số nhỏ hơn mức này.
      </p>
      <ul className="list-disc space-y-1 pl-5 text-[var(--muted)]">
        {card.limits.map((l) => (
          <li key={l}>{l}</li>
        ))}
      </ul>
      <p className="mono break-all text-[var(--muted)]">model hash (sha256 của file JSON) {card.model_hash}</p>
    </div>
  );
}
