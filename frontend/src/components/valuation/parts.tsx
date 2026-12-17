"use client";

import { useLanguage } from "@/context/LanguageContext";
import type { AppLang } from "@/i18n/translations";
import type { AiValuation, ModelCard, ValContribution } from "@/lib/api";

/** 4.540.000.000 -> "4,54 tỷ" (VI) / "4.54B VND" (EN). */
export function vnd(value: string | number | null | undefined, lang: AppLang = "vi"): string {
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  const locale = lang === "en" ? "en-US" : "vi-VN";
  if (Math.abs(n) >= 1e9) {
    const unit = lang === "en" ? "B VND" : "tỷ";
    return `${(n / 1e9).toLocaleString(locale, { maximumFractionDigits: 2 })} ${unit}`;
  }
  const unit = lang === "en" ? "M VND" : "triệu";
  return `${(n / 1e6).toLocaleString(locale, { maximumFractionDigits: 0 })} ${unit}`;
}

/** Whole-property amounts are large: show whole mUSDC, keeping 6-decimal raw in the API. */
export function usdcWhole(raw: string | number | null | undefined, lang: AppLang = "vi"): string {
  const n = Number(raw);
  if (!Number.isFinite(n)) return "—";
  const locale = lang === "en" ? "en-US" : "vi-VN";
  return `${Math.round(n / 1e6).toLocaleString(locale)} mUSDC`;
}

function pctFmt(x: number, lang: AppLang, digits = 1): string {
  const locale = lang === "en" ? "en-US" : "vi-VN";
  return `${(x * 100).toLocaleString(locale, { maximumFractionDigits: digits })}%`;
}

/**
 * Horizontal scale: 90% interval (light), 80% interval (darker), AI point estimate (tick),
 * and optionally the official appraised value (bronze diamond). All in mUSDC raw units.
 */
export function RangeBar({
  ai,
  appraised,
}: {
  ai: Pick<AiValuation, "estimate_usdc" | "low_usdc" | "high_usdc" | "vnd_per_usdc"> & { low90_vnd?: string; high90_vnd?: string };
  appraised?: string | null;
}) {
  const { t, lang } = useLanguage();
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
      <div
        className="relative h-9"
        role="img"
        aria-label={t("ops.val.bar.aria", { low: usdcWhole(lo, lang), high: usdcWhole(hi, lang) })}
      >
        <div className="absolute inset-x-0 top-4 h-px bg-[var(--line)]" />
        <div
          className="absolute top-2.5 h-4 rounded-sm bg-[var(--bronze-light)]/45"
          style={{ left: at(lo90), width: width(lo90, hi90) }}
          title={t("ops.val.bar.band90")}
        />
        <div
          className="absolute top-2.5 h-4 rounded-sm bg-[var(--estate)]/25"
          style={{ left: at(lo), width: width(lo, hi) }}
          title={t("ops.val.bar.band80")}
        />
        <div
          className="absolute top-1 h-7 w-0.5 bg-[var(--estate)]"
          style={{ left: at(est) }}
          title={t("ops.val.bar.aiTip")}
        />
        {ap != null && (
          <div
            className="absolute top-2.5 h-4 w-4 -translate-x-1/2 rotate-45 border-2 border-[var(--panel)] bg-[var(--bronze)]"
            style={{ left: at(ap) }}
            title={t("ops.val.bar.officialTip")}
          />
        )}
      </div>
      <div className="mt-1 flex justify-between text-xs text-[var(--muted)] tabular-nums">
        <span>{t("ops.val.bar.low", { val: usdcWhole(lo, lang) })}</span>
        <span>{t("ops.val.bar.high", { val: usdcWhole(hi, lang) })}</span>
      </div>
      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-[var(--muted)]">
        <span>
          <span className="mr-1 inline-block h-3 w-0.5 bg-[var(--estate)] align-middle" />
          {t("ops.val.bar.aiTip")}
        </span>
        <span>
          <span className="mr-1 inline-block h-2.5 w-4 rounded-sm bg-[var(--estate)]/25 align-middle" />
          {t("ops.val.bar.legend80")}
        </span>
        <span>
          <span className="mr-1 inline-block h-2.5 w-4 rounded-sm bg-[var(--bronze-light)]/45 align-middle" />
          {t("ops.val.bar.legend90")}
        </span>
        {ap != null && (
          <span>
            <span className="mr-1 inline-block h-2 w-2 rotate-45 bg-[var(--bronze)] align-middle" />
            {t("ops.val.bar.officialTip")}
          </span>
        )}
      </div>
    </div>
  );
}

/** Factor contributions: exact additive split of log(price) vs the average training listing. */
export function Factors({ items, baselineVnd }: { items: ValContribution[]; baselineVnd?: string }) {
  const { t, lang } = useLanguage();
  const locale = lang === "en" ? "en-US" : "vi-VN";
  const shown = items.filter((c) => Math.abs(c.percent) >= 0.5);
  const maxAbs = Math.max(...shown.map((c) => Math.abs(c.log_contribution)), 0.01);
  return (
    <div>
      <p className="mb-3 text-xs text-[var(--muted)]">
        {t("ops.val.factors.intro", { baseline: baselineVnd ? ` (${vnd(baselineVnd, lang)})` : "" })}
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
                {c.percent.toLocaleString(locale, { maximumFractionDigits: 1 })}%
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export function ModelFacts({ card }: { card: ModelCard }) {
  const { t, lang } = useLanguage();
  const locale = lang === "en" ? "en-US" : "vi-VN";
  const testM = card.metrics.test;
  const ootM = card.metrics.out_of_time;
  return (
    <div className="grid gap-4 text-[13px]">
      <p>
        <b>{card.version}</b> · {t("ops.val.model.summary")}{" "}
        <a
          className="underline decoration-[var(--line)] underline-offset-2 hover:text-[var(--accent)]"
          href={card.data.source}
          target="_blank"
          rel="noreferrer"
        >
          {card.data.name}
        </a>{" "}
        ({card.data.license}),{" "}
        {card.data.kind === "asking prices from sale listings (not transaction prices)"
          ? t("ops.val.model.askingKind")
          : card.data.kind}
        .
      </p>
      <table className="table">
        <thead>
          <tr>
            <th>{t("ops.val.model.colSet")}</th>
            <th className="text-right">{t("ops.val.model.colCount")}</th>
            <th className="text-right">{t("ops.val.model.colMape")}</th>
            <th className="text-right">{t("ops.val.model.colMedian")}</th>
            <th className="text-right">{t("ops.val.model.colWithin20")}</th>
            <th className="text-right">{t("ops.val.model.colCov80")}</th>
          </tr>
        </thead>
        <tbody>
          {[
            [t("ops.val.model.testSet", { month: card.data.published_range.train[0].slice(0, 7) }), testM],
            [t("ops.val.model.ootSet", { month: card.data.published_range.out_of_time[0].slice(0, 7) }), ootM],
          ].map(([name, m]) => {
            const mm = m as typeof testM;
            return (
              <tr key={name as string}>
                <td>{name as string}</td>
                <td className="text-right tabular-nums">{mm.n.toLocaleString(locale)}</td>
                <td className="text-right tabular-nums">{pctFmt(mm.mape, lang)}</td>
                <td className="text-right tabular-nums">{pctFmt(mm.median_ape, lang)}</td>
                <td className="text-right tabular-nums">{pctFmt(mm.within_20pct, lang, 0)}</td>
                <td className="text-right tabular-nums">{pctFmt(mm.coverage_80, lang, 0)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="-mt-2 text-xs text-[var(--muted)]">{t("ops.val.model.metricsNote")}</p>
      <ul className="list-disc space-y-1 pl-5 text-[var(--muted)]">
        {card.limits.map((l) => (
          <li key={l}>{l}</li>
        ))}
      </ul>
      <details className="text-xs text-[var(--muted)]">
        <summary className="cursor-pointer">{t("ops.techDetails")}</summary>
        <p className="mono mt-1 break-all">
          {t("ops.val.model.hashLabel")}: {card.model_hash}
        </p>
      </details>
    </div>
  );
}
