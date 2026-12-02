"use client";
/* eslint-disable @next/next/no-img-element */

import Link from "next/link";
import { FormEvent, useEffect, useRef, useState } from "react";
import { useParams } from "next/navigation";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field } from "@/components/ui";
import { api, resolveCoverUrl, type OcrExtraction, type SignPurpose } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useLanguage } from "@/context/LanguageContext";
import {
  SUBTYPE_LABEL,
  TOKEN_DECIMALS,
  USDC_DECIMALS,
  dateTime,
  friendlyBackendText,
  friendlyError,
  duration,
  labelOcrField,
  pct,
  shortAddr,
  toRaw,
  tokens,
  usdc,
  verifyLabel,
} from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { useRouter } from "next/navigation";
import { Camera, Eye, FilePlus2, FileSignature, MapPin, TrendingUp } from "lucide-react";
import { DocxViewerModal } from "@/components/ui/DocxViewerModal";
import { PurchaseCalculator } from "@/components/ui/PurchaseCalculator";
import { ValuationChart } from "@/components/ui/ValuationChart";
import { TradeHistoryCard } from "@/components/ui/TradeHistoryCard";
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
  const { lang } = useLanguage();
  const { role, notify, fail, usdcRaw, refreshUsdc } = useShell();
  const { busy, run } = useBusy();
  const otp = usePaymentOtp();
  const ack = usePurchaseAck();
  const router = useRouter();
  const isIssuer = role === "issuer";
  const [viewing, setViewing] = useState<{ cid: string; filename: string } | null>(null);
  const [ocr, setOcr] = useState<OcrExtraction | null>(null);
  const [buyQty, setBuyQty] = useState("");
  const coverInputRef = useRef<HTMLInputElement>(null);

  const [loadError, setLoadError] = useState<string | null>(null);
  const detail = useData(async () => {
    if (!Number.isInteger(assetId) || assetId <= 0) throw new Error("Mã tài sản không hợp lệ");
    const asset = await api.assetDetail(assetId);
    const tokenized = asset.status !== "draft";
    const [sales, bal, valuations, trades] = await Promise.all([
      tokenized ? api.listSales() : Promise.resolve([]),
      user && tokenized ? api.balance(assetId, user.address).catch(() => null) : Promise.resolve(null),
      tokenized ? api.valuations(assetId).catch(() => []) : Promise.resolve([]),
      tokenized ? api.assetTrades(assetId).catch(() => []) : Promise.resolve([]),
    ]);
    setLoadError(null);
    return {
      asset,
      sale: sales.find((s) => s.asset_id === assetId) ?? null,
      balance: bal?.balance ?? "0",
      valuations,
      trades,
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
        notify(
          res.warnings?.length
            ? `Đã quét hồ sơ — phát hiện ${res.warnings.length} điểm cần đối chiếu`
            : "Đã quét hồ sơ, thông tin khớp với biểu mẫu",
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
            setBuyQty("");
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
        notify(`Đã cập nhật định giá: ${usdc(res.valuation)}`);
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
        notify(res.tx_hash ? "Đã tạo hồ sơ pháp lý và cập nhật mã đối chiếu" : "Đã tạo hồ sơ pháp lý (bản nháp)");
        await detail.reload();
        setViewing({ cid: res.document.cid, filename: res.document.filename });
      } catch (err) {
        fail(err);
      }
    });

  const tokenize = () =>
    run("tokenize", async () => {
      try {
        const res = await api.tokenizeDraft(assetId);
        notify(`Đã phát hành dự án ${res.symbol}`);
        await detail.reload();
      } catch (err) {
        fail(err);
      }
    });

  const removeDraft = () => {
    const msg =
      lang === "en"
        ? "Delete this draft? Only unpublished draft data will be removed and the action is logged."
        : "Xóa bản nháp này? Chỉ xóa dữ liệu nháp chưa phát hành và có ghi lại lịch sử.";
    if (!window.confirm(msg)) return;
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
            ? "Đã ký xác nhận hồ sơ pháp lý thành công"
            : res.signatures.complete
              ? "Đã ký thẩm định: hồ sơ đã đủ xác nhận của Đơn vị phát hành và Bộ phận tuân thủ"
              : "Đã ký thẩm định hồ sơ thành công",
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

  const onCoverUpload = (file: File) =>
    void run("cover", async () => {
      try {
        await api.uploadCover(assetId, file);
        notify("Đã cập nhật ảnh đại diện dự án");
        await detail.reload();
      } catch (err) {
        fail(err);
      } finally {
        if (coverInputRef.current) coverInputRef.current.value = "";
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

  return (
    <>
      <div className="mb-5">
        <div className="mb-2 flex items-center justify-between gap-3">
          <Link href="/dashboard" className="text-xs text-[var(--muted)] hover:text-[var(--ink)]">
            ← Quay lại
          </Link>
          {!isDraft && isOwner && (
            <ExportCsvButton
              path={`/export/holders/${assetId}.csv`}
              filename={`holders-${asset.symbol}.csv`}
              label="Xuất danh sách nhà đầu tư"
              onError={(m) => notify(m, "err")}
            />
          )}
        </div>

        <div className="relative h-52 sm:h-64 w-full overflow-hidden rounded-2xl border border-[#1B2A24]/15 bg-[#1B2A24] shadow-sm">
          <img
            src={resolveCoverUrl(asset.cover_url, asset.subtype)}
            alt={asset.title}
            className="h-full w-full object-cover"
          />
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 bg-gradient-to-t from-[#141413]/85 via-[#141413]/30 to-transparent"
          />

          <div className="absolute top-3.5 left-4 right-4 flex items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-lg bg-[#F4F1EA]/95 px-2.5 py-1 font-mono text-xs font-bold tracking-wider text-[#1B2A24]">
                {asset.symbol}
              </span>
              <Badge>{SUBTYPE_LABEL[asset.subtype] ?? asset.subtype}</Badge>
              {isDraft ? (
                <StatusBadge variant="warning" dot>
                  Bản nháp
                </StatusBadge>
              ) : (
                <Badge tone={tone(status)}>{verifyLabel(status)}</Badge>
              )}
            </div>

            {isOwner && (
              <>
                <input
                  ref={coverInputRef}
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) onCoverUpload(f);
                  }}
                />
                <button
                  type="button"
                  disabled={busy === "cover"}
                  onClick={() => coverInputRef.current?.click()}
                  className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-white/25 bg-[#141413]/70 px-3 py-1.5 text-xs font-medium text-[#F4F1EA] backdrop-blur-md transition-colors hover:bg-[#141413]/90 disabled:opacity-60"
                >
                  <Camera className="h-3.5 w-3.5 text-[#D7BC8D]" strokeWidth={1.8} />
                  {busy === "cover" ? "Đang tải ảnh…" : "Đổi ảnh đại diện"}
                </button>
              </>
            )}
          </div>

          <div className="absolute bottom-4 left-4 right-4 text-[#F4F1EA]">
            <h1 className="text-xl sm:text-2xl font-bold tracking-tight drop-shadow-sm">{asset.title}</h1>
            <p className="mt-1 flex items-center gap-1.5 text-xs sm:text-[13px] text-[#F4F1EA]/85">
              <MapPin className="h-3.5 w-3.5 shrink-0 text-[#D7BC8D]" strokeWidth={1.8} />
              <span>{asset.location}</span>
              {asset.area_m2 != null && <span className="text-[#F4F1EA]/65">· {asset.area_m2} m²</span>}
            </p>
          </div>
        </div>
      </div>

      {isDraft && isOwner && (
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#B8844A]/35 bg-[#F8EFE2] px-4 py-3 text-[13px] text-[#8F622C]">
          <span>
            Dự án đang ở trạng thái bản nháp. Hãy hoàn thiện hồ sơ pháp lý rồi nhấn Phát hành để mở giao dịch, hoặc xóa nếu không sử dụng.
          </span>
          <span className="flex gap-2">
            <button className="btn btn-danger btn-sm" disabled={!!busy} onClick={removeDraft}>
              {busy === "delete" ? "Đang xóa…" : "Xóa bản nháp"}
            </button>
            <button className="btn btn-sm" disabled={!!busy} onClick={() => void tokenize()}>
              {busy === "tokenize" ? "Đang phát hành…" : "Phát hành"}
            </button>
          </span>
        </div>
      )}

      <div className="grid items-start gap-5 lg:grid-cols-3">
        <div className="space-y-5 lg:col-span-2">
          <Card title="Thông tin bất động sản">
            <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-4">
              <div>
                <dt className="label">Mã cổ phần</dt>
                <dd className="mono font-semibold">{asset.symbol}</dd>
              </div>
              <div>
                <dt className="label">Diện tích</dt>
                <dd>{asset.area_m2 != null ? `${asset.area_m2} m²` : "—"}</dd>
              </div>
              <div>
                <dt className="label">Tình trạng pháp lý</dt>
                <dd>{asset.legal_status || "—"}</dd>
              </div>
              <div>
                <dt className="label">Bạn đang nắm giữ</dt>
                <dd className="tabular-nums">{tokens(d.balance)}</dd>
                {locked && (
                  <dd className="text-xs text-[var(--muted)]">
                    Hạn chế chuyển {tokens(locked.locked)} đến{" "}
                    <span data-no-i18n="true">{dateTime(locked.locked_until, lang)}</span>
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
                  <TrendingUp className="h-4 w-4 text-[#B8844A]" strokeWidth={1.75} /> Định giá bất động sản
                </span>
              }
            >
              <div className="grid gap-4 sm:grid-cols-3">
                <div>
                  <div className="label">Tổng giá trị tài sản</div>
                  <div className="text-lg font-semibold tabular-nums">
                    {chain && chain.valuation !== "0" ? usdc(chain.valuation) : "Chưa định giá"}
                  </div>
                  {chain && chain.valuation_updated_at > 0 && (
                    <div className="text-xs text-[var(--muted)]">
                      Cập nhật <span data-no-i18n="true">{dateTime(chain.valuation_updated_at, lang)}</span>
                    </div>
                  )}
                </div>
                <div>
                  <div className="label">Giá trị / cổ phần</div>
                  <div className="text-lg font-semibold tabular-nums">
                    {chain && chain.valuation !== "0" ? usdc(chain.valuation_per_token) : "—"}
                  </div>
                </div>
                <div>
                  <div className="label">Tổng số cổ phần</div>
                  <div className="text-lg font-semibold tabular-nums">{chain ? tokens(chain.total_supply) : "—"}</div>
                </div>
              </div>
              {d.valuations.length > 0 && (
                <>
                  <ValuationChart events={d.valuations} totalSupplyRaw={chain?.total_supply} />
                  <table className="table mt-4">
                  <thead>
                    <tr>
                      <th>Thời điểm</th>
                      <th>Giá trị cũ</th>
                      <th>Giá trị mới</th>
                      <th>Mã giao dịch</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.valuations.map((v) => (
                      <tr key={v.tx_hash}>
                        <td data-no-i18n="true" className="tabular-nums whitespace-nowrap text-xs">
                          {dateTime(v.timestamp, lang)}
                        </td>
                        <td className="tabular-nums text-[var(--muted)]">{v.old_valuation === "0" ? "—" : usdc(v.old_valuation)}</td>
                        <td className="font-medium tabular-nums">{usdc(v.valuation)}</td>
                        <td className="mono" title={v.tx_hash}>
                          {shortAddr(v.tx_hash)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                </>
              )}
              {isOwner && (
                <form className="mt-4 flex flex-wrap items-end gap-2 border-t border-[var(--line)] pt-4" onSubmit={onValuation}>
                  <Field label="Định giá mới (USD, toàn bộ tài sản)" className="min-w-[220px] flex-1">
                    <input className="input" name="valuation" required inputMode="decimal" placeholder="5000000" />
                  </Field>
                  <button className="btn" type="submit" disabled={busy === "valuation"}>
                    {busy === "valuation" ? "Đang cập nhật…" : "Cập nhật định giá"}
                  </button>
                  <p className="w-full text-xs text-[var(--muted)]">
                    Chỉ Đơn vị phát hành được phép cập nhật định giá; hệ thống sẽ tự động gửi thông báo cho các nhà đầu tư đang nắm giữ.
                  </p>
                </form>
              )}
            </Card>
          )}

          {!isDraft && (
            <TradeHistoryCard
              trades={d.trades}
              symbol={asset.symbol}
              valuationPerTokenRaw={chain?.valuation_per_token}
            />
          )}

          <Card
            title="Hồ sơ pháp lý"
            flush
            actions={
              isOwner ? (
                <button className="btn btn-ghost btn-sm" disabled={busy === "deed"} onClick={() => void generateDeed()}>
                  <FilePlus2 className="h-3.5 w-3.5" strokeWidth={1.75} />
                  {busy === "deed" ? "Đang tạo…" : "Tạo hồ sơ pháp lý mẫu"}
                </button>
              ) : undefined
            }
          >
            {asset.stored_documents.length === 0 ? (
              <Empty>Chưa có tài liệu nào</Empty>
            ) : (
              <div className="divide-y divide-[var(--line)]">
                {asset.stored_documents.map((doc) => {
                  const checked = asset.verification?.documents.find((x) => x.cid === doc.cid);
                  return (
                    <div key={doc.id} className="flex flex-col gap-3 px-5 py-4">
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div className="min-w-0 flex-1">
                          <div className="break-all text-sm font-medium text-[#141413]">{doc.filename}</div>
                          <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-[var(--muted)]">
                            {doc.doc_type === "legal_deed" && (
                              <span className="font-medium text-[#8F622C]">Hồ sơ pháp lý chính</span>
                            )}
                            <span className="tabular-nums">{sizeLabel(doc.size_bytes)}</span>
                            <span title={`Mã xác thực: ${doc.sha256}`}>
                              {isDraft ? (
                                <Badge>Chưa công bố</Badge>
                              ) : (
                                <Badge tone={tone(checked?.status)}>{verifyLabel(checked?.status || "missing")}</Badge>
                              )}
                            </span>
                          </div>
                        </div>

                        <div className="flex flex-wrap items-center gap-2 shrink-0">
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
                              {busy === `ocr-${doc.id}` ? "Đang quét…" : "Quét tự động"}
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
                        </div>
                      </div>

                      {!isDraft && (
                        <div className="flex flex-wrap items-center gap-2">
                          <SignatureBadges sigs={doc.signatures} />
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
            {ocr && (
              <div className="border-t border-[var(--line)] px-4 py-3 text-[13px]">
                <div className="mb-1 font-medium">Kết quả quét hồ sơ pháp lý (chỉ mang tính gợi ý)</div>
                <div className="text-[12px] text-[var(--muted)]">
                  Độ tin cậy {ocr.confidence.toFixed(0)}%
                  {ocr.qr_ok || ocr.fields?.qr_ok ? " · Mã QR đối chiếu: đọc thành công" : " · Mã QR đối chiếu: không đọc được"}
                </div>
                <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-[12px]">
                  {Object.entries(ocr.fields || {}).map(([key, val]) => {
                    if (
                      val == null ||
                      val === "" ||
                      ["qr_ok", "mrz_ok", "mrz_ok_raw", "sources", "residence_normalized", "address_raw", "residence_raw", "metadata_sha256_source"].includes(key)
                    ) {
                      return null;
                    }
                    const hashFromQr = key === "metadata_sha256" && ocr.fields?.metadata_sha256_source === "qr";
                    return (
                      <div key={key}>
                        <dt className="text-[var(--muted)]">
                          {labelOcrField(key)}
                          {hashFromQr ? " (đọc từ QR)" : ""}
                        </dt>
                        <dd className="break-all">{String(val)}</dd>
                      </div>
                    );
                  })}
                </dl>
                {(ocr.warnings || []).length > 0 ? (
                  <ul className="mt-2 list-disc pl-5 text-[12px] text-[#9b2c2c]">
                    {ocr.warnings.map((w) => (
                      <li key={w.code}>{friendlyBackendText(w.message)}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="mt-2 text-[12px] text-[#2f6b3a]">Thông tin trùng khớp với dữ liệu bất động sản đã khai báo.</p>
                )}
              </div>
            )}
            <details className="border-t border-[var(--line)] px-4 py-3 text-xs text-[var(--muted)]">
              <summary className="cursor-pointer font-medium text-[#B8844A] select-none hover:text-[#1B2A24]">
                Xem thông tin đối chiếu
              </summary>
              <div className="mono mt-2 space-y-1 break-all">
                <div>Mã lưu trữ hồ sơ: {asset.verification?.metadata_cid || asset.metadata_cid || "—"}</div>
                <div>Mã xác thực đã lưu: {asset.verification?.onchain_sha256 || "—"}</div>
                <div>Mã xác thực kiểm tra: {asset.verification?.computed_sha256 || "—"}</div>
                {signing?.registry && <div>Sổ lưu xác nhận: {signing.registry}</div>}
                {ocr?.fields_hash && <div>Mã đối chiếu quét tự động: {ocr.fields_hash}</div>}
              </div>
            </details>
          </Card>
        </div>

        <div className="space-y-5">
          {!isDraft && (
            <Card title="Mở bán lần đầu">
              {sale && sale.open ? (
                <div className="mb-3 grid grid-cols-2 gap-3">
                  <div>
                    <div className="label">Đơn giá / cổ phần</div>
                    <div className="font-semibold tabular-nums">{usdc(sale.price_per_token)}</div>
                  </div>
                  <div>
                    <div className="label">Còn lại</div>
                    <div className="font-semibold tabular-nums">{tokens(sale.inventory)}</div>
                  </div>
                </div>
              ) : (
                <p className="mb-3 text-[13px] text-[var(--muted)]">{sale ? "Đợt mở bán đã đóng" : "Chưa mở bán"}</p>
              )}
              {isIssuer && !(sale && sale.open) && saleBlocked && (
                <p className="mb-3 rounded-xl border border-[#B8844A]/35 bg-[#F8EFE2] px-3 py-2 text-xs text-[#8F622C]">
                  {signing?.deed_id
                    ? "Hồ sơ pháp lý cần được Đơn vị phát hành và Bộ phận tuân thủ ký xác nhận đầy đủ trước khi mở bán."
                    : "Hãy tạo hồ sơ pháp lý mẫu, ký xác nhận và chờ Bộ phận tuân thủ thẩm định trước khi mở bán."}
                </p>
              )}
              {isIssuer && !(sale && sale.open) && (
                <form className="grid grid-cols-2 gap-3" onSubmit={onOpenSale}>
                  <Field label="Số cổ phần">
                    <input className="input" name="amount" required inputMode="decimal" placeholder="1000" />
                  </Field>
                  <Field label="Đơn giá (USD)">
                    <input className="input" name="price" required inputMode="decimal" placeholder="50" />
                  </Field>
                  <button className="btn col-span-2" type="submit" disabled={busy === "sale" || saleBlocked}>
                    Mở bán
                  </button>
                </form>
              )}
              {role === "investor" && sale?.open && (
                <div>
                  <form className="flex gap-2" onSubmit={onBuy}>
                    <input
                      className="input"
                      name="amount"
                      value={buyQty}
                      onChange={(e) => setBuyQty(e.target.value)}
                      required
                      inputMode="decimal"
                      placeholder="Số cổ phần"
                      aria-label="Số cổ phần mua"
                    />
                    <button className="btn" type="submit" disabled={busy === "buy"}>
                      {busy === "buy" ? "…" : "Mua ngay"}
                    </button>
                  </form>
                  <PurchaseCalculator
                    amountInput={buyQty}
                    pricePerTokenRaw={sale.price_per_token}
                    symbol={asset.symbol}
                    availableRaw={sale.inventory}
                    usdcBalanceRaw={usdcRaw}
                    totalSupplyRaw={chain?.total_supply}
                    foreignCapBps={rules?.foreign_cap_bps}
                    foreignHeldRaw={rules?.foreign_held}
                    isForeignBuyer={rules?.mine?.is_foreign}
                    lockupSeconds={rules?.lockup_seconds}
                  />
                </div>
              )}
            </Card>
          )}

          {rules && (
            <Card title="Quy định đầu tư">
              <dl className="grid gap-2 text-[13px]">
                <div className="flex justify-between gap-3">
                  <dt className="text-[var(--muted)]">Tỷ lệ sở hữu nước ngoài</dt>
                  <dd className="tabular-nums">
                    {pct(rules.foreign_share_bps)} / hạn mức {pct(rules.foreign_cap_bps)}
                  </dd>
                </div>
                <div className="flex justify-between gap-3">
                  <dt className="text-[var(--muted)]">Số nhà đầu tư nắm giữ</dt>
                  <dd className="tabular-nums">
                    {rules.holder_count} / {rules.max_holders || "∞"}
                  </dd>
                </div>
                <div className="flex justify-between gap-3">
                  <dt className="text-[var(--muted)]">Hạn chế sau mua đợt đầu</dt>
                  <dd>{duration(rules.lockup_seconds)}</dd>
                </div>
              </dl>
            </Card>
          )}

          {isOwner && (
            <Card title="Cập nhật hồ sơ">
              <form className="grid gap-3" onSubmit={onUpload}>
                <Field label="Tài liệu đính kèm (PDF, ảnh, Word)">
                  <input className="input" name="files" type="file" multiple />
                </Field>
                <div className="grid grid-cols-2 gap-3">
                  <Field label="Diện tích (m²)">
                    <input className="input" name="area_m2" defaultValue={asset.area_m2 ?? ""} inputMode="decimal" />
                  </Field>
                  <Field label="Tình trạng pháp lý">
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
