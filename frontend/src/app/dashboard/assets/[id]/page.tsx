"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";
import { useParams } from "next/navigation";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field } from "@/components/ui";
import { api } from "@/lib/api";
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
  const isIssuer = role === "issuer";

  const [loadError, setLoadError] = useState<string | null>(null);
  const detail = useData(async () => {
    if (!Number.isInteger(assetId) || assetId <= 0) throw new Error("Mã tài sản không hợp lệ");
    const [asset, sales, bal] = await Promise.all([
      api.assetDetail(assetId),
      api.listSales(),
      user ? api.balance(assetId, user.address).catch(() => null) : Promise.resolve(null),
    ]);
    setLoadError(null);
    return { asset, sale: sales.find((s) => s.asset_id === assetId) ?? null, balance: bal?.balance ?? "0" };
  }, (err) => setLoadError(friendlyError(err)));

  const d = detail.data;
  const asset = d?.asset;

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
    void run("buy", async () => {
      try {
        const res = await api.buySale(assetId, toRaw(qty, TOKEN_DECIMALS));
        notify(`Đã mua ${qty} ${asset?.symbol ?? ""} · ${usdc(res.cost)}`);
        form.reset();
        await Promise.all([detail.reload(), refreshUsdc()]);
      } catch (err) {
        fail(err);
      }
    });
  }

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

  const status = asset.verification.status;
  const sale = d.sale;
  const rules = asset.rules;
  const locked = rules?.mine && BigInt(rules.mine.locked) > BigInt(0) ? rules.mine : null;

  return (
    <>
      <div className="mb-5">
        <Link href="/dashboard" className="text-xs text-[var(--muted)] hover:text-[var(--ink)]">
          ← Quay lại
        </Link>
        <div className="mt-1 flex flex-wrap items-center gap-3">
          <h1 className="text-xl font-semibold tracking-tight">{asset.title}</h1>
          <Badge>{SUBTYPE_LABEL[asset.subtype] ?? asset.subtype}</Badge>
          <Badge tone={tone(status)}>{verifyLabel(status)}</Badge>
        </div>
      </div>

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

          <Card title="Hồ sơ pháp lý" flush>
            {asset.stored_documents.length === 0 ? (
              <Empty>Chưa có tệp</Empty>
            ) : (
              <table className="table">
                <thead>
                  <tr>
                    <th>Tệp</th>
                    <th>Kích thước</th>
                    <th>Xác minh</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {asset.stored_documents.map((doc) => {
                    const checked = asset.verification.documents.find((x) => x.cid === doc.cid);
                    return (
                      <tr key={doc.id}>
                        <td className="font-medium">{doc.filename}</td>
                        <td className="text-[var(--muted)]">{sizeLabel(doc.size_bytes)}</td>
                        <td>
                          <span title={`sha256 ${doc.sha256}`}>
                            <Badge tone={tone(checked?.status)}>{verifyLabel(checked?.status || "missing")}</Badge>
                          </span>
                        </td>
                        <td className="text-right">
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
            <details className="border-t border-[var(--line)] px-4 py-3 text-xs text-[var(--muted)]">
              <summary className="cursor-pointer select-none">Chi tiết xác minh</summary>
              <div className="mono mt-2 space-y-1 break-all">
                <div>CID: {asset.verification.metadata_cid || asset.metadata_cid || "—"}</div>
                <div>On-chain: {asset.verification.onchain_sha256 || "—"}</div>
                <div>IPFS: {asset.verification.computed_sha256 || "—"}</div>
              </div>
            </details>
          </Card>
        </div>

        <div className="space-y-5">
          <Card title="Bán sơ cấp">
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
            {isIssuer && !(sale && sale.open) && (
              <form className="grid grid-cols-2 gap-3" onSubmit={onOpenSale}>
                <Field label="Số token">
                  <input className="input" name="amount" required inputMode="decimal" placeholder="1000" />
                </Field>
                <Field label="Giá (mUSDC)">
                  <input className="input" name="price" required inputMode="decimal" placeholder="50" />
                </Field>
                <button className="btn col-span-2" type="submit" disabled={busy === "sale"}>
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

          {isIssuer && (
            <Card title="Cập nhật hồ sơ">
              <form className="grid gap-3" onSubmit={onUpload}>
                <Field label="Tệp (PDF, ảnh)">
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
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["issuer", "investor"]}>
      <AssetPage />
    </AppShell>
  );
}
