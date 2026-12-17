"use client";

import Link from "next/link";
import { useLanguage } from "@/context/LanguageContext";
import type { SaleAppraisal } from "@/lib/api";

/**
 * Sale guard precondition: a sell_asset motion can only be executed while the asset has a fresh,
 * unflagged appraisal. Show that before creating / executing with a link to record an appraisal.
 */
export function SaleAppraisalNotice({
  appraisal,
  assetId,
  compact = false,
}: {
  appraisal: SaleAppraisal | null | undefined;
  assetId: number;
  compact?: boolean;
}) {
  const { t, lang } = useLanguage();
  if (!appraisal || !appraisal.required) return null;
  const href = `/dashboard/valuation?asset=${assetId}`;
  if (appraisal.ok === true) {
    if (compact) return null;
    const until = appraisal.valid_until
      ? new Date(appraisal.valid_until * 1000).toLocaleDateString(lang === "en" ? "en-US" : "vi-VN")
      : "";
    return (
      <p className="rounded-md bg-[var(--ds-surface)] px-3 py-2 text-xs text-[var(--muted)]" data-testid="sale-appraisal-ok">
        {until ? t("gov.saleAppraisal.okUntil", { date: until }) : t("gov.saleAppraisal.ok")}
      </p>
    );
  }
  if (appraisal.ok == null) return null;
  const why =
    appraisal.reason === "expired"
      ? t("gov.saleAppraisal.whyExpired")
      : appraisal.reason === "flagged"
        ? t("gov.saleAppraisal.whyFlagged")
        : t("gov.saleAppraisal.whyMissing");
  return (
    <div
      role="alert"
      data-testid="sale-appraisal-warning"
      className="rounded-md border border-[var(--warn,#b45309)] bg-[var(--warn-soft,#fef3c7)] px-3 py-2 text-xs text-[var(--ink)]"
    >
      <strong>{t("gov.saleAppraisal.missingPrefix")}</strong>
      {t("gov.saleAppraisal.warningBody", { reason: why })}
      <Link className="ds-link font-semibold underline" href={href}>
        {t("gov.saleAppraisal.createCta")}
      </Link>
    </div>
  );
}
