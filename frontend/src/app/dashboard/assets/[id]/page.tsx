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
  ROLE_LABEL,
  TOKEN_DECIMALS,
  USDC_DECIMALS,
  friendlyError,
  toRaw,
  usdc,
  verifyLabel,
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
        throw new Error("Mã tài sản không hợp lệ");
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
        notify(res.warnings?.length ? `OCR xong — ${res.warnings.length} cảnh báo lệch` : "OCR xong, không thấy lệch so với form");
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
        notify("Đã cập nhật hồ sơ");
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
        notify("Đã mở đợt bán");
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
        notify(`Đã cập nhật định giá on-chain: ${usdc(res.valuation)}`);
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
        notify(res.tx_hash ? "Đã lập hồ sơ .docx và cập nhật metadata on-chain" : "Đã lập hồ sơ .docx (bản nháp)");
        await reloadAll();
        setViewing({ cid: res.document.cid, filename: res.document.filename });
      } catch (err) {
        fail(err);
      }
    });

  const removeDraft = () => {
    if (!window.confirm("Xóa bản nháp này? Thao tác chỉ xóa dữ liệu off-chain và được ghi nhật ký kiểm toán.")) return;
    void run("delete", async () => {
      try {
        await api.deleteDraft(assetId);
        notify("Đã xóa bản nháp");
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
            ? "Đã ký EIP-712 xác nhận hồ sơ và ghi lên DocumentRegistry"
            : res.signatures.complete
              ? "Đã ký thẩm định: hồ sơ đủ chữ ký Issuer + Compliance"
              : "Đã ký thẩm định EIP-712",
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
          <Tag tone="review">{ROLE_LABEL[role] ?? role}</Tag>
        </div>
        <div className="ds-panel-body ds-stack">
          <div className="ds-row">
            {linked && role !== "property_manager" && (
              <Link className="ds-btn ds-btn-secondary ds-btn-sm" href={`/dashboard/dossiers/${linked.dossier_id}`}>
                Hồ sơ phát hành #{linked.dossier_id}
              </Link>
            )}
            {linked?.offering_id && role !== "appraiser" && (
              <Link className="ds-btn ds-btn-secondary ds-btn-sm" href={`/dashboard/offerings/${linked.offering_id}`}>
                Đợt chào bán #{linked.offering_id}
              </Link>
            )}
            {!isDraft && canExportHolders && (
              <ExportCsvButton
                path={`/export/holders/${assetId}.csv`}
                filename={`holders-${asset.symbol}.csv`}
                label="Xuất danh sách người nắm giữ"
                onError={(m) => notify(m, "err")}
              />
            )}
          </div>

          {isDraft && isOwner && (
            <div className="ds-sunken flex flex-wrap items-center justify-between gap-3 text-sm">
              <span>
                Bản nháp kiểu cũ, không còn token hóa trực tiếp. Tài sản mới đi qua hồ sơ phát hành.
              </span>
              <span className="ds-row">
                <button type="button" className="ds-btn ds-btn-danger ds-btn-sm" disabled={Boolean(busy)} onClick={removeDraft}>
                  {busy === "delete" ? "Đang xóa…" : "Xóa bản nháp"}
                </button>
                <Link className="ds-btn ds-btn-primary ds-btn-sm" href="/dashboard/dossiers/new">
                  Hồ sơ phát hành mới
                </Link>
              </span>
            </div>
          )}

          <div>
            <div className="mb-2 flex items-center justify-between gap-2">
              <h3>Hồ sơ pháp lý & OCR (điều hành)</h3>
              {isOwner && (
                <button
                  type="button"
                  className="ds-btn ds-btn-secondary ds-btn-sm"
                  disabled={busy === "deed"}
                  onClick={() => void generateDeed()}
                >
                  <FilePlus2 className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                  {busy === "deed" ? "Đang lập…" : "Lập hồ sơ .docx"}
                </button>
              )}
            </div>
            {asset.stored_documents.length === 0 ? (
              <p className="ds-empty">Chưa có tệp</p>
            ) : (
              <table className="ds-table">
                <thead>
                  <tr>
                    <th>Tệp</th>
                    <th>Kích thước</th>
                    <th>Xác minh</th>
                    {!isDraft && <th>Chữ ký EIP-712</th>}
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {asset.stored_documents.map((doc) => {
                    const checked = asset.verification?.documents.find((x) => x.cid === doc.cid);
                    return (
                      <tr key={doc.id}>
                        <td className="font-medium">
                          {doc.filename}
                          {doc.doc_type === "legal_deed" && (
                            <div className="text-[11px] font-normal text-[var(--ds-amber)]">Hồ sơ pháp lý chính (.docx)</div>
                          )}
                        </td>
                        <td className="ds-faint">{sizeLabel(doc.size_bytes)}</td>
                        <td>
                          {isDraft ? (
                            <Tag tone="neutral">Chưa công bố</Tag>
                          ) : (
                            <Tag tone={tone(checked?.status)}>{verifyLabel(checked?.status || "missing")}</Tag>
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
                                {busy === `sign-issuer_attest-${doc.cid}` ? "Đang ký…" : "Ký xác nhận"}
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
                                  {busy === `sign-compliance_review-${doc.cid}` ? "Đang ký…" : "Ký thẩm định"}
                                </button>
                              )}
                            {canOcr && (
                              <button
                                type="button"
                                className="ds-btn ds-btn-secondary ds-btn-sm"
                                disabled={Boolean(busy)}
                                onClick={() => runOcr(doc.id)}
                              >
                                {busy === `ocr-${doc.id}` ? "Đang OCR…" : "OCR"}
                              </button>
                            )}
                            {isDocx(doc.filename, doc.content_type ?? "") && (
                              <button
                                type="button"
                                className="ds-btn ds-btn-quiet ds-btn-sm"
                                onClick={() => setViewing({ cid: doc.cid, filename: doc.filename })}
                              >
                                <Eye className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" /> Xem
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
                  Kết quả OCR ({ocr.engine} · tin cậy {ocr.confidence.toFixed(0)}%)
                </div>
                {(ocr.warnings || []).length > 0 ? (
                  <ul className="list-disc pl-5 text-[var(--ds-red)]">
                    {ocr.warnings.map((w) => (
                      <li key={w.code}>{w.message}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-[var(--ds-jade)]">Không có lệch so với form tài sản / tên chủ / metadataHash.</p>
                )}
              </div>
            )}
          </div>

          {!isDraft && isOwner && !linked && (
            <form className="ds-row border-t border-[var(--ds-line)] pt-4" style={{ alignItems: "flex-end" }} onSubmit={onValuation}>
              <div className="min-w-[220px] flex-1">
                <Field id="staff-valuation" label="Định giá mới (mUSDC, cả tài sản)">
                  <input id="staff-valuation" className="ds-input num" name="valuation" required inputMode="decimal" placeholder="5000000" />
                </Field>
              </div>
              <button className="ds-btn ds-btn-primary" type="submit" disabled={busy === "valuation"}>
                {busy === "valuation" ? "Đang ghi on-chain…" : "Cập nhật định giá"}
              </button>
            </form>
          )}

          {!isDraft && isIssuer && !linked && !(sale && sale.open) && (
            <div className="border-t border-[var(--ds-line)] pt-4">
              <h3 className="mb-2">Mở bán sơ cấp (tài sản cũ)</h3>
              {saleBlocked && (
                <p className="ds-note warn mb-3">
                  {signing?.deed_id
                    ? "Hồ sơ pháp lý (.docx) cần đủ chữ ký EIP-712 của Issuer và Compliance trước khi mở bán."
                    : "Hãy lập hồ sơ .docx, ký xác nhận và chờ Compliance thẩm định trước khi mở bán."}
                </p>
              )}
              <form className="ds-grid2" onSubmit={onOpenSale}>
                <Field id="staff-sale-amount" label="Số token">
                  <input id="staff-sale-amount" className="ds-input num" name="amount" required inputMode="decimal" placeholder="1000" />
                </Field>
                <Field id="staff-sale-price" label="Giá (mUSDC)">
                  <input id="staff-sale-price" className="ds-input num" name="price" required inputMode="decimal" placeholder="50" />
                </Field>
                <button className="ds-btn ds-btn-primary col-span-2" type="submit" disabled={busy === "sale" || saleBlocked}>
                  Mở bán
                </button>
              </form>
            </div>
          )}

          {isOwner && (
            <form className="ds-stack border-t border-[var(--ds-line)] pt-4" onSubmit={onUpload}>
              <h3>{linked ? "Tải lên tài liệu pháp lý bổ sung" : "Cập nhật hồ sơ (tài sản cũ)"}</h3>
              <Field id="staff-upload-files" label="Tệp (PDF, ảnh, .docx)">
                <input id="staff-upload-files" className="ds-input" name="files" type="file" multiple />
              </Field>
              <div className="ds-grid2">
                <Field id="staff-upload-area" label="Diện tích (m²)">
                  <input id="staff-upload-area" className="ds-input num" name="area_m2" defaultValue={asset.area_m2 ?? ""} inputMode="decimal" />
                </Field>
                <Field id="staff-upload-legal" label="Pháp lý">
                  <input id="staff-upload-legal" className="ds-input" name="legal_status" defaultValue={asset.legal_status} />
                </Field>
              </div>
              <button className="ds-btn ds-btn-secondary" type="submit" disabled={busy === "upload"}>
                {busy === "upload" ? "Đang tải lên…" : "Tải lên"}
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
