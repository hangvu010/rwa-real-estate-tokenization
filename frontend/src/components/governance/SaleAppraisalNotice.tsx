"use client";

import Link from "next/link";
import { useLanguage } from "@/context/LanguageContext";
import type { SaleAppraisal } from "@/lib/api";

/**
 * Sale guard precondition (ValuationOracle.requireFreshAppraisal): a sell_asset motion can only be
 * executed while the asset has a fresh, unflagged appraisal. Show that before creating / executing,
 * with a link to record an appraisal, instead of a cryptic revert at execute time.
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
  const { lang } = useLanguage();
  const en = lang === "en";
  if (!appraisal || !appraisal.required) return null;
  const href = `/dashboard/valuation?asset=${assetId}`;
  if (appraisal.ok === true) {
    if (compact) return null;
    const until = appraisal.valid_until ? new Date(appraisal.valid_until * 1000).toLocaleDateString(en ? "en-GB" : "vi-VN") : "";
    return (
      <p className="rounded-md bg-[var(--ds-surface)] px-3 py-2 text-xs text-[var(--muted)]" data-testid="sale-appraisal-ok">
        {en
          ? `Fresh appraisal on record${until ? ` (valid until ${until})` : ""}. The sale proposal can be executed.`
          : `Tài sản đã có bản thẩm định còn hạn${until ? ` (đến ${until})` : ""}. Đề xuất rao bán thực thi được.`}
      </p>
    );
  }
  if (appraisal.ok == null) return null;
  const why =
    appraisal.reason === "expired"
      ? en
        ? "its latest appraisal has expired"
        : "bản thẩm định gần nhất đã hết hạn"
      : appraisal.reason === "flagged"
        ? en
          ? "its latest appraisal is flagged"
          : "bản thẩm định gần nhất đang bị gắn cờ"
        : en
          ? "it has no appraisal on the oracle yet"
          : "tài sản chưa có bản thẩm định nào trên oracle";
  return (
    <div
      role="alert"
      data-testid="sale-appraisal-warning"
      className="rounded-md border border-[var(--warn,#b45309)] bg-[var(--warn-soft,#fef3c7)] px-3 py-2 text-xs text-[var(--ink)]"
    >
      <strong>{en ? "Missing precondition: " : "Chưa đủ điều kiện: "}</strong>
      {en
        ? `This asset cannot be put up for sale because ${why}. Executing the sale proposal will fail with "No fresh appraisal". `
        : `Không rao bán được vì ${why}. Khi thực thi, đề xuất rao bán sẽ bị từ chối với lỗi "Tài sản chưa có bản thẩm định còn hạn". `}
      <Link className="ds-link font-semibold underline" href={href}>
        {en ? "Create an appraisal" : "Tạo bản thẩm định"}
      </Link>
    </div>
  );
}
