"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field } from "@/components/ui";
import { AssetStateTag } from "@/components/ds/workflow";
import { api, type OcrExtraction, type SignPurpose } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import {
  SUBTYPE_LABEL,
  TOKEN_DECIMALS,
  USDC_DECIMALS,
  dateTime,
  friendlyError,
  duration,
  pct,
  toRaw,
  tokens,
  usdc,
  verifyLabel,
} from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { useRouter } from "next/navigation";
import { Eye, FilePlus2, FileSignature, TrendingUp } from "lucide-react";
import { DocxViewerModal } from "@/components/ui/DocxViewerModal";
import { usePaymentOtp } from "@/components/ui/PaymentOtpModal";
import { usePurchaseAck } from "@/components/ui/PurchaseAckModal";
import { SignatureBadges } from "@/components/ui/DocSignatures";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";

const isDocx = (filename: string, contentType: string) =>
  filename.toLowerCase().endsWith(".docx") || contentType.includes("wordprocessingml");

function tone(status: string | undefined) {
  return status === "verified" ? "ok" : status === "mismatch" ? "bad" : "warn";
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
  const { busy, run } = useBusy();
  const otp = usePaymentOtp();
  const ack = usePurchaseAck();
  const router = useRouter();
  const isIssuer = role === "issuer";
  const [viewing, setViewing] = useState<{ cid: string; filename: string } | null>(null);
  const [ocr, setOcr] = useState<OcrExtraction | null>(null);

  const [loadError, setLoadError] = useState<string | null>(null);
  const detail = useData(async () => {
    if (!Number.isInteger(assetId) || assetId <= 0) throw new Error("Mã tài sản không hợp lệ");
    const asset = await api.assetDetail(assetId);
    const tokenized = asset.status !== "draft";
    const [sales, bal, valuations] = await Promise.all([
      tokenized ? api.listSales() : Promise.resolve([]),
      user && tokenized ? api.balance(assetId, user.address).catch(() => null) : Promise.resolve(null),
      tokenized ? api.valuations(assetId).catch(() => []) : Promise.resolve([]),
    ]);
    setLoadError(null);
    return {
      asset,
      sale: sales.find((s) => s.asset_id === assetId) ?? null,
      balance: bal?.balance ?? "0",
      valuations,
    };
  }, (err) => setLoadError(friendlyError(err)));

  const d = detail.data;
  const asset = d?.asset;
  const canOcr = role === "issuer" || role === "compliance" || role === "admin";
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
        await detail.reload();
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
        await detail.reload();
      } catch (err) {
        fail(err);
      }
    });
  }

  function onBuy(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const qty = String(new FormData(form).get("amount") || "");
    let raw: string;
    try {
      raw = toRaw(qty, TOKEN_DECIMALS);
    } catch (err) {
      fail(err);
      return;
    }
    // Step 1: EIP-712 PurchaseAck (read the signed deed). Step 2: OTP + payment.
    ack.guard({ assetId, amount: raw, symbol: asset?.symbol ?? "" }, () =>
      run("buy", async () => {
        try {
          await otp.guard({ tx_type: "PRIMARY_BUY", target_id: assetId, amount: raw }, async (code) => {
            const res = await api.buySale(assetId, raw, code);
            notify(`Đã mua ${qty} ${asset?.symbol ?? ""} · ${usdc(res.cost)}`);
            form.reset();
            await Promise.all([detail.reload(), refreshUsdc()]);
          });
        } catch (err) {
          fail(err);
        }
      })
    );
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
        await detail.reload();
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
        await detail.reload();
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
              : "Đã ký thẩm định EIP-712"
        );
        await detail.reload();
      } catch (err) {
        fail(err);
      }
    });

  const download = (cid: string, filename: string) =>
    run(`dl-${cid}`, async () => {
      try {
        await api.downloadDocument(assetId, cid, filename);
      } catch (err) {
        fail(err);
      }
    });

  if (!asset) {
    if (loadError) {
      return (
        <Card>
          <Empty>
            <div className="mb-2 font-medium text-[var(--danger)]">Không mở được tài sản: {loadError}</div>
            <Link className="font-medium text-[var(--accent)]" href="/dashboard">
              ← Về trang chính
            </Link>
          </Empty>
        </Card>
      );
    }
    return <Empty>Đang tải…</Empty>;
  }

  const isDraft = asset.status === "draft";
  const isOwner = isIssuer && asset.issuer_id === user?.id;
  const status = isDraft ? "draft" : (asset.verification?.status ?? "unavailable");
  const chain = asset.chain;
  const sale = d.sale;
  const rules = asset.rules;
  const locked = rules?.mine && BigInt(rules.mine.locked) > BigInt(0) ? rules.mine : null;
  const signing = asset.doc_signing;
  const saleBlocked = !!signing?.gate && !signing.deed_signed;
  // Issued through a P0 dossier: legal papers, appraisal and primary sale live in the dossier and its offering.
  const linked = asset.dossier ?? null;

  return (
    <>
      <div className="mb-5">
        <Link href={role === "compliance" ? "/dashboard/dossiers" : "/dashboard"} className="text-xs text-[var(--muted)] hover:text-[var(--ink)]">
          ← {role === "issuer" ? "Tài sản" : "Quay lại"}
        </Link>
        <div className="mt-1 flex flex-wrap items-center gap-3">
          <h1 className="text-xl font-bold tracking-tight text-[#142030]">{asset.title}</h1>
          <Badge>{SUBTYPE_LABEL[asset.subtype] ?? asset.subtype}</Badge>
          {isDraft ? (
            <StatusBadge variant="warning" dot>
              Bản nháp (off-chain)
            </StatusBadge>
          ) : (
            <Badge tone={tone(status)}>{verifyLabel(status)}</Badge>
          )}
          {linked && <AssetStateTag state={linked.state} />}
        </div>
        {linked && (
          <div className="mt-2 flex flex-wrap gap-4 text-[13px]">
            {role !== "investor" && (
              <Link className="ds-link" href={`/dashboard/dossiers/${linked.dossier_id}`}>
                Hồ sơ phát hành #{linked.dossier_id}
              </Link>
            )}
            {linked.offering_id && (
              <Link className="ds-link" href={`/dashboard/offerings/${linked.offering_id}`}>
                Đợt chào bán #{linked.offering_id}
              </Link>
            )}
          </div>
        )}
      </div>

      {!isDraft && isOwner && (
        <div className="-mt-3 mb-5 flex justify-end">
          <ExportCsvButton
            path={`/export/holders/${assetId}.csv`}
            filename={`holders-${asset.symbol}.csv`}
            label="Xuất danh sách người nắm giữ"
            onError={(m) => notify(m, "err")}
          />
        </div>
      )}

      {isDraft && isOwner && (
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-md border border-[#2C5584]/35 bg-[#F9EED9] px-4 py-3 text-[13px] text-[#8A5300]">
          <span>
            Bản nháp kiểu cũ, không còn token hóa trực tiếp. Tài sản mới đi qua hồ sơ phát hành: thẩm định pháp lý, định giá,
            SPV và duyệt niêm yết.
          </span>
          <span className="flex gap-2">
            <button className="btn btn-danger btn-sm" disabled={!!busy} onClick={removeDraft}>
              {busy === "delete" ? "Đang xóa…" : "Xóa bản nháp"}
            </button>
            <Link className="btn btn-sm" href="/dashboard/dossiers/new">
              Hồ sơ phát hành mới
            </Link>
          </span>
        </div>
      )}

      <div className="grid items-start gap-5 lg:grid-cols-3">
        <div className="space-y-5 lg:col-span-2">
          <Card title="Thông tin">
            <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-4">
              <div>
                <dt className="label">Mã token</dt>
                <dd className="mono font-semibold">{asset.symbol}</dd>
              </div>
              <div>
                <dt className="label">Diện tích</dt>
                <dd>{asset.area_m2 != null ? `${asset.area_m2} m²` : "—"}</dd>
              </div>
              <div>
                <dt className="label">Pháp lý</dt>
                <dd>{asset.legal_status || "—"}</dd>
              </div>
              <div>
                <dt className="label">Bạn đang giữ</dt>
                <dd className="tabular-nums">{tokens(d.balance)}</dd>
                {locked && (
                  <dd className="text-xs text-[var(--muted)]">
                    Khóa {tokens(locked.locked)} đến {dateTime(locked.locked_until)}
                  </dd>
                )}
              </div>
              <div className="col-span-2 sm:col-span-4">
                <dt className="label">Địa chỉ</dt>
                <dd>{asset.location}</dd>
              </div>
              {asset.description && (
                <div className="col-span-2 sm:col-span-4">
                  <dt className="label">Mô tả</dt>
                  <dd>{asset.description}</dd>
                </div>
              )}
            </dl>
          </Card>

          {!isDraft && (
            <Card
              title={
                <span className="inline-flex items-center gap-2">
                  <TrendingUp className="h-4 w-4 text-[#2C5584]" strokeWidth={1.75} /> Định giá on-chain
                </span>
              }
            >
              <div className="grid gap-4 sm:grid-cols-3">
                <div>
                  <div className="label">Định giá toàn tài sản</div>
                  <div className="text-lg font-semibold tabular-nums">
                    {chain && chain.valuation !== "0" ? usdc(chain.valuation) : "Chưa định giá"}
                  </div>
                  {chain && chain.valuation_updated_at > 0 && (
                    <div className="text-xs text-[var(--muted)]">Cập nhật {dateTime(chain.valuation_updated_at)}</div>
                  )}
                </div>
                <div>
                  <div className="label">Giá trị / token</div>
                  <div className="text-lg font-semibold tabular-nums">
                    {chain && chain.valuation !== "0" ? usdc(chain.valuation_per_token) : "—"}
                  </div>
                </div>
                <div>
                  <div className="label">Tổng cung</div>
                  <div className="text-lg font-semibold tabular-nums">{chain ? tokens(chain.total_supply) : "—"}</div>
                </div>
              </div>
              {d.valuations.length > 0 && (
                <table className="table mt-4">
                  <thead>
                    <tr>
                      <th>Thời điểm</th>
                      <th>Cũ</th>
                      <th>Mới</th>
                      <th>Block</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.valuations.map((v) => (
                      <tr key={v.tx_hash}>
                        <td>{dateTime(v.timestamp)}</td>
                        <td className="tabular-nums text-[var(--muted)]">{v.old_valuation === "0" ? "—" : usdc(v.old_valuation)}</td>
                        <td className="font-medium tabular-nums">{usdc(v.valuation)}</td>
                        <td className="mono" title={v.tx_hash}>
                          #{v.block}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {isOwner && linked && (
                <p className="mt-4 border-t border-[var(--line)] pt-4 text-xs text-[var(--muted)]">
                  Định giá độc lập do Compliance ghi khi thẩm định hồ sơ #{linked.dossier_id} và được ghi lên AssetToken lúc token hóa.
                  Định giá lại cho tài sản đã chào bán đi qua thẩm định viên (P1), không sửa tay ở đây.
                </p>
              )}
              {isOwner && !linked && (
                <form className="mt-4 flex flex-wrap items-end gap-2 border-t border-[var(--line)] pt-4" onSubmit={onValuation}>
                  <Field label="Định giá mới (mUSDC, cả tài sản)" className="min-w-[220px] flex-1">
                    <input className="input" name="valuation" required inputMode="decimal" placeholder="5000000" />
                  </Field>
                  <button className="btn" type="submit" disabled={busy === "valuation"}>
                    {busy === "valuation" ? "Đang ghi on-chain…" : "Cập nhật định giá"}
                  </button>
                  <p className="w-full text-xs text-[var(--muted)]">
                    Gọi AssetToken.updateValuation (chỉ ISSUER_ROLE), phát sự kiện ValuationUpdated và báo cho người nắm giữ.
                  </p>
                </form>
              )}
            </Card>
          )}

          <Card
            title="Hồ sơ pháp lý"
            flush
            actions={
              isOwner && !linked ? (
                <button className="btn btn-ghost btn-sm" disabled={busy === "deed"} onClick={() => void generateDeed()}>
                  <FilePlus2 className="h-3.5 w-3.5" strokeWidth={1.75} />
                  {busy === "deed" ? "Đang lập…" : "Lập hồ sơ .docx"}
                </button>
              ) : undefined
            }
          >
            {asset.stored_documents.length === 0 ? (
              <Empty>Chưa có tệp</Empty>
            ) : (
              <table className="table">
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
                            <div className="text-[11px] font-normal text-[#8A5300]">Hồ sơ pháp lý chính (.docx)</div>
                          )}
                        </td>
                        <td className="text-[var(--muted)]">{sizeLabel(doc.size_bytes)}</td>
                        <td>
                          <span title={`sha256 ${doc.sha256}`}>
                            {isDraft ? (
                              <Badge>Chưa công bố</Badge>
                            ) : (
                              <Badge tone={tone(checked?.status)}>{verifyLabel(checked?.status || "missing")}</Badge>
                            )}
                          </span>
                        </td>
                        {!isDraft && (
                          <td>
                            <SignatureBadges sigs={doc.signatures} />
                          </td>
                        )}
                        <td className="space-x-2 text-right whitespace-nowrap">
                          {!isDraft && isOwner && doc.signatures && !doc.signatures.error && !doc.signatures.issuer && (
                            <button
                              className="btn btn-sm"
                              disabled={!!busy}
                              onClick={() => void signDoc(doc.cid, "issuer_attest")}
                            >
                              <FileSignature className="h-3.5 w-3.5" strokeWidth={1.75} />
                              {busy === `sign-issuer_attest-${doc.cid}` ? "Đang ký…" : "Ký xác nhận"}
                            </button>
                          )}
                          {!isDraft &&
                            role === "compliance" &&
                            doc.signatures?.issuer &&
                            !doc.signatures.compliance && (
                              <button
                                className="btn btn-sm"
                                disabled={!!busy}
                                onClick={() => void signDoc(doc.cid, "compliance_review")}
                              >
                                <FileSignature className="h-3.5 w-3.5" strokeWidth={1.75} />
                                {busy === `sign-compliance_review-${doc.cid}` ? "Đang ký…" : "Ký thẩm định"}
                              </button>
                            )}
                          {canOcr && (
                            <button
                              className="btn btn-ghost btn-sm"
                              disabled={!!busy}
                              onClick={() => runOcr(doc.id)}
                            >
                              {busy === `ocr-${doc.id}` ? "Đang OCR…" : "OCR"}
                            </button>
                          )}
                          {isDocx(doc.filename, doc.content_type ?? "") && (
                            <button
                              className="btn btn-ghost btn-sm"
                              onClick={() => setViewing({ cid: doc.cid, filename: doc.filename })}
                            >
                              <Eye className="h-3.5 w-3.5" strokeWidth={1.75} /> Xem
                            </button>
                          )}
                          <button
                            className="btn btn-ghost btn-sm"
                            disabled={busy === `dl-${doc.cid}`}
                            onClick={() => void download(doc.cid, doc.filename)}
                          >
                            {busy === `dl-${doc.cid}` ? "…" : "Tải xuống"}
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
            {ocr && (
              <div className="border-t border-[var(--line)] px-4 py-3 text-[13px]">
                <div className="mb-1 font-medium">Kết quả OCR hồ sơ pháp lý (chỉ gợi ý)</div>
                <div className="text-[12px] text-[var(--muted)]">
                  {ocr.engine} · tin cậy {ocr.confidence.toFixed(0)}%
                  {ocr.qr_ok || ocr.fields?.qr_ok ? " · QR metadataHash đọc được" : " · QR metadataHash không đọc được"}
                  {ocr.fields_hash && <span className="mono"> · {ocr.fields_hash.slice(0, 18)}…</span>}
                </div>
                <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-[12px]">
                  {Object.entries(ocr.fields || {}).map(([key, val]) => {
                    if (val == null || val === "" || ["qr_ok", "mrz_ok", "mrz_ok_raw", "sources", "residence_normalized", "address_raw", "residence_raw", "metadata_sha256_source"].includes(key)) {
                      return null;
                    }
                    const hashFromQr = key === "metadata_sha256" && ocr.fields?.metadata_sha256_source === "qr";
                    return (
                      <div key={key}>
                        <dt className="text-[var(--muted)]">
                          {key}
                          {hashFromQr ? " (từ QR)" : ""}
                        </dt>
                        <dd className="break-all">{String(val)}</dd>
                      </div>
                    );
                  })}
                </dl>
                {(ocr.warnings || []).length > 0 ? (
                  <ul className="mt-2 list-disc pl-5 text-[12px] text-[#AD2417]">
                    {ocr.warnings.map((w) => (
                      <li key={w.code}>{w.message}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="mt-2 text-[12px] text-[#0D6A5B]">Không có lệch so với form tài sản / tên chủ / metadataHash.</p>
                )}
              </div>
            )}
            <details className="border-t border-[var(--line)] px-4 py-3 text-xs text-[var(--muted)]">
              <summary className="cursor-pointer select-none">Chi tiết xác minh</summary>
              <div className="mono mt-2 space-y-1 break-all">
                <div>CID: {asset.verification?.metadata_cid || asset.metadata_cid || "—"}</div>
                <div>On-chain: {asset.verification?.onchain_sha256 || "—"}</div>
                <div>IPFS: {asset.verification?.computed_sha256 || "—"}</div>
                {signing?.registry && <div>DocumentRegistry (EIP-712): {signing.registry}</div>}
              </div>
            </details>
          </Card>
        </div>

        <div className="space-y-5">
          {linked && (
            <Card title="Chào bán sơ cấp">
              <p className="mb-3 text-[13px] text-[var(--muted)]">
                Tài sản phát hành qua hồ sơ chỉ bán sơ cấp qua đợt chào bán có ký quỹ: tiền nằm trong OfferingEscrow, không đạt soft
                cap thì hoàn 100%.
              </p>
              {linked.offering_id ? (
                <Link className="btn" href={`/dashboard/offerings/${linked.offering_id}`}>
                  Mở đợt chào bán #{linked.offering_id}
                </Link>
              ) : (
                role !== "investor" && (
                  <Link className="btn" href={`/dashboard/dossiers/${linked.dossier_id}`}>
                    Mở hồ sơ phát hành
                  </Link>
                )
              )}
            </Card>
          )}
          {!isDraft && !linked && (
          <Card title="Bán sơ cấp (tài sản cũ)">
            {sale && sale.open ? (
              <div className="mb-3 grid grid-cols-2 gap-3">
                <div>
                  <div className="label">Giá / token</div>
                  <div className="font-semibold tabular-nums">{usdc(sale.price_per_token)}</div>
                </div>
                <div>
                  <div className="label">Còn lại</div>
                  <div className="font-semibold tabular-nums">{tokens(sale.inventory)}</div>
                </div>
              </div>
            ) : (
              <p className="mb-3 text-[13px] text-[var(--muted)]">{sale ? "Đợt bán đã đóng" : "Chưa mở bán"}</p>
            )}
            {isIssuer && !(sale && sale.open) && saleBlocked && (
              <p className="mb-3 rounded-md border border-[#2C5584]/35 bg-[#F9EED9] px-3 py-2 text-xs text-[#8A5300]">
                {signing?.deed_id
                  ? "Hồ sơ pháp lý (.docx) cần đủ chữ ký EIP-712 của Issuer và Compliance trước khi mở bán."
                  : "Hãy lập hồ sơ .docx, ký xác nhận và chờ Compliance thẩm định trước khi mở bán."}
              </p>
            )}
            {isIssuer && !(sale && sale.open) && (
              <form className="grid grid-cols-2 gap-3" onSubmit={onOpenSale}>
                <Field label="Số token">
                  <input className="input" name="amount" required inputMode="decimal" placeholder="1000" />
                </Field>
                <Field label="Giá (mUSDC)">
                  <input className="input" name="price" required inputMode="decimal" placeholder="50" />
                </Field>
                <button className="btn col-span-2" type="submit" disabled={busy === "sale" || saleBlocked}>
                  Mở bán
                </button>
              </form>
            )}
            {role === "investor" && sale?.open && (
              <form className="flex gap-2" onSubmit={onBuy}>
                <input className="input" name="amount" required inputMode="decimal" placeholder="Số lượng" aria-label="Số lượng mua" />
                <button className="btn" type="submit" disabled={busy === "buy"}>
                  {busy === "buy" ? "…" : "Mua"}
                </button>
              </form>
            )}
          </Card>
          )}

          {rules && (
            <Card title="Luật tuân thủ">
              <dl className="grid gap-2 text-[13px]">
                <div className="flex justify-between gap-3">
                  <dt className="text-[var(--muted)]">Sở hữu nước ngoài</dt>
                  <dd className="tabular-nums">
                    {pct(rules.foreign_share_bps)} / trần {pct(rules.foreign_cap_bps)}
                  </dd>
                </div>
                <div className="flex justify-between gap-3">
                  <dt className="text-[var(--muted)]">Người nắm giữ</dt>
                  <dd className="tabular-nums">
                    {rules.holder_count} / {rules.max_holders || "∞"}
                  </dd>
                </div>
                <div className="flex justify-between gap-3">
                  <dt className="text-[var(--muted)]">Khóa sau mua sơ cấp</dt>
                  <dd>{duration(rules.lockup_seconds)}</dd>
                </div>
              </dl>
            </Card>
          )}

          {isOwner && !linked && (
            <Card title="Cập nhật hồ sơ">
              <form className="grid gap-3" onSubmit={onUpload}>
                <Field label="Tệp (PDF, ảnh, .docx)">
                  <input className="input" name="files" type="file" multiple />
                </Field>
                <div className="grid grid-cols-2 gap-3">
                  <Field label="Diện tích (m²)">
                    <input className="input" name="area_m2" defaultValue={asset.area_m2 ?? ""} inputMode="decimal" />
                  </Field>
                  <Field label="Pháp lý">
                    <input className="input" name="legal_status" defaultValue={asset.legal_status} />
                  </Field>
                </div>
                <button className="btn" type="submit" disabled={busy === "upload"}>
                  {busy === "upload" ? "Đang tải lên…" : "Tải lên"}
                </button>
              </form>
            </Card>
          )}
        </div>
      </div>
      {ack.modal}
      {otp.modal}
      {viewing && (
        <DocxViewerModal assetId={assetId} cid={viewing.cid} filename={viewing.filename} onClose={() => setViewing(null)} />
      )}
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["issuer", "investor", "compliance"]}>
      <AssetPage />
    </AppShell>
  );
}
