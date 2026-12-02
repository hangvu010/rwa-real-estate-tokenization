"use client";

import { useMemo, useState } from "react";
import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react";
import type { ValuationEvent } from "@/lib/api";
import { useLanguage } from "@/context/LanguageContext";
import { dateTime } from "@/lib/format";

type Props = {
  events: ValuationEvent[];
  totalSupplyRaw?: string | null;
};

function parseUsd(raw: string): number {
  try {
    return Number(BigInt(raw)) / 1e6;
  } catch {
    return 0;
  }
}

function fmtUsdShort(val: number, isEn: boolean): string {
  const loc = isEn ? "en-US" : "vi-VN";
  if (val >= 1_000_000) {
    const m = (val / 1_000_000).toLocaleString(loc, { maximumFractionDigits: 2 });
    return isEn ? `$${m}M` : `$${m}tr`;
  }
  if (val >= 1_000) {
    const k = (val / 1_000).toLocaleString(loc, { maximumFractionDigits: 1 });
    return `$${k}k`;
  }
  return `$${val.toLocaleString(loc, { maximumFractionDigits: 2 })}`;
}

function fmtUsdFull(val: number, isEn: boolean): string {
  return `${val.toLocaleString(isEn ? "en-US" : "vi-VN", { maximumFractionDigits: 2 })} USD`;
}

export function ValuationChart({ events, totalSupplyRaw }: Props) {
  const { lang } = useLanguage();
  const isEn = lang === "en";
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);

  const points = useMemo(() => {
    const chrono = [...events].reverse();
    return chrono.map((ev, idx) => ({
      idx,
      value: parseUsd(ev.valuation),
      prevValue: parseUsd(ev.old_valuation),
      timestamp: ev.timestamp,
      block: ev.block,
      txHash: ev.tx_hash,
    }));
  }, [events]);

  const supplyWhole = useMemo(() => {
    if (!totalSupplyRaw) return 0;
    try {
      return Number(BigInt(totalSupplyRaw) / BigInt(10) ** BigInt(15)) / 1000;
    } catch {
      return 0;
    }
  }, [totalSupplyRaw]);

  if (points.length === 0) return null;

  const first = points[0];
  const latest = points[points.length - 1];
  const totalDeltaPct =
    points.length > 1 && first.value > 0 ? ((latest.value - first.value) / first.value) * 100 : null;

  // Chart geometry (responsive SVG viewBox)
  const W = 640;
  const H = 200;
  const padL = 62;
  const padR = 20;
  const padT = 18;
  const padB = 30;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const vals = points.map((p) => p.value);
  const rawMin = Math.min(...vals);
  const rawMax = Math.max(...vals);
  const span = rawMax - rawMin;
  const yMin = span > 0 ? Math.max(0, rawMin - span * 0.18) : rawMin * 0.85;
  const yMax = span > 0 ? rawMax + span * 0.18 : Math.max(rawMax * 1.15, 1);

  const xAt = (i: number) =>
    points.length === 1 ? padL + plotW / 2 : padL + (i / (points.length - 1)) * plotW;
  const yAt = (v: number) => padT + plotH - ((v - yMin) / Math.max(yMax - yMin, 1e-6)) * plotH;

  const coords = points.map((p, i) => ({ ...p, x: xAt(i), y: yAt(p.value) }));

  const linePath = coords.map((c, i) => `${i === 0 ? "M" : "L"} ${c.x.toFixed(1)} ${c.y.toFixed(1)}`).join(" ");
  const areaPath =
    coords.length > 1
      ? `${linePath} L ${coords[coords.length - 1].x.toFixed(1)} ${(padT + plotH).toFixed(1)} L ${coords[0].x.toFixed(1)} ${(padT + plotH).toFixed(1)} Z`
      : "";

  const yTicks = [yMin, (yMin + yMax) / 2, yMax];
  const active = hoveredIdx != null && coords[hoveredIdx] ? coords[hoveredIdx] : coords[coords.length - 1];
  const activeDeltaPct =
    active.idx > 0 && active.prevValue > 0
      ? ((active.value - active.prevValue) / active.prevValue) * 100
      : null;

  return (
    <div
      data-no-i18n="true"
      className="mt-4 rounded-2xl border border-[#1B2A24]/10 bg-[#FAF8F4] p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-[10.5px] font-semibold uppercase tracking-[0.14em] text-[#141413]/55">
            {isEn ? "Appraisal Trend" : "Biểu đồ lịch sử định giá"}
          </span>
          <span className="rounded-full bg-white px-2 py-0.5 font-mono text-[10.5px] text-[#141413]/65 border border-[#1B2A24]/10">
            {isEn
              ? `${points.length} ${points.length === 1 ? "appraisal" : "appraisals"}`
              : `${points.length} kỳ định giá`}
          </span>
        </div>

        {totalDeltaPct !== null && (
          <span
            className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 font-mono text-[11px] font-semibold ${
              totalDeltaPct > 0
                ? "bg-[#E8F4ED] text-[#1E6B52]"
                : totalDeltaPct < 0
                ? "bg-[#FBF0F0] text-[#A63A3A]"
                : "bg-white text-[#141413]/65"
            }`}
          >
            {totalDeltaPct > 0 ? (
              <ArrowUpRight className="h-3.5 w-3.5" strokeWidth={2} />
            ) : totalDeltaPct < 0 ? (
              <ArrowDownRight className="h-3.5 w-3.5" strokeWidth={2} />
            ) : (
              <Minus className="h-3 w-3" strokeWidth={2} />
            )}
            <span>
              {totalDeltaPct > 0 ? "+" : ""}
              {totalDeltaPct.toLocaleString(isEn ? "en-US" : "vi-VN", { maximumFractionDigits: 1 })}%{" "}
              {isEn ? "since initial" : "từ lần đầu"}
            </span>
          </span>
        )}
      </div>

      {/* Active / Hovered detail bar */}
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#1B2A24]/8 bg-white px-3 py-2 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span className="rounded bg-[#1B2A24] px-1.5 py-0.5 font-mono text-[10px] font-semibold text-[#D7BC8D]">
            #{active.idx + 1}
          </span>
          <span className="font-semibold tabular-nums text-[#141413]">{fmtUsdFull(active.value, isEn)}</span>
          {supplyWhole > 0 && (
            <span className="text-[#141413]/55 tabular-nums">
              ({fmtUsdFull(active.value / supplyWhole, isEn)} / {isEn ? "token" : "cổ phần"})
            </span>
          )}
          {activeDeltaPct !== null ? (
            <span
              className={`font-mono text-[11px] font-semibold ${
                activeDeltaPct >= 0 ? "text-[#1E6B52]" : "text-[#A63A3A]"
              }`}
            >
              {activeDeltaPct >= 0 ? "+" : ""}
              {activeDeltaPct.toLocaleString(isEn ? "en-US" : "vi-VN", { maximumFractionDigits: 1 })}%
            </span>
          ) : (
            <span className="text-[11px] text-[#8F622C]">
              {isEn ? "Initial appraisal" : "Định giá ban đầu"}
            </span>
          )}
        </div>
        <span className="font-mono text-[11px] text-[#141413]/50 tabular-nums">
          {dateTime(active.timestamp, lang)}
        </span>
      </div>

      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={isEn ? "Property valuation history chart" : "Biểu đồ lịch sử định giá bất động sản"}
        className="h-44 sm:h-52 w-full select-none overflow-visible"
        onMouseLeave={() => setHoveredIdx(null)}
      >
        <defs>
          <linearGradient id="valuationAreaGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#B8844A" stopOpacity="0.28" />
            <stop offset="100%" stopColor="#B8844A" stopOpacity="0.02" />
          </linearGradient>
        </defs>

        {/* Horizontal gridlines + Y labels */}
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
                strokeOpacity="0.09"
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
                {fmtUsdShort(tick, isEn)}
              </text>
            </g>
          );
        })}

        {/* Area & Line */}
        {areaPath && <path d={areaPath} fill="url(#valuationAreaGrad)" />}
        {coords.length > 1 && (
          <path
            d={linePath}
            fill="none"
            stroke="#1B2A24"
            strokeWidth="2.5"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        )}

        {/* Active vertical crosshair */}
        <line
          x1={active.x}
          y1={padT}
          x2={active.x}
          y2={padT + plotH}
          stroke="#B8844A"
          strokeWidth="1"
          strokeDasharray="3 3"
          strokeOpacity="0.65"
        />

        {/* Nodes + X-axis step labels + wide hover hit targets */}
        {coords.map((c) => {
          const isCurrent = c.idx === active.idx;
          return (
            <g key={c.txHash + c.idx}>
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
                r={isCurrent ? 5.5 : 3.75}
                fill={isCurrent ? "#B8844A" : "#FAF8F4"}
                stroke="#1B2A24"
                strokeWidth={isCurrent ? 2.25 : 2}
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
  );
}
