"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { Eye, FilePlus2, FileSignature } from "lucide-react";
import { AppShell, useShell } from "@/components/AppShell";
import { AssetOverviewView } from "@/components/asset/AssetOverviewView";
import { InvestorCorporateBlock } from "@/components/corporate/InvestorCorporateBlock";
import { CompactOrderBookPanel } from "@/components/orderbook/CompactOrderBookPanel";
import { Field, Tag } from "@/components/ds/primitives";
import type { Tone } from "@/components/ds/states";
import { SignatureBadges } from "@/components/ui/DocSignatures";
import { DocxViewerModal } from "@/components/ui/DocxViewerModal";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { useLanguage } from "@/context/LanguageContext";
import { api, type OcrExtraction, type SignPurpose } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import {
  TOKEN_DECIMALS,
  USDC_DECIMALS,
  friendlyError,
  toRaw,
  usdc,
} from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

const isDocx = (filename: string, contentType: string) =>
  filename.toLowerCase().endsWith(".docx") || contentType.includes("wordprocessingml");

function tone(status: string | undefined): Tone {
  return status === "verified" ? "good" : status === "mismatch" ? "bad" : "action";
}

function sizeLabel(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function AssetPage() {
  const params = useParams<{ id: string }>();
  const assetId = Number(params.id);
  const { user } = useAuth();
  const { role, notify, fail, refreshUsdc } = useShell();
  const { t } = useLanguage();
  const { busy, run } = useBusy();
  const router = useRouter();

  const isStaff = role !== "investor";
  const isIssuer = role === "issuer";
  const canOcr = role === "issuer" || role === "compliance" || role === "admin";

  const [viewing, setViewing] = useState<{ cid: string; filename: string } | null>(null);
  const [ocr, setOcr] = useState<OcrExtraction | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  const overviewQ = useData(
    async () => {
      if (!Number.isInteger(assetId) || assetId <= 0) {
        throw new Error(t("trading.asset.invalidId"));
      }
      const res = await api.assetOverview(assetId);
      setLoadError(null);
      return res;
    },
    (err) => setLoadError(friendlyError(err)),
    params.id,
  );

  const staffQ = useData(
    async () => {
      if (!isStaff || !Number.isInteger(assetId) || assetId <= 0) return null;
      const asset = await api.assetDetail(assetId);
      const tokenized = asset.status !== "draft";
      const [sales] = await Promise.all([
        tokenized ? api.listSales().catch(() => []) : Promise.resolve([]),
      ]);
      return {
        asset,
        sale: sales.find((s) => s.asset_id === assetId) ?? null,
      };
    },
    () => undefined,
    `${params.id}:${role}`,
  );

  useEffect(() => {
    if (!Number.isInteger(assetId) || assetId <= 0 || !canOcr) return;
    let cancelled = false;
    void api
      .listAssetOcr(assetId)
      .then((rows) => {
        if (!cancelled && rows?.[0]) setOcr(rows[0]);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [assetId, canOcr]);

  const reloadAll = async () => {
    await Promise.all([overviewQ.reload(), staffQ.reload(), refreshUsdc().catch(() => undefined)]);
  };

  const runOcr = (documentId: number) =>
    void run(`ocr-${documentId}`, async () => {
      try {
        const fd = new FormData();
        fd.append("document_id", String(documentId));
        const res = await api.ocrAssetDocument(assetId, fd);
        setOcr(res);
        notify(
          res.warnings?.length
            ? t("trading.asset.ocrWarnings", { count: res.warnings.length })
            : t("trading.asset.ocrClean"),
        );
      } catch (err) {
        fail(err);
      }
    });

  function onUpload(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const fd = new FormData(form);
    const body = new FormData();
    for (const f of fd.getAll("files")) if (f instanceof File && f.size > 0) body.append("files", f);
    const area = String(fd.get("area_m2") || "").trim();
    const legal = String(fd.get("legal_status") || "").trim();
    if (area) body.append("area_m2", area);
    if (legal) body.append("legal_status", legal);
    void run("upload", async () => {
      try {
        await api.uploadDocuments(assetId, body);
        notify(t("trading.asset.uploadOk"));
        form.reset();
        await reloadAll();
      } catch (err) {
        fail(err);
      }
    });
  }

  function onOpenSale(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    void run("sale", async () => {
      try {
        await api.openSale({
          asset_id: assetId,
          amount: toRaw(String(fd.get("amount") || ""), TOKEN_DECIMALS),
          price_per_token: toRaw(String(fd.get("price") || ""), USDC_DECIMALS),
        });
        notify(t("trading.asset.openSaleOk"));
        await reloadAll();
      } catch (err) {
        fail(err);
      }
    });
  }

  function onValuation(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const value = String(new FormData(form).get("valuation") || "");
    void run("valuation", async () => {
      try {
        const res = await api.updateValuation(assetId, toRaw(value, USDC_DECIMALS));
        notify(t("trading.asset.valuationOk", { amount: usdc(res.valuation) }));
        form.reset();
        await reloadAll();
      } catch (err) {
        fail(err);
      }
    });
  }

  const generateDeed = () =>
    run("deed", async () => {
      try {
        const res = await api.generateDeed(assetId);
        notify(res.tx_hash ? t("trading.asset.deedPublishedOk") : t("trading.asset.deedDraftOk"));
        await reloadAll();
        setViewing({ cid: res.document.cid, filename: res.document.filename });
      } catch (err) {
        fail(err);
      }
    });

  const removeDraft = () => {
    if (!window.confirm(t("trading.asset.deleteDraftConfirm"))) return;
    void run("delete", async () => {
      try {
        await api.deleteDraft(assetId);
        notify(t("trading.asset.deleteDraftOk"));
        router.push("/dashboard");
      } catch (err) {
        fail(err);
      }
    });
  };

  const signDoc = (cid: string, purpose: SignPurpose) =>
    run(`sign-${purpose}-${cid}`, async () => {
      try {
        const res = await api.signDocument(assetId, cid, purpose);
        notify(
          purpose === "issuer_attest"
            ? t("trading.asset.signIssuerOk")
            : res.signatures.complete
              ? t("trading.asset.signCompleteOk")
              : t("trading.asset.signComplianceOk"),
        );
        await reloadAll();
      } catch (err) {
        fail(err);
      }
    });

  const download = (cid: string, filename: string) =>
    void run(`dl-${cid}`, async () => {
      try {
        await api.downloadDocument(assetId, cid, filename);
      } catch (err) {
        fail(err);
      }
    });

  const backHref = role === "compliance" ? "/dashboard/review" : "/dashboard";
  const backLabel = role === "compliance" ? t("asset.back.dossiers") : t("asset.back.dashboard");

  const overview = overviewQ.data;
  if (!overview) {
    if (loadError) {
      return (
        <section className="ds-panel">
          <div className="ds-empty">
            <div className="ds-err-box">
              {t("asset.loadError")}: {loadError}
            </div>
            <Link className="ds-btn ds-btn-secondary" href={backHref}>
              ← {backLabel}
            </Link>
          </div>
        </section>
      );
    }
    return <p className="ds-empty">{t("asset.loading")}</p>;
  }

  const staffData = staffQ.data;
  const asset = staffData?.asset;
  const sale = staffData?.sale;
  const isDraft = asset?.status === "draft";
  const isOwner = Boolean(asset && isIssuer && asset.issuer_id === user?.id);
  const linked = asset?.dossier ?? null;
  const signing = asset?.doc_signing;
  const saleBlocked = Boolean(signing?.gate && !signing.deed_signed);

  const canExportHolders = isOwner || role === "compliance" || role === "auditor";
  const staffSlot =
    isStaff && asset ? (
      <section className="ds-panel" aria-labelledby="sec-staff-tools">
        <div className="ds-panel-head">
          <h2 id="sec-staff-tools">{t("asset.staff.tools")}</h2>
          <Tag tone="review">{t(`trading.role.${role}`, role)}</Tag>
        </div>
        <div className="ds-panel-body ds-stack">
          <div className="ds-row">
            {linked && role !== "property_manager" && (
              <Link className="ds-btn ds-btn-secondary ds-btn-sm" href={`/dashboard/dossiers/${linked.dossier_id}`}>
                {t("trading.asset.staffDossierLink", { id: linked.dossier_id })}
              </Link>
            )}
            {linked?.offering_id && role !== "appraiser" && (
              <Link className="ds-btn ds-btn-secondary ds-btn-sm" href={`/dashboard/offerings/${linked.offering_id}`}>
                {t("trading.asset.staffOfferingLink", { id: linked.offering_id })}
              </Link>
            )}
            {!isDraft && canExportHolders && (
              <ExportCsvButton
                path={`/export/holders/${assetId}.csv`}
                filename={`holders-${asset.symbol}.csv`}
                label={t("trading.asset.exportHolders")}
                onError={(m) => notify(m, "err")}
              />
            )}
          </div>

          {isDraft && isOwner && (
            <div className="ds-sunken flex flex-wrap items-center justify-between gap-3 text-sm">
              <span>{t("trading.asset.legacyDraftNotice")}</span>
              <span className="ds-row">
                <button type="button" className="ds-btn ds-btn-danger ds-btn-sm" disabled={Boolean(busy)} onClick={removeDraft}>
                  {busy === "delete" ? t("trading.asset.deleting") : t("trading.asset.deleteDraft")}
                </button>
                <Link className="ds-btn ds-btn-primary ds-btn-sm" href="/dashboard/dossiers/new">
                  {t("trading.asset.newDossier")}
                </Link>
              </span>
            </div>
          )}

          <div>
            <div className="mb-2 flex items-center justify-between gap-2">
              <h3>{t("trading.asset.staffDocsTitle")}</h3>
              {isOwner && (
                <button
                  type="button"
                  className="ds-btn ds-btn-secondary ds-btn-sm"
                  disabled={busy === "deed"}
                  onClick={() => void generateDeed()}
                >
                  <FilePlus2 className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                  {busy === "deed" ? t("trading.asset.generatingDeed") : t("trading.asset.generateDeed")}
                </button>
              )}
            </div>
            {asset.stored_documents.length === 0 ? (
              <p className="ds-empty">{t("trading.asset.noFiles")}</p>
            ) : (
              <table className="ds-table">
                <thead>
                  <tr>
                    <th>{t("trading.asset.colFile")}</th>
                    <th>{t("trading.asset.colSize")}</th>
                    <th>{t("trading.asset.colVerify")}</th>
                    {!isDraft && <th>{t("trading.asset.colDigitalSig")}</th>}
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {asset.stored_documents.map((doc) => {
                    const checked = asset.verification?.documents.find((x) => x.cid === doc.cid);
                    const verifyKey = checked?.status || "missing";
                    return (
                      <tr key={doc.id}>
                        <td className="font-medium">
                          {doc.filename}
                          {doc.doc_type === "legal_deed" && (
                            <div className="text-[11px] font-normal text-[var(--ds-amber)]">
                              {t("trading.asset.legalDeedLabel")}
                            </div>
                          )}
                        </td>
                        <td className="ds-faint">{sizeLabel(doc.size_bytes)}</td>
                        <td>
                          {isDraft ? (
                            <Tag tone="neutral">{t("trading.asset.unpublished")}</Tag>
                          ) : (
                            <Tag tone={tone(checked?.status)}>{t(`trading.verify.${verifyKey}`, verifyKey)}</Tag>
                          )}
                        </td>
                        {!isDraft && (
                          <td>
                            <SignatureBadges sigs={doc.signatures} />
                          </td>
                        )}
                        <td className="r nowrap">
                          <div className="inline-flex flex-wrap justify-end gap-1.5">
                            {!isDraft && isOwner && doc.signatures && !doc.signatures.error && !doc.signatures.issuer && (
                              <button
                                type="button"
                                className="ds-btn ds-btn-primary ds-btn-sm"
                                disabled={Boolean(busy)}
                                onClick={() => void signDoc(doc.cid, "issuer_attest")}
                              >
                                <FileSignature className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                                {busy === `sign-issuer_attest-${doc.cid}`
                                  ? t("trading.asset.signing")
                                  : t("trading.asset.signAttest")}
                              </button>
                            )}
                            {!isDraft &&
                              role === "compliance" &&
                              doc.signatures?.issuer &&
                              !doc.signatures.compliance && (
                                <button
                                  type="button"
                                  className="ds-btn ds-btn-primary ds-btn-sm"
                                  disabled={Boolean(busy)}
                                  onClick={() => void signDoc(doc.cid, "compliance_review")}
                                >
                                  <FileSignature className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                                  {busy === `sign-compliance_review-${doc.cid}`
                                    ? t("trading.asset.signing")
                                    : t("trading.asset.signReview")}
                                </button>
                              )}
                            {canOcr && (
                              <button
                                type="button"
                                className="ds-btn ds-btn-secondary ds-btn-sm"
                                disabled={Boolean(busy)}
                                onClick={() => runOcr(doc.id)}
                              >
                                {busy === `ocr-${doc.id}` ? t("trading.asset.runningOcr") : t("trading.asset.runOcr")}
                              </button>
                            )}
                            {isDocx(doc.filename, doc.content_type ?? "") && (
                              <button
                                type="button"
                                className="ds-btn ds-btn-quiet ds-btn-sm"
                                onClick={() => setViewing({ cid: doc.cid, filename: doc.filename })}
                              >
                                <Eye className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />{" "}
                                {t("trading.asset.viewBtn")}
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
            {ocr && (
              <div className="ds-sunken mt-3 space-y-1 text-xs">
                <div className="font-semibold">
                  {t("trading.asset.ocrResultTitle", {
                    engine: ocr.engine,
                    confidence: ocr.confidence.toFixed(0),
                  })}
                </div>
                {(ocr.warnings || []).length > 0 ? (
                  <ul className="list-disc pl-5 text-[var(--ds-red)]">
                    {ocr.warnings.map((w) => (
                      <li key={w.code}>{w.message}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-[var(--ds-jade)]">{t("trading.asset.ocrNoMismatch")}</p>
                )}
              </div>
            )}
          </div>

          {!isDraft && isOwner && !linked && (
            <form
              className="ds-row border-t border-[var(--ds-line)] pt-4"
              style={{ alignItems: "flex-end" }}
              onSubmit={onValuation}
            >
              <div className="min-w-[220px] flex-1">
                <Field id="staff-valuation" label={t("trading.asset.newValuationLabel")}>
                  <input
                    id="staff-valuation"
                    className="ds-input num"
                    name="valuation"
                    required
                    inputMode="decimal"
                    placeholder="5000000"
                  />
                </Field>
              </div>
              <button className="ds-btn ds-btn-primary" type="submit" disabled={busy === "valuation"}>
                {busy === "valuation" ? t("trading.asset.savingValuation") : t("trading.asset.updateValuationBtn")}
              </button>
            </form>
          )}

          {!isDraft && isIssuer && !linked && !(sale && sale.open) && (
            <div className="border-t border-[var(--ds-line)] pt-4">
              <h3 className="mb-2">{t("trading.asset.legacySaleTitle")}</h3>
              {saleBlocked && (
                <p className="ds-note warn mb-3">
                  {signing?.deed_id
                    ? t("trading.asset.saleBlockedHasDeed")
                    : t("trading.asset.saleBlockedNoDeed")}
                </p>
              )}
              <form className="ds-grid2" onSubmit={onOpenSale}>
                <Field id="staff-sale-amount" label={t("trading.asset.tokenAmountLabel")}>
                  <input
                    id="staff-sale-amount"
                    className="ds-input num"
                    name="amount"
                    required
                    inputMode="decimal"
                    placeholder="1000"
                  />
                </Field>
                <Field id="staff-sale-price" label={t("trading.asset.priceMusdcLabel")}>
                  <input
                    id="staff-sale-price"
                    className="ds-input num"
                    name="price"
                    required
                    inputMode="decimal"
                    placeholder="50"
                  />
                </Field>
                <button className="ds-btn ds-btn-primary col-span-2" type="submit" disabled={busy === "sale" || saleBlocked}>
                  {t("trading.asset.openSaleBtn")}
                </button>
              </form>
            </div>
          )}

          {isOwner && (
            <form className="ds-stack border-t border-[var(--ds-line)] pt-4" onSubmit={onUpload}>
              <h3>{linked ? t("trading.asset.uploadTitleLinked") : t("trading.asset.uploadTitleLegacy")}</h3>
              <Field id="staff-upload-files" label={t("trading.asset.uploadFilesLabel")}>
                <input id="staff-upload-files" className="ds-input" name="files" type="file" multiple />
              </Field>
              <div className="ds-grid2">
                <Field id="staff-upload-area" label={t("trading.asset.uploadAreaLabel")}>
                  <input
                    id="staff-upload-area"
                    className="ds-input num"
                    name="area_m2"
                    defaultValue={asset.area_m2 ?? ""}
                    inputMode="decimal"
                  />
                </Field>
                <Field id="staff-upload-legal" label={t("trading.asset.uploadLegalLabel")}>
                  <input id="staff-upload-legal" className="ds-input" name="legal_status" defaultValue={asset.legal_status} />
                </Field>
              </div>
              <button className="ds-btn ds-btn-secondary" type="submit" disabled={busy === "upload"}>
                {busy === "upload" ? t("trading.asset.uploading") : t("trading.asset.uploadBtn")}
              </button>
            </form>
          )}
        </div>
      </section>
    ) : undefined;

  return (
    <>
      <AssetOverviewView
        key={overview.id}
        data={overview}
        mode="investor"
        viewerRole={role}
        backHref={backHref}
        backLabel={backLabel}
        onRefresh={reloadAll}
        onNotify={(msg) => notify(msg)}
        onFail={fail}
        onDownloadDoc={download}
        onPreviewDoc={(cid, filename) => setViewing({ cid, filename })}
        marketSlot={
          <CompactOrderBookPanel
            assetId={overview.id}
            symbol={overview.symbol}
            tokenAddress={overview.token_address}
            foreignOnly={overview.foreign_only}
            displayStatus={overview.header.display_status}
            canTrade={role === "investor"}
            activeEscrowListings={overview.market.active_escrow_listings}
          />
        }
        corporateSlot={role === "investor" ? <InvestorCorporateBlock assetId={overview.id} /> : undefined}
        staffSlot={staffSlot}
      />
      {viewing && (
        <DocxViewerModal assetId={assetId} cid={viewing.cid} filename={viewing.filename} onClose={() => setViewing(null)} />
      )}
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["issuer", "investor", "compliance", "admin", "appraiser", "property_manager", "auditor"]}>
      <AssetPage />
    </AppShell>
  );
}
