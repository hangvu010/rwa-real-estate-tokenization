"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import {
  AlertTriangle,
  Building2,
  CheckCircle2,
  Download,
  Eye,
  FileCheck2,
  FileText,
  Landmark,
  ShieldAlert,
  ShieldCheck,
  TrendingUp,
  Vote,
} from "lucide-react";
import { Button, CapBar, Tag } from "@/components/ds/primitives";
import { Notice, PageHead, musdc, n0 } from "@/components/ds/workflow";
import type { Tone } from "@/components/ds/states";
import { AssetDisclosuresBlock } from "@/components/disclosures/AssetDisclosuresBlock";
import { usePaymentOtp } from "@/components/ui/PaymentOtpModal";
import { useLanguage, type TranslateParams } from "@/context/LanguageContext";
import { API_URL, api, type AssetOverview, type AssetOverviewDoc, type PublicAssetOverview } from "@/lib/api";
import { friendlyError, isoTime, pct, shortAddr, tokens, usdc } from "@/lib/format";

const STATUS_TONE: Record<string, Tone> = {
  upcoming: "review",
  offering: "live",
  trading: "good",
  for_sale: "review",
  sold: "closed",
  liquidating: "action",
  closed: "closed",
  failed: "bad",
};

const DOC_CAT_KEY: Record<string, string> = {
  prospectus: "asset.docs.cat.prospectus",
  spv_charter: "asset.docs.cat.spv_charter",
  management_transfer: "asset.docs.cat.management_transfer",
  spv_certificate: "asset.docs.cat.spv_certificate",
  inspection: "asset.docs.cat.inspection",
  legal: "asset.docs.cat.legal",
  supporting: "asset.docs.cat.supporting",
};

function isDocx(doc: AssetOverviewDoc) {
  return doc.filename.toLowerCase().endsWith(".docx") || doc.content_type.includes("wordprocessingml");
}

function sizeLabel(
  bytes: number,
  t: (key: string, paramsOrFallback?: string | TranslateParams, fallback?: string) => string,
) {
  if (!bytes) return t("trading.asset.docHashOnly");
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function formatDuration(
  seconds: number,
  t: (key: string, paramsOrFallback?: string | TranslateParams, fallback?: string) => string,
): string {
  if (!seconds) return t("trading.duration.none");
  const parts: string[] = [];
  const units: [number, string][] = [
    [86400, "trading.duration.day"],
    [3600, "trading.duration.hour"],
    [60, "trading.duration.minute"],
    [1, "trading.duration.second"],
  ];
  let left = seconds;
  for (const [size, key] of units) {
    const n = Math.floor(left / size);
    if (n > 0) parts.push(t(key, { n }));
    left -= n * size;
    if (parts.length === 2) break;
  }
  return parts.join(" ");
}

export function AssetStatusBadge({ status }: { status: string }) {
  const { t } = useLanguage();
  const key = `asset.status.${status}`;
  return <Tag tone={STATUS_TONE[status] ?? "neutral"}>{t(key, status)}</Tag>;
}

export function AssetOverviewView({
  data,
  mode,
  viewerRole,
  backHref,
  backLabel,
  onRefresh,
  onNotify,
  onFail,
  onDownloadDoc,
  onPreviewDoc,
  marketSlot,
  corporateSlot,
  staffSlot,
}: {
  data: AssetOverview | PublicAssetOverview;
  mode: "investor" | "public";
  viewerRole?: string;
  backHref: string;
  backLabel: string;
  onRefresh?: () => Promise<unknown> | void;
  onNotify?: (message: string) => void;
  onFail?: (err: unknown) => void;
  onDownloadDoc?: (cid: string, filename: string) => void;
  onPreviewDoc?: (cid: string, filename: string) => void;
  marketSlot?: ReactNode;
  corporateSlot?: ReactNode;
  staffSlot?: ReactNode;
}) {
  const { t, lang } = useLanguage();
  const locale = lang === "en" ? "en-US" : "vi-VN";
  const otp = usePaymentOtp();
  const [activePhotoIdx, setActivePhotoIdx] = useState(0);
  const [brokenCids, setBrokenCids] = useState<Record<string, boolean>>({});
  const [verifyingDocId, setVerifyingDocId] = useState<string | null>(null);
  const [qty, setQty] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    setActivePhotoIdx(0);
    setBrokenCids({});
    setVerifyingDocId(null);
    setQty("");
  }, [data.id]);

  const { header, action, investment, financials, legal, valuation, documents, market, governance, risks } = data;
  const lifecycleEnded = ["sold", "liquidating", "closed"].includes(header.display_status);
  const photos = header.photos ?? [];
  const activePhoto = photos[activePhotoIdx] ?? photos[0] ?? null;
  const subtypeLabel = t(`trading.subtype.${header.subtype}`, header.subtype);

  const priceNum = Number(action.price_raw || "0") / 1e6;
  const qtyInt = Math.max(0, Math.floor(Number(qty) || 0));
  const estCost = qtyInt * priceNum;
  const raisedMusdc = (action.sold_tokens * Number(action.price_raw || "0")) / 1e6;
  const softMusdc = (action.soft_cap_tokens * Number(action.price_raw || "0")) / 1e6;
  const hardMusdc = (action.hard_cap_tokens * Number(action.price_raw || "0")) / 1e6;

  const investor = mode === "investor" && "investor" in data ? data.investor : undefined;
  const remainingHardCap = Math.max(0, action.hard_cap_tokens - action.sold_tokens);
  const soldOut = action.hard_cap_tokens > 0 && remainingHardCap <= 0;
  const maxBuy = investor?.is_investor && action.offering_id
    ? Math.min(investor.remaining_tokens, remainingHardCap)
    : remainingHardCap;
  const minQty = remainingHardCap > 0 && remainingHardCap < (action.min_purchase_tokens || 1)
    ? remainingHardCap
    : (action.min_purchase_tokens || 1);
  const qtyTooLow = qty.trim() !== "" && qtyInt < minQty;
  const qtyOverLimit =
    qty.trim() !== "" &&
    Boolean(investor?.is_investor && action.offering_id && (
      (investor.limit_tokens > 0 && qtyInt > investor.remaining_tokens) || qtyInt > remainingHardCap
    ));
  const qtyError = qtyTooLow
    ? t("trading.asset.minError", { qty: n0(minQty) })
    : qtyOverLimit
      ? t("trading.asset.limitError", { qty: n0(maxBuy) })
      : null;
  const canSubscribe = Boolean(
    investor?.is_investor && investor?.can_subscribe && action.offering_id && action.offering_state === "open" && !soldOut,
  );

  async function handleSubscribe(e: FormEvent) {
    e.preventDefault();
    if (!action.offering_id || qtyInt <= 0) return;
    const amount = String(qtyInt);
    setSubmitting(true);
    try {
      await otp.guard({ tx_type: "OFFERING_SUBSCRIBE", target_id: action.offering_id, amount }, async (answer) => {
        await api.subscribeOffering(action.offering_id!, amount, answer);
        setQty("");
        onNotify?.(
          t("asset.action.subscribedOk", {
            qty: n0(qtyInt),
            symbol: data.symbol,
          }),
        );
        await onRefresh?.();
      });
    } catch (err) {
      if (onFail) onFail(err);
      else onNotify?.(friendlyError(err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <>
      <PageHead
        crumbs={
          <>
            <Link href={backHref}>{backLabel}</Link> / {header.title}
          </>
        }
        tags={
          <>
            <Tag tone="neutral">{subtypeLabel}</Tag>
            <AssetStatusBadge status={header.display_status} />
            {data.foreign_only && <Tag tone="legal">{t("asset.nq05Badge")}</Tag>}
          </>
        }
        title={header.title}
        sub={`${header.address}${header.province ? ` · ${header.province}` : ""}`}
        actions={
          mode === "investor" && data.offering_id && viewerRole !== "appraiser" ? (
            <Link href={`/dashboard/offerings/${data.offering_id}`} className="ds-btn ds-btn-secondary ds-btn-sm">
              {t("asset.action.openOfferingPage")}
            </Link>
          ) : undefined
        }
      />

      <div className="ds-split">
        <div className="ds-stack" style={{ gap: 24 }}>
          {/* 1. Header gallery & physical specs */}
          <section className="ds-panel" aria-labelledby="sec-gallery">
            <div className="ds-panel-head">
              <h2 id="sec-gallery">{t("asset.header.gallery")}</h2>
              <span className="ds-faint num">
                {data.symbol}
                {data.token_address ? ` · ${shortAddr(data.token_address)}` : ""}
              </span>
            </div>
            <div className="ds-panel-body ds-stack">
              {activePhoto ? (
                <div className="ds-stack" style={{ gap: 10 }}>
                  <figure className="ds-photo" style={{ minHeight: 240, maxHeight: 360 }}>
                    {!brokenCids[activePhoto.cid] ? (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img
                        src={activePhoto.url ? `${API_URL}${activePhoto.url}` : api.publicAssetMediaUrl(data.id, activePhoto.cid)}
                        alt={activePhoto.filename}
                        width={800}
                        height={300}
                        className="h-[300px] w-full object-cover"
                        onError={() => setBrokenCids((prev) => ({ ...prev, [activePhoto.cid]: true }))}
                      />
                    ) : (
                      <div className="flex h-[240px] flex-col items-center justify-center gap-2 bg-[var(--ds-sunken)] p-6 text-center">
                        <Building2 className="h-8 w-8 text-[var(--ds-ink-3)]" strokeWidth={1.5} aria-hidden="true" />
                        <strong className="text-sm text-[var(--ds-ink)]">{t("asset.photo.unavailable")}</strong>
                        <span className="ds-faint text-xs">{activePhoto.filename}</span>
                        {activePhoto.sha256 && (
                          <details className="text-xs text-[var(--ds-ink-3)]">
                            <summary className="cursor-pointer">{t("trading.techDetails")}</summary>
                            <div className="ds-hash mt-1 break-all">{activePhoto.sha256}</div>
                          </details>
                        )}
                      </div>
                    )}
                    <figcaption>{activePhoto.filename}</figcaption>
                  </figure>
                  {photos.length > 1 && (
                    <div className="flex flex-wrap gap-2">
                      {photos.map((p, idx) => (
                        <button
                          key={`${p.cid}-${idx}`}
                          type="button"
                          onClick={() => setActivePhotoIdx(idx)}
                          className={`ds-btn ds-btn-sm ${idx === activePhotoIdx ? "ds-btn-primary" : "ds-btn-secondary"}`}
                        >
                          {p.filename}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              ) : (
                <div className="ds-sunken flex items-center gap-3 text-sm text-[var(--ds-ink-2)]">
                  <Building2 className="h-5 w-5 text-[var(--ds-ink-3)]" strokeWidth={1.6} aria-hidden="true" />
                  <span>{t("asset.header.noPhotos")}</span>
                </div>
              )}

              <dl className="ds-figures">
                <div>
                  <dt>{t("asset.header.area")}</dt>
                  <dd>
                    {header.area_m2 != null ? n0(header.area_m2) : "—"}
                    <small>m²</small>
                  </dd>
                </div>
                <div>
                  <dt>{t("asset.header.landArea")}</dt>
                  <dd>
                    {header.land_area_m2 != null ? n0(header.land_area_m2) : "—"}
                    <small>m²</small>
                  </dd>
                </div>
                <div>
                  <dt>{t("asset.header.yearBuilt")}</dt>
                  <dd>{header.year_built ?? "—"}</dd>
                </div>
                <div>
                  <dt>{t("asset.header.floors")}</dt>
                  <dd>{header.floors ?? "—"}</dd>
                </div>
              </dl>

              {header.condition && (
                <p className="ds-muted text-sm">
                  <strong>{t("asset.header.condition")}:</strong> {header.condition}
                </p>
              )}
              {header.description && (
                <p className="ds-muted text-sm" style={{ whiteSpace: "pre-line" }}>
                  {header.description}
                </p>
              )}
            </div>
          </section>

          {/* 3. Investment Overview */}
          <section className="ds-panel" aria-labelledby="sec-invest">
            <div className="ds-panel-head">
              <h2 id="sec-invest">{t("asset.invest.title")}</h2>
              {investment.expected_yield_bps > 0 && (
                <Tag tone="good">
                  {t("asset.invest.yield")}: {pct(investment.expected_yield_bps)}
                </Tag>
              )}
            </div>
            <div className="ds-panel-body ds-stack">
              <dl className="ds-figures">
                <div>
                  <dt>{t("asset.invest.valuation")}</dt>
                  <dd>
                    {musdc(investment.valuation_raw)}
                    <small>mUSDC</small>
                  </dd>
                </div>
                <div>
                  <dt>{t("asset.invest.offeringValue")}</dt>
                  <dd>
                    {musdc(investment.offering_value_raw)}
                    <small>mUSDC</small>
                  </dd>
                </div>
                <div>
                  <dt>{t("asset.invest.yield")}</dt>
                  <dd>{investment.expected_yield_bps ? pct(investment.expected_yield_bps) : "—"}</dd>
                </div>
                <div>
                  <dt>{t("asset.invest.fee")}</dt>
                  <dd>{pct(investment.fee_bps)}</dd>
                </div>
              </dl>

              <table className="ds-table">
                <tbody>
                  <tr>
                    <td>{t("asset.invest.retained")}</td>
                    <td className="r num">
                      {t("trading.tokensCount", { count: n0(investment.retained_tokens) })} (
                      {investment.retained_pct.toLocaleString(locale)}%)
                    </td>
                  </tr>
                  <tr>
                    <td>{t("asset.invest.lockup")}</td>
                    <td className="r num">
                      {investment.retained_lockup_days > 0
                        ? t("trading.daysCount", { count: n0(investment.retained_lockup_days) })
                        : investment.token_lockup_seconds != null
                          ? formatDuration(investment.token_lockup_seconds, t)
                          : "—"}
                    </td>
                  </tr>
                  <tr>
                    <td>{t("asset.invest.foreignCap")}</td>
                    <td className="r num">
                      {investment.foreign_cap_bps != null ? pct(investment.foreign_cap_bps) : data.foreign_only ? "100%" : "—"}
                    </td>
                  </tr>
                  <tr>
                    <td>{t("asset.invest.maxHolders")}</td>
                    <td className="r num">{investment.max_holders ?? "—"}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>

          {/* 4. Planned Financials (P1 only) */}
          <section className="ds-panel" aria-labelledby="sec-fin">
            <div className="ds-panel-head">
              <h2 id="sec-fin">{t("asset.fin.title")}</h2>
            </div>
            <div className="ds-panel-body ds-stack">
              <Notice>{t("asset.fin.p1Note")}</Notice>
              <table className="ds-table">
                <tbody>
                  <tr>
                    <td>{t("asset.fin.annualRent")}</td>
                    <td className="r num">{financials.annual_rent_raw ? usdc(financials.annual_rent_raw) : "—"}</td>
                  </tr>
                  <tr>
                    <td>{t("asset.fin.expenses")}</td>
                    <td className="r num">{financials.annual_expenses_raw ? usdc(financials.annual_expenses_raw) : "—"}</td>
                  </tr>
                  <tr>
                    <td>{t("asset.fin.reserve")}</td>
                    <td className="r num">{financials.reserve_fund_raw ? usdc(financials.reserve_fund_raw) : "—"}</td>
                  </tr>
                  <tr>
                    <td>
                      <strong>{t("asset.fin.netCashflow")}</strong>
                    </td>
                    <td className="r num">
                      <strong>{financials.net_cashflow_raw ? usdc(financials.net_cashflow_raw) : "—"}</strong>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>

          {/* 5. Legal Summary (masked GCN, SPV, Compliance checklist, EIP-712 signatures) */}
          <section className="ds-panel" aria-labelledby="sec-legal">
            <div className="ds-panel-head">
              <h2 id="sec-legal">{t("asset.legal.title")}</h2>
              <Tag tone={legal.signatures.complete ? "good" : "legal"}>
                {legal.signatures.complete ? t("asset.legal.signed") : t("asset.legal.pendingSig")}
              </Tag>
            </div>
            <div className="ds-panel-body ds-stack">
              <div className="ds-seal">
                <div className="ds-seal-mark" aria-hidden="true" style={{ whiteSpace: "pre-line" }}>
                  {t("asset.legal.sealMark")}
                </div>
                <dl className="ds-dl">
                  <dt>{t("asset.legal.certNo")}</dt>
                  <dd className="num">{legal.certificate.number_masked || "—"}</dd>
                  <dt>{t("asset.legal.issueNo")}</dt>
                  <dd className="num">{legal.certificate.issue_no_masked || "—"}</dd>
                  <dt>{t("asset.legal.certHash")}</dt>
                  <dd>
                    {legal.certificate.sha256 ? (
                      <details className="text-xs">
                        <summary className="cursor-pointer ds-muted">{t("trading.techDetails")}</summary>
                        <div className="ds-hash mt-1 break-all">{legal.certificate.sha256}</div>
                      </details>
                    ) : (
                      "—"
                    )}
                  </dd>
                  <dt>{t("asset.legal.parcel")}</dt>
                  <dd>
                    {[legal.certificate.parcel_no, legal.certificate.map_sheet].filter(Boolean).join(" / ") || "—"}
                  </dd>
                  <dt>{t("asset.legal.landUse")}</dt>
                  <dd>
                    {[legal.certificate.land_purpose, legal.certificate.land_term, legal.certificate.ownership_form]
                      .filter(Boolean)
                      .join(" · ") || "—"}
                  </dd>
                </dl>
              </div>

              {legal.spv && (
                <div className="ds-sunken">
                  <dl className="ds-dl">
                    <dt>{t("asset.legal.spvName")}</dt>
                    <dd>
                      <strong>{legal.spv.name}</strong>
                    </dd>
                    <dt>{t("asset.legal.enterpriseCode")}</dt>
                    <dd className="num">{legal.spv.enterprise_code || "—"}</dd>
                    <dt>{t("asset.legal.spvStatus")}</dt>
                    <dd>
                      <Tag tone={legal.spv.status === "registered" ? "good" : "review"}>
                        {t(`asset.spv.${legal.spv.status}`, legal.spv.status)}
                      </Tag>
                    </dd>
                    {legal.spv.registered_address && (
                      <>
                        <dt>{t("asset.legal.spvAddress")}</dt>
                        <dd>{legal.spv.registered_address}</dd>
                      </>
                    )}
                  </dl>
                </div>
              )}

              <div>
                <h3 style={{ marginBottom: 8 }}>{t("asset.legal.checklistTitle")}</h3>
                <ul className="ds-check">
                  {legal.checklist.map((item) => (
                    <li key={item.key}>
                      <Tag tone={item.passed ? "good" : "action"}>
                        {item.passed ? t("asset.common.passed") : t("asset.common.unconfirmed")}
                      </Tag>
                      <span>
                        {t(`trading.legalItem.${item.key}`, item.key)}
                        {item.note && <span className="block ds-faint">{item.note}</span>}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>

              <div>
                <h3 style={{ marginBottom: 8 }}>{t("asset.legal.sigTitle")}</h3>
                <div className="ds-grid2">
                  <div className="ds-sunken">
                    <div className="flex items-center justify-between gap-2">
                      <strong className="text-sm">{t("asset.legal.sigIssuer")}</strong>
                      <Tag tone={legal.signatures.issuer ? "good" : "action"}>
                        {legal.signatures.issuer ? t("asset.legal.signed") : t("asset.legal.pendingSig")}
                      </Tag>
                    </div>
                    {legal.signatures.issuer && (
                      <details className="mt-2 text-xs text-[var(--ds-ink-2)]">
                        <summary className="cursor-pointer ds-faint">{t("trading.techDetails")}</summary>
                        <div className="mt-1 space-y-1">
                          <div className="ds-hash">
                            {t("trading.signerLabel")}: {shortAddr(legal.signatures.issuer.signer_address)}
                          </div>
                          {legal.signatures.issuer.tx_hash && (
                            <div className="ds-hash">
                              {t("trading.txLabel")}: {shortAddr(legal.signatures.issuer.tx_hash)}
                            </div>
                          )}
                        </div>
                      </details>
                    )}
                  </div>
                  <div className="ds-sunken">
                    <div className="flex items-center justify-between gap-2">
                      <strong className="text-sm">{t("asset.legal.sigCompliance")}</strong>
                      <Tag tone={legal.signatures.compliance ? "good" : "action"}>
                        {legal.signatures.compliance ? t("asset.legal.signed") : t("asset.legal.pendingSig")}
                      </Tag>
                    </div>
                    {legal.signatures.compliance && (
                      <details className="mt-2 text-xs text-[var(--ds-ink-2)]">
                        <summary className="cursor-pointer ds-faint">{t("trading.techDetails")}</summary>
                        <div className="mt-1 space-y-1">
                          <div className="ds-hash">
                            {t("trading.signerLabel")}: {shortAddr(legal.signatures.compliance.signer_address)}
                          </div>
                          {legal.signatures.compliance.tx_hash && (
                            <div className="ds-hash">
                              {t("trading.txLabel")}: {shortAddr(legal.signatures.compliance.tx_hash)}
                            </div>
                          )}
                        </div>
                      </details>
                    )}
                  </div>
                </div>
              </div>
            </div>
          </section>

          {/* 6. Valuation & AI comparison */}
          <section className="ds-panel" aria-labelledby="sec-val">
            <div className="ds-panel-head">
              <h2 id="sec-val" className="inline-flex items-center gap-2">
                <TrendingUp className="h-4 w-4 text-[var(--ds-jade)]" strokeWidth={1.75} aria-hidden="true" />
                {t("asset.val.title")}
              </h2>
              {valuation.valid_until && (
                <span className="ds-faint text-xs">
                  {t("asset.val.validUntil")}: {isoTime(valuation.valid_until)}
                </span>
              )}
            </div>
            <div className="ds-panel-body ds-stack">
              <dl className="ds-figures">
                <div>
                  <dt>{t("asset.val.current")}</dt>
                  <dd>
                    {valuation.current_usdc ? musdc(valuation.current_usdc) : "—"}
                    <small>mUSDC</small>
                  </dd>
                </div>
                <div>
                  <dt>{t("asset.val.aiEstimate")}</dt>
                  <dd>
                    {valuation.ai?.estimate_usdc ? musdc(valuation.ai.estimate_usdc) : "—"}
                    <small>mUSDC</small>
                  </dd>
                </div>
                <div>
                  <dt>{t("asset.val.aiRange")}</dt>
                  <dd className="num" style={{ fontSize: 16 }}>
                    {valuation.ai?.low_usdc && valuation.ai?.high_usdc
                      ? `${musdc(valuation.ai.low_usdc)} – ${musdc(valuation.ai.high_usdc)}`
                      : "—"}
                  </dd>
                </div>
                <div>
                  <dt>{t("asset.val.deviation")}</dt>
                  <dd className="num">
                    {valuation.ai?.deviation_pct != null
                      ? `${valuation.ai.deviation_pct > 0 ? "+" : ""}${valuation.ai.deviation_pct}%`
                      : "—"}
                  </dd>
                </div>
              </dl>

              {valuation.reports.length > 0 && (
                <table className="ds-table">
                  <thead>
                    <tr>
                      <th>{t("asset.val.appraiser")}</th>
                      <th className="r">{t("asset.val.value")}</th>
                      <th>{t("asset.val.validUntil")}</th>
                      <th>{t("asset.val.eip712")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {valuation.reports.map((r, idx) => (
                      <tr key={`${r.appraiser}-${r.report_hash}-${idx}`}>
                        <td>
                          <div>
                            {r.appraiser_label || (/^0x[0-9a-fA-F]{40}$/.test(r.appraiser) ? shortAddr(r.appraiser) : r.appraiser)}
                          </div>
                          <div className="ds-hash" title={r.report_hash}>
                            {r.report_hash ? `${r.report_hash.slice(0, 14)}…` : "—"}
                          </div>
                        </td>
                        <td className="r num">{r.value_usdc ? usdc(r.value_usdc) : "—"}</td>
                        <td className="nowrap">{isoTime(r.valid_until)}</td>
                        <td>
                          <Tag tone={r.signed ? "good" : "action"}>
                            {r.signed
                              ? t("trading.asset.signedDigital")
                              : t(`trading.valStatus.${r.status.toLowerCase()}`, r.status)}
                          </Tag>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}

              {valuation.history.length > 0 && (
                <div>
                  <h3 style={{ marginBottom: 8 }}>{t("asset.val.history")}</h3>
                  <table className="ds-table">
                    <thead>
                      <tr>
                        <th>#</th>
                        <th className="r">{t("asset.val.value")}</th>
                        <th>{t("trading.asset.valRecord")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {valuation.history.map((h) => (
                        <tr key={`${h.index}-${h.tx_hash}`}>
                          <td className="num">#{h.index}</td>
                          <td className="r num">{usdc(h.value_usdc)}</td>
                          <td className="ds-hash">#{h.block}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </section>

          {/* 7. Documents with SHA-256 hash & on-chain check */}
          <section className="ds-panel" aria-labelledby="sec-docs">
            <div className="ds-panel-head">
              <h2 id="sec-docs" className="inline-flex items-center gap-2">
                <FileCheck2 className="h-4 w-4 text-[var(--ds-blue)]" strokeWidth={1.75} aria-hidden="true" />
                {t("asset.docs.title")}
              </h2>
              <Tag
                tone={
                  documents.onchain_verification.status === "verified"
                    ? "good"
                    : documents.onchain_verification.status === "mismatch"
                      ? "bad"
                      : "neutral"
                }
              >
                {t(`asset.verify.${documents.onchain_verification.status}`, documents.onchain_verification.status)}
              </Tag>
            </div>
            <div className="ds-panel-body ds-stack">
              {documents.items.length === 0 ? (
                <p className="ds-faint">{t("asset.docs.empty")}</p>
              ) : (
                <table className="ds-table">
                  <thead>
                    <tr>
                      <th>{t("asset.docs.colDoc")}</th>
                      <th>{t("trading.asset.docChecksum")}</th>
                      <th>{t("asset.docs.colSize")}</th>
                      <th className="r">{t("asset.docs.colCheck")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {documents.items.map((doc) => {
                      const expanded = verifyingDocId === doc.id;
                      return (
                        <tr key={doc.id}>
                          <td>
                            <div className="font-medium">{doc.filename}</div>
                            <div className="ds-faint text-xs">
                              {t(DOC_CAT_KEY[doc.category] ?? "asset.docs.cat.supporting", doc.category)}
                            </div>
                            {expanded && (
                              <div className="ds-sunken mt-2 space-y-1 text-xs">
                                <div className="flex items-center gap-2">
                                  <strong>{t("asset.docs.statusLabel")}:</strong>
                                  <Tag
                                    tone={
                                      doc.onchain_status === "verified" || doc.onchain_status === "hash_recorded"
                                        ? "good"
                                        : doc.onchain_status === "mismatch"
                                          ? "bad"
                                          : "neutral"
                                    }
                                  >
                                    {t(`asset.verify.${doc.onchain_status}`, doc.onchain_status)}
                                  </Tag>
                                </div>
                                <details className="mt-1">
                                  <summary className="cursor-pointer ds-faint">{t("trading.techDetails")}</summary>
                                  <div className="mt-1.5 space-y-1">
                                    <div>
                                      <strong>{t("asset.docs.fileHash")}:</strong> <span className="ds-hash">{doc.sha256}</span>
                                    </div>
                                    <div>
                                      <strong>{t("asset.docs.onchainHash")}:</strong>{" "}
                                      <span className="ds-hash">
                                        {documents.onchain_verification.onchain_sha256 || "—"}
                                      </span>
                                    </div>
                                    {documents.onchain_verification.computed_sha256 && (
                                      <div>
                                        <strong>{t("asset.docs.computedHash")}:</strong>{" "}
                                        <span className="ds-hash">{documents.onchain_verification.computed_sha256}</span>
                                      </div>
                                    )}
                                    <div>
                                      <strong>{t("trading.asset.docId")}:</strong>{" "}
                                      <span className="ds-hash">
                                        {documents.onchain_verification.metadata_cid || doc.cid || "—"}
                                      </span>
                                    </div>
                                    {documents.onchain_verification.registry && (
                                      <div>
                                        <strong>{t("trading.asset.docRegistry")}:</strong>{" "}
                                        <span className="ds-hash">{documents.onchain_verification.registry}</span>
                                      </div>
                                    )}
                                  </div>
                                </details>
                              </div>
                            )}
                          </td>
                          <td className="ds-hash" title={doc.sha256}>
                            {doc.sha256 ? `${doc.sha256.slice(0, 14)}…` : "—"}
                          </td>
                          <td className="nowrap ds-faint">{sizeLabel(doc.size_bytes, t)}</td>
                          <td className="r nowrap">
                            <div className="inline-flex flex-wrap justify-end gap-1.5">
                              <button
                                type="button"
                                className="ds-btn ds-btn-secondary ds-btn-sm"
                                onClick={() => setVerifyingDocId(expanded ? null : doc.id)}
                              >
                                <ShieldCheck className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                                {expanded ? t("asset.docs.verifyClose") : t("asset.docs.verifyBtn")}
                              </button>
                              {mode === "investor" && doc.downloadable && isDocx(doc) && onPreviewDoc && (
                                <button
                                  type="button"
                                  className="ds-btn ds-btn-quiet ds-btn-sm"
                                  onClick={() => onPreviewDoc(doc.cid, doc.filename)}
                                  aria-label={t("asset.docs.view")}
                                  title={t("asset.docs.view")}
                                >
                                  <Eye className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                                </button>
                              )}
                              {mode === "investor" && doc.downloadable && onDownloadDoc && (
                                <button
                                  type="button"
                                  className="ds-btn ds-btn-quiet ds-btn-sm"
                                  onClick={() => onDownloadDoc(doc.cid, doc.filename)}
                                  aria-label={t("asset.docs.download")}
                                  title={t("asset.docs.download")}
                                >
                                  <Download className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>
          </section>

          {/* 8. Market */}
          {marketSlot ?? (
            <section className="ds-panel" aria-labelledby="sec-market">
              <div className="ds-panel-head">
                <h2 id="sec-market" className="inline-flex items-center gap-2">
                  <Landmark className="h-4 w-4 text-[var(--ds-blue)]" strokeWidth={1.75} aria-hidden="true" />
                  {t("asset.market.title")}
                </h2>
                <Tag tone={market.trading_halted ? "action" : market.orderbook_enabled ? "good" : "neutral"}>
                  {market.trading_halted
                    ? t("asset.market.halted")
                    : market.orderbook_enabled
                      ? t("asset.market.open")
                      : t("asset.market.closed")}
                </Tag>
              </div>
              <div className="ds-panel-body ds-stack">
                {market.orderbook_enabled ? (
                  <dl className="ds-dl">
                    <dt>{t("asset.market.lastTrade")}</dt>
                    <dd className="num">
                      {market.last_trade_price_raw
                        ? t("trading.perToken", { price: usdc(market.last_trade_price_raw) })
                        : t("asset.market.noTrades")}
                    </dd>
                    <dt>{t("asset.market.openOrders")}</dt>
                    <dd className="num">{n0(market.open_orders ?? 0)}</dd>
                    <dt>{t("asset.market.escrowListings")}</dt>
                    <dd className="num">{n0(market.active_escrow_listings)}</dd>
                  </dl>
                ) : (
                  <p className="ds-muted text-sm">{t("asset.market.notOpen")}</p>
                )}
                {mode === "public" && (
                  <div>
                    <Link href="/login" className="ds-btn ds-btn-secondary ds-btn-sm">
                      {t("asset.market.loginToTrade")}
                    </Link>
                  </div>
                )}
                {mode === "investor" && (!viewerRole || viewerRole === "investor") && market.active_escrow_listings > 0 && (
                  <div>
                    <Link href="/dashboard/market" className="ds-btn ds-btn-secondary ds-btn-sm">
                      {t("asset.market.goMarket")} ({market.active_escrow_listings})
                    </Link>
                  </div>
                )}
              </div>
            </section>
          )}

          {/* 8b. Corporate actions (buyback / liquidation) */}
          {corporateSlot}

          {/* 9. Governance & Disclosures */}
          <section className="ds-panel" aria-labelledby="sec-gov">
            <div className="ds-panel-head">
              <h2 id="sec-gov" className="inline-flex items-center gap-2">
                <Vote className="h-4 w-4 text-[var(--ds-jade)]" strokeWidth={1.75} aria-hidden="true" />
                {t("asset.gov.title")}
              </h2>
              <Tag tone={governance.enabled ? "good" : "neutral"}>
                {governance.enabled ? t("asset.gov.onchain") : t("asset.gov.notActiveTag")}
              </Tag>
            </div>
            <div className="ds-panel-body ds-stack">
              {!governance.enabled ? (
                <p className="ds-faint text-sm">{t("asset.gov.notEnabled")}</p>
              ) : (
                <>
                  <div>
                    <h3 style={{ marginBottom: 8 }}>{t("asset.gov.open")}</h3>
                    {governance.open_proposals.length === 0 ? (
                      <p className="ds-faint text-sm">{t("asset.gov.noOpen")}</p>
                    ) : (
                      <ul className="ds-check">
                        {governance.open_proposals.map((p) => (
                          <li key={p.id}>
                            <Tag tone="review">{t(`trading.govState.${p.state.toLowerCase()}`, p.state)}</Tag>
                            <span>
                              <strong>{p.description}</strong>
                              <span className="block ds-faint num">
                                {t("trading.asset.govVotes", {
                                  forVotes: tokens(p.for_votes),
                                  againstVotes: tokens(p.against_votes),
                                })}
                              </span>
                              <details className="mt-0.5 text-xs ds-faint">
                                <summary className="cursor-pointer">{t("trading.techDetails")}</summary>
                                <span className="num">
                                  {t("trading.asset.govBlockRange", { start: p.vote_start, end: p.vote_end })}
                                </span>
                              </details>
                            </span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                  <div>
                    <h3 style={{ marginBottom: 8 }}>{t("asset.gov.executed")}</h3>
                    {governance.executed_decisions.length === 0 ? (
                      <p className="ds-faint text-sm">{t("asset.gov.noExecuted")}</p>
                    ) : (
                      <ul className="ds-check">
                        {governance.executed_decisions.map((p) => (
                          <li key={p.id}>
                            <Tag tone="good">{t("asset.gov.executedTag")}</Tag>
                            <span>
                              <strong>{p.description}</strong>
                              {p.execute_tx && (
                                <details className="mt-0.5 text-xs ds-faint">
                                  <summary className="cursor-pointer">{t("trading.techDetails")}</summary>
                                  <span className="ds-hash">
                                    {t("trading.txLabel")}: {shortAddr(p.execute_tx)}
                                  </span>
                                </details>
                              )}
                            </span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </>
              )}
              {mode === "investor" ? (
                <div>
                  <h3 style={{ marginBottom: 8 }}>{t("disc.assetSection")}</h3>
                  <AssetDisclosuresBlock assetId={data.id} />
                </div>
              ) : null}
            </div>
          </section>

          {/* 10. Risks & SPV Interest Notice */}
          <section className="ds-panel" aria-labelledby="sec-risks">
            <div className="ds-panel-head">
              <h2 id="sec-risks" className="inline-flex items-center gap-2">
                <ShieldAlert className="h-4 w-4 text-[var(--ds-rose)]" strokeWidth={1.75} aria-hidden="true" />
                {t("asset.risks.title")}
              </h2>
            </div>
            <div className="ds-panel-body ds-stack">
              <Notice tone="legal">{risks.spv_interest_notice}</Notice>
              <ul className="ds-check">
                {risks.items.map((r) => (
                  <li key={r.code}>
                    <Tag tone={r.code === "nq05_restriction" ? "legal" : "action"}>{t("asset.common.note")}</Tag>
                    <span>
                      <strong>{r.title}</strong>
                      <span className="block ds-muted">{r.detail}</span>
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          </section>

          {staffSlot}
        </div>

        {/* 2. Sticky Action Block */}
        <aside className="ds-panel ds-sticky ds-buybox" aria-labelledby="sec-action">
          <div className="ds-panel-head">
            <h2 id="sec-action">
              {lifecycleEnded
                ? t("asset.action.lifecycleTitle")
                : mode === "public"
                  ? t("asset.action.publicTitle")
                  : t("asset.action.title")}
            </h2>
            <AssetStatusBadge status={header.display_status} />
          </div>
          <div className="ds-panel-body ds-stack">
            {lifecycleEnded && (
              <p className="ds-muted text-sm" role="status">
                {header.display_status === "sold"
                  ? t("asset.action.soldNote")
                  : header.display_status === "liquidating"
                    ? t("asset.action.liquidatingNote")
                    : t("asset.action.closedNote")}
              </p>
            )}
            {!lifecycleEnded && (
            <>
            <dl className="ds-dl">
              <dt>{t("asset.action.price")}</dt>
              <dd className="num">
                <strong>{musdc(action.price_raw)} mUSDC</strong>
              </dd>
              <dt>{t("asset.action.minBuy")}</dt>
              <dd className="num">{t("trading.tokensCount", { count: n0(action.min_purchase_tokens) })}</dd>
              <dt>{t("asset.action.closesAt")}</dt>
              <dd>{isoTime(action.closes_at)}</dd>
            </dl>

            {action.hard_cap_tokens > 0 && (
              <div className="ds-stack" style={{ gap: 6 }}>
                <div className="flex justify-between text-xs text-[var(--ds-ink-2)]">
                  <span>
                    {t("asset.action.progress")} ({t("asset.action.softHard")})
                  </span>
                  <span className="num font-semibold">{action.progress_pct}%</span>
                </div>
                <CapBar raised={raisedMusdc} softCap={softMusdc} hardCap={hardMusdc} />
              </div>
            )}

            {data.foreign_only && <Notice tone="legal">{t("asset.nq05Hint")}</Notice>}

            {mode === "investor" && investor?.is_investor && (
              <div className="ds-sunken ds-stack" style={{ gap: 8 }}>
                <div className="flex items-center justify-between text-xs">
                  <span>{t("asset.action.kycSummary")}</span>
                  <Tag tone={investor.verified ? "good" : "action"}>
                    {t("asset.action.tier")} {investor.tier}
                  </Tag>
                </div>
                <div className="flex items-center justify-between text-xs text-[var(--ds-ink-2)]">
                  <span>{t("asset.action.residency")}</span>
                  <span>
                    {investor.residency_country == null || investor.residency_country <= 0
                      ? t("asset.action.residencyMissing")
                      : investor.residency_country === 704
                        ? t("asset.action.residencyVn")
                        : `${t("asset.action.residencyForeign")} (${investor.residency_country})`}
                  </span>
                </div>
                {action.offering_id && (
                  <div className="flex items-center justify-between text-xs text-[var(--ds-ink-2)]">
                    <span>{t("asset.action.remainingLimit")}</span>
                    <span className="num font-semibold">
                      {t("trading.tokensCount", { count: n0(investor.remaining_tokens) })}
                    </span>
                  </div>
                )}
              </div>
            )}

            {mode === "investor" && investor?.warnings && investor.warnings.length > 0 && (() => {
              const blocking = investor.warnings.filter((w) => w.severity === "error");
              const soft = investor.warnings.filter((w) => w.severity !== "error");
              const msgFor = (w: { code: string; severity: string; message: string }) =>
                w.code === "residency_claim_missing" && w.severity !== "error"
                  ? t("asset.warning.residency_claim_missing_soft", w.message)
                  : t(`asset.warning.${w.code}`, w.message);
              return (
                <>
                  {blocking.length > 0 && (
                    <div className="ds-err-box ds-stack" style={{ gap: 8 }} role="alert">
                      {blocking.map((w) => (
                        <div key={w.code} className="flex items-start gap-2 text-xs">
                          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                          <span>{msgFor(w)}</span>
                        </div>
                      ))}
                      <Link href="/dashboard/kyc" className="ds-link text-xs">
                        {t("asset.action.goKyc")} →
                      </Link>
                    </div>
                  )}
                  {soft.length > 0 && (
                    <div className="ds-sunken ds-stack" style={{ gap: 8 }} role="status">
                      {soft.map((w) => (
                        <div key={w.code} className="ds-note warn text-xs">
                          {msgFor(w)}
                        </div>
                      ))}
                      <Link href="/dashboard/kyc" className="ds-link text-xs">
                        {t("asset.action.goKyc")} →
                      </Link>
                    </div>
                  )}
                </>
              );
            })()}

            {mode === "investor" && investor?.is_investor && (
              <form className="ds-stack" onSubmit={handleSubscribe}>
                <div className="ds-field">
                  <label htmlFor="subscribe-qty">{t("asset.action.amount")}</label>
                  <div className="ds-affix">
                    <input
                      id="subscribe-qty"
                      name="quantity"
                      type="number"
                      min={minQty}
                      max={maxBuy > 0 ? maxBuy : undefined}
                      step={1}
                      autoComplete="off"
                      aria-invalid={qtyError ? "true" : undefined}
                      className="ds-input num"
                      value={qty}
                      onChange={(e) => setQty(e.target.value)}
                      placeholder={String(minQty)}
                      disabled={!canSubscribe || submitting}
                    />
                    <span>{data.symbol}</span>
                  </div>
                  {qtyError && <span className="ds-error">{qtyError}</span>}
                </div>
                {soldOut && <p className="ds-faint text-xs">{t("asset.action.soldOut")}</p>}
                {qtyInt > 0 && (
                  <div className="ds-cost">
                    <span>{t("asset.action.estimated")}</span>
                    <strong>{estCost.toLocaleString(locale)} mUSDC</strong>
                  </div>
                )}
                <Button
                  type="submit"
                  variant="primary"
                  block
                  disabled={!canSubscribe || submitting || qtyInt <= 0 || Boolean(qtyError)}
                >
                  <CheckCircle2 className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  {submitting ? t("asset.action.subscribing") : t("asset.action.subscribe")}
                </Button>
                <p className="ds-faint text-xs">{t("asset.action.orderbookNote")}</p>
              </form>
            )}

            {mode === "investor" && !investor?.is_investor && (
              <div className="ds-sunken text-xs text-[var(--ds-ink-2)]">
                <FileText className="mb-1 h-4 w-4 text-[var(--ds-ink-3)]" strokeWidth={1.75} aria-hidden="true" />
                <p>
                  {t("asset.action.staffView")} (
                  {t(`trading.role.${investor?.role ?? "staff"}`, investor?.role ?? "staff")}).
                </p>
              </div>
            )}

            {mode === "public" && (
              <div className="ds-stack" style={{ gap: 10 }}>
                <p className="ds-muted text-sm">{t("asset.action.publicHint")}</p>
                <Link href="/login" className="ds-btn ds-btn-primary ds-block">
                  {t("asset.action.loginCta")}
                </Link>
                <Link href="/register" className="ds-btn ds-btn-secondary ds-block">
                  {t("asset.action.registerCta")}
                </Link>
              </div>
            )}
            </>
            )}
          </div>
        </aside>
      </div>
      {otp.modal}
    </>
  );
}
