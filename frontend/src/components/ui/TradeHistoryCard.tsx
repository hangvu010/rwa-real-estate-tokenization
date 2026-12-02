"use client";

import { useMemo, useState } from "react";
import { Activity } from "lucide-react";
import { Card, Empty } from "@/components/ui";
import type { AssetTrade } from "@/lib/api";
import { useLanguage } from "@/context/LanguageContext";
import { dateParts, dateTime, shortAddr, tokens } from "@/lib/format";

type Props = {
  trades: AssetTrade[];
  symbol: string;
  valuationPerTokenRaw?: string | null;
};

function parseUsd(raw: string | null | undefined): number {
  if (!raw) return 0;
  try {
    return Number(BigInt(raw)) / 1e6;
  } catch {
    return 0;
  }
}

function fmtUsd(val: number, isEn: boolean): string {
  return `${val.toLocaleString(isEn ? "en-US" : "vi-VN", { maximumFractionDigits: 2 })} USD`;
}

function fmtUsdTick(val: number, isEn: boolean): string {
  return `$${val.toLocaleString(isEn ? "en-US" : "vi-VN", { maximumFractionDigits: 1 })}`;
}

export function TradeHistoryCard({ trades, symbol, valuationPerTokenRaw }: Props) {
  const { lang } = useLanguage();
  const isEn = lang === "en";
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);

  const refPrice = useMemo(() => parseUsd(valuationPerTokenRaw), [valuationPerTokenRaw]);

  const points = useMemo(() => {
    const chrono = [...trades].reverse();
    return chrono.map((tr, idx) => {
      const price = parseUsd(tr.price_per_token);
      const cost = parseUsd(tr.cost);
      const devPct = refPrice > 0 ? ((price - refPrice) / refPrice) * 100 : null;
      return {
        idx,
        trade: tr,
        price,
        cost,
        devPct,
        isOutlier: devPct !== null && Math.abs(devPct) >= 30,
      };
    });
  }, [trades, refPrice]);

  const latest = points.length > 0 ? points[points.length - 1] : null;

  // SVG geometry
  const W = 640;
  const H = 196;
  const padL = 58;
  const padR = 20;
  const padT = 18;
  const padB = 30;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const yValues = points.map((p) => p.price);
  if (refPrice > 0) yValues.push(refPrice);
  const rawMin = yValues.length ? Math.min(...yValues) : 0;
  const rawMax = yValues.length ? Math.max(...yValues) : 100;
  const span = rawMax - rawMin;
  const yMin = span > 0 ? Math.max(0, rawMin - span * 0.18) : Math.max(0, rawMin * 0.8);
  const yMax = span > 0 ? rawMax + span * 0.2 : Math.max(rawMax * 1.2, 1);

  const xAt = (i: number) =>
    points.length <= 1 ? padL + plotW / 2 : padL + (i / (points.length - 1)) * plotW;
  const yAt = (v: number) => padT + plotH - ((v - yMin) / Math.max(yMax - yMin, 1e-6)) * plotH;

  const coords = points.map((p, i) => ({ ...p, x: xAt(i), y: yAt(p.price) }));
  const linePath = coords.map((c, i) => `${i === 0 ? "M" : "L"} ${c.x.toFixed(1)} ${c.y.toFixed(1)}`).join(" ");
  const yTicks = [yMin, (yMin + yMax) / 2, yMax];
  const active =
    hoveredIdx != null && coords[hoveredIdx]
      ? coords[hoveredIdx]
      : coords.length > 0
      ? coords[coords.length - 1]
      : null;

  return (
    <div data-no-i18n="true">
      <Card
        title={
          <span className="inline-flex items-center gap-2">
            <Activity className="h-4 w-4 text-[#B8844A]" strokeWidth={1.75} />
            {isEn ? "Trade History & Executed Price" : "Lịch sử giao dịch & Giá khớp"}
          </span>
        }
        actions={
          latest ? (
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="rounded-full bg-[#F4F1EA] px-2.5 py-1 font-mono font-semibold tabular-nums text-[#1B2A24] border border-[#1B2A24]/10">
                {isEn ? "Last:" : "Gần nhất:"} {fmtUsd(latest.price, isEn)}
              </span>
              <span className="text-[#141413]/55">
                {isEn
                  ? `${trades.length} ${trades.length === 1 ? "trade" : "trades"}`
                  : `${trades.length} giao dịch`}
              </span>
            </div>
          ) : undefined
        }
        flush
      >
        {trades.length === 0 ? (
          <Empty>
            {isEn
              ? "No completed primary or marketplace trades recorded for this property yet."
              : "Chưa có giao dịch mua bán nào cho bất động sản này."}
          </Empty>
        ) : (
          <div>
            {/* Price Discovery Chart */}
            <div className="border-b border-[var(--line)] bg-[#FAF8F4] px-4 py-4">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-[11px]">
                <div className="flex flex-wrap items-center gap-3 text-[#141413]/70">
                  <span className="inline-flex items-center gap-1.5">
                    <span className="h-2.5 w-2.5 rounded-full bg-[#1B2A24]" />
                    {isEn ? "Primary Sale" : "Mở bán lần đầu"}
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="h-2.5 w-2.5 rounded-full bg-[#B8844A]" />
                    {isEn ? "Marketplace" : "Sàn chuyển nhượng"}
                  </span>
                  {refPrice > 0 && (
                    <span className="inline-flex items-center gap-1.5 text-[#8F622C]">
                      <span className="h-0 w-4 border-t-2 border-dashed border-[#B8844A]" />
                      {isEn
                        ? `Valuation (${fmtUsdTick(refPrice, isEn)})`
                        : `Định giá (${fmtUsdTick(refPrice, isEn)})`}
                    </span>
                  )}
                </div>
                <span className="text-[#141413]/45">
                  {isEn ? "Hover points to inspect trades" : "Di chuột lên điểm để xem chi tiết"}
                </span>
              </div>

              {active && (
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#1B2A24]/8 bg-white px-3 py-2 text-xs">
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10.5px] font-semibold ${
                        active.trade.kind === "primary"
                          ? "bg-[#E8F4ED] text-[#1E6B52]"
                          : "bg-[#F8EFE2] text-[#8F622C]"
                      }`}
                    >
                      {active.trade.kind === "primary"
                        ? isEn
                          ? "Primary Sale"
                          : "Mở bán lần đầu"
                        : isEn
                        ? "Marketplace"
                        : "Sàn chuyển nhượng"}
                    </span>
                    <span className="font-semibold tabular-nums text-[#141413]">
                      {fmtUsd(active.price, isEn)} / {symbol}
                    </span>
                    {active.devPct !== null && (
                      <span
                        className={`font-mono text-[11px] font-semibold ${
                          active.isOutlier
                            ? "text-[#A63A3A]"
                            : active.devPct >= 0
                            ? "text-[#1E6B52]"
                            : "text-[#8F622C]"
                        }`}
                      >
                        ({active.devPct >= 0 ? "+" : ""}
                        {active.devPct.toLocaleString(isEn ? "en-US" : "vi-VN", { maximumFractionDigits: 1 })}%{" "}
                        {isEn ? "vs val." : "so với định giá"})
                      </span>
                    )}
                    <span className="text-[#141413]/55 tabular-nums">
                      · {tokens(active.trade.amount, symbol)} ({fmtUsd(active.cost, isEn)})
                    </span>
                  </div>
                  <span className="font-mono text-[11px] text-[#141413]/50 tabular-nums">
                    {dateTime(active.trade.timestamp, lang)}
                  </span>
                </div>
              )}

              <svg
                viewBox={`0 0 ${W} ${H}`}
                role="img"
                aria-label={isEn ? "Executed trade price chart" : "Biểu đồ giá khớp giao dịch"}
                className="h-44 sm:h-48 w-full select-none overflow-visible"
                onMouseLeave={() => setHoveredIdx(null)}
              >
                {/* Y Gridlines */}
                {yTicks.map((tick, i) => {
                  const y = yAt(tick);
                  return (
                    <g key={i}>
                      <line
                        x1={padL}
                        y1={y}
                        x2={W - padR}
                        y2={y}
                        stroke="#1B2A24"
                        strokeOpacity="0.08"
                        strokeDasharray="3 4"
                      />
                      <text
                        x={padL - 8}
                        y={y + 3.5}
                        textAnchor="end"
                        fill="#141413"
                        fillOpacity="0.52"
                        fontSize="10.5"
                        fontFamily="ui-monospace, monospace"
                      >
                        {fmtUsdTick(tick, isEn)}
                      </text>
                    </g>
                  );
                })}

                {/* Valuation per token reference line */}
                {refPrice > 0 && (
                  <g>
                    <line
                      x1={padL}
                      y1={yAt(refPrice)}
                      x2={W - padR}
                      y2={yAt(refPrice)}
                      stroke="#B8844A"
                      strokeWidth="1.5"
                      strokeDasharray="6 4"
                      strokeOpacity="0.85"
                    />
                  </g>
                )}

                {/* Connecting line */}
                {coords.length > 1 && (
                  <path
                    d={linePath}
                    fill="none"
                    stroke="#1B2A24"
                    strokeOpacity="0.35"
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                )}

                {/* Trade nodes */}
                {coords.map((c) => {
                  const isCurrent = active?.idx === c.idx;
                  const fill = c.isOutlier
                    ? "#A63A3A"
                    : c.trade.kind === "primary"
                    ? "#1B2A24"
                    : "#B8844A";
                  return (
                    <g key={`${c.trade.tx_hash}-${c.trade.log_index}`}>
                      <text
                        x={c.x}
                        y={H - 8}
                        textAnchor="middle"
                        fill="#141413"
                        fillOpacity={isCurrent ? "0.85" : "0.45"}
                        fontWeight={isCurrent ? "700" : "400"}
                        fontSize="10"
                        fontFamily="ui-monospace, monospace"
                      >
                        #{c.idx + 1}
                      </text>
                      <circle
                        cx={c.x}
                        cy={c.y}
                        r={isCurrent ? 6 : 4.25}
                        fill={fill}
                        stroke="#FAF8F4"
                        strokeWidth="2"
                      />
                      <circle
                        cx={c.x}
                        cy={c.y}
                        r={16}
                        fill="transparent"
                        className="cursor-pointer"
                        onMouseEnter={() => setHoveredIdx(c.idx)}
                        onClick={() => setHoveredIdx(c.idx)}
                      />
                    </g>
                  );
                })}
              </svg>
            </div>

            {/* Recent Trades Table (anonymized short wallet addresses only) */}
            <div className="overflow-x-auto">
              <table className="table [&_th]:px-3 [&_td]:px-3">
                <thead>
                  <tr>
                    <th>{isEn ? "Type" : "Loại"}</th>
                    <th className="text-right">{isEn ? "Price" : "Giá khớp"}</th>
                    <th className="text-right">{isEn ? "Volume" : "Khối lượng"}</th>
                    <th>{isEn ? "Buyer / Seller" : "Bên mua / bán"}</th>
                    <th className="text-right">{isEn ? "Time" : "Thời điểm"}</th>
                  </tr>
                </thead>
                <tbody>
                  {trades.slice(0, 25).map((tr) => {
                    const priceVal = parseUsd(tr.price_per_token);
                    const costVal = parseUsd(tr.cost);
                    const devPct = refPrice > 0 ? ((priceVal - refPrice) / refPrice) * 100 : null;
                    const outlier = devPct !== null && Math.abs(devPct) >= 30;
                    return (
                      <tr key={`${tr.tx_hash}-${tr.log_index}`}>
                        <td className="whitespace-nowrap">
                          <span
                            className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium ${
                              tr.kind === "primary"
                                ? "bg-[#E8F4ED] text-[#1E6B52]"
                                : "bg-[#F8EFE2] text-[#8F622C]"
                            }`}
                          >
                            {tr.kind === "primary"
                              ? isEn
                                ? "Primary"
                                : "Đợt đầu"
                              : isEn
                              ? "Market"
                              : "Sàn"}
                          </span>
                        </td>
                        <td className="text-right tabular-nums whitespace-nowrap">
                          <div className="font-medium text-[#141413]">{fmtUsd(priceVal, isEn)}</div>
                          {devPct !== null && (
                            <div
                              className={`font-mono text-[10.5px] ${
                                outlier ? "font-semibold text-[#A63A3A]" : "text-[#141413]/45"
                              }`}
                            >
                              {devPct >= 0 ? "+" : ""}
                              {devPct.toLocaleString(isEn ? "en-US" : "vi-VN", { maximumFractionDigits: 1 })}%
                            </div>
                          )}
                        </td>
                        <td className="text-right tabular-nums whitespace-nowrap">
                          <div className="font-medium text-[#141413]">{tokens(tr.amount, symbol)}</div>
                          <div className="text-[11px] text-[#141413]/50">{fmtUsd(costVal, isEn)}</div>
                        </td>
                        <td className="mono text-[11.5px] leading-tight text-[#141413]/75 whitespace-nowrap">
                          <div title={tr.buyer}>{shortAddr(tr.buyer)}</div>
                          {tr.seller ? (
                            <div className="text-[10.5px] text-[#141413]/45" title={tr.seller}>
                              ← {shortAddr(tr.seller)}
                            </div>
                          ) : null}
                        </td>
                        <td className="text-right leading-tight tabular-nums whitespace-nowrap">
                          <div className="text-[11.5px] text-[#141413]/75">{dateParts(tr.timestamp, lang).date}</div>
                          <div className="font-mono text-[10.5px] text-[var(--muted)]">
                            {dateParts(tr.timestamp, lang).time}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
