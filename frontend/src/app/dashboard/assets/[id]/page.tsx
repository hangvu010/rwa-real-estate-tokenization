"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { LabShell } from "@/components/LabShell";
import { api, type AssetDetail, type PrimarySale } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { TOKEN_DECIMALS, USDC_DECIMALS, fromRaw, toRaw, verifyLabel } from "@/lib/format";

export default function AssetDetailPage() {
  const params = useParams<{ id: string }>();
  const assetId = Number(params.id);
  const { user } = useAuth();
  const [asset, setAsset] = useState<AssetDetail | null>(null);
  const [sale, setSale] = useState<PrimarySale | null>(null);
  const [balance, setBalance] = useState("");
  const [msg, setMsg] = useState("");

  const reload = useCallback(async () => {
    if (!user || !Number.isFinite(assetId)) return;
    const [detail, sales, bal] = await Promise.all([
      api.assetDetail(assetId),
      api.listSales(),
      user ? api.balance(assetId, user.address).catch(() => null) : Promise.resolve(null),
    ]);
    setAsset(detail);
    setSale(sales.find((item) => item.asset_id === assetId) ?? null);
    setBalance(bal ? fromRaw(bal.balance, TOKEN_DECIMALS, detail.symbol) : "—");
  }, [user, assetId]);

  useEffect(() => {
    if (user) void reload().catch((e: Error) => setMsg(e.message));
  }, [user, reload]);

  async function onUpload(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const formEl = e.currentTarget;
    const fd = new FormData(formEl);
    const files = fd.getAll("files").filter((item) => item instanceof File && item.size > 0);
    const body = new FormData();
    for (const file of files) body.append("files", file);
    const area = String(fd.get("area_m2") || "").trim();
    const legal = String(fd.get("legal_status") || "").trim();
    if (area) body.append("area_m2", area);
    if (legal) body.append("legal_status", legal);
    setMsg("");
    try {
      const res = await api.uploadDocuments(assetId, body);
      setMsg(`Đã cập nhật metadata ${res.metadata_cid} · tx ${res.tx_hash}`);
      formEl.reset();
      await reload();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Upload failed");
    }
  }

  async function onOpenSale(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    setMsg("");
    try {
      const res = await api.openSale({
        asset_id: assetId,
        amount: toRaw(String(fd.get("amount") || ""), TOKEN_DECIMALS),
        price_per_token: toRaw(String(fd.get("price") || ""), USDC_DECIMALS),
      });
      setMsg(`Đã mở bán sơ cấp · tồn ${fromRaw(res.inventory, TOKEN_DECIMALS)}`);
      await reload();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Open sale failed");
    }
  }

  async function onBuy(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    setMsg("");
    try {
      const res = await api.buySale(assetId, toRaw(String(fd.get("amount") || ""), TOKEN_DECIMALS));
      setMsg(`Đã mua · phí ${fromRaw(res.cost, USDC_DECIMALS, "mUSDC")} · tx ${res.tx_hash}`);
      await reload();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Buy failed");
    }
  }

  const status = asset?.verification.status ?? "missing";
  const badgeClass =
    status === "verified"
      ? "bg-[var(--accent-soft)] text-[var(--accent)]"
      : status === "mismatch"
        ? "bg-red-100 text-red-800"
        : "bg-amber-100 text-amber-900";

  return (
    <LabShell>
      {msg && (
        <p className="panel break-all px-4 py-3 text-sm" style={{ background: "var(--accent-soft)" }}>
          {msg}
        </p>
      )}
      {!asset ? (
        <p className="text-[var(--muted)]">Đang đọc tài sản…</p>
      ) : (
        <>
          <section className="panel space-y-3 p-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-2xl font-semibold" style={{ fontFamily: "var(--font-fraunces), serif" }}>
                {asset.title}
              </h2>
              <span className={`rounded-full px-3 py-1 text-sm font-semibold ${badgeClass}`}>
                {verifyLabel(status)}
              </span>
            </div>
            <p className="text-sm text-[var(--muted)]">
              {asset.subtype} · {asset.symbol}
              {asset.area_m2 != null ? ` · ${asset.area_m2} m²` : ""} · {asset.location}
            </p>
            <p>{asset.description}</p>
            <p className="text-sm">Pháp lý: {asset.legal_status || "—"}</p>
            <p className="font-mono text-xs text-[var(--muted)]">token {asset.token_address}</p>
            <p className="text-sm">Số dư của bạn: {balance || "…"}</p>
            <div className="space-y-1 font-mono text-xs text-[var(--muted)]">
              <div>on-chain sha256: {asset.verification.onchain_sha256}</div>
              <div>tính lại từ IPFS: {asset.verification.computed_sha256 || "—"}</div>
              <div>CID: {asset.verification.metadata_cid || asset.metadata_cid || "—"}</div>
            </div>
            {asset.verification.error && (
              <p className="text-sm text-[var(--warn)]">{asset.verification.error}</p>
            )}
          </section>

          <section className="panel space-y-3 p-6">
            <h2 className="text-xl font-semibold">Hồ sơ bất động sản</h2>
            {asset.stored_documents.length === 0 && (
              <p className="text-sm text-[var(--muted)]">Chưa có tệp đính kèm.</p>
            )}
            <div className="space-y-2">
              {asset.stored_documents.map((doc) => {
                const checked = asset.verification.documents.find((item) => item.cid === doc.cid);
                return (
                  <div
                    key={doc.id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--line)] bg-white px-4 py-3"
                  >
                    <div>
                      <div className="font-medium">{doc.filename}</div>
                      <div className="font-mono text-xs text-[var(--muted)]">{doc.cid}</div>
                      <div className="text-sm text-[var(--muted)]">
                        sha256 {doc.sha256.slice(0, 16)}… · {verifyLabel(checked?.status || "missing")}
                      </div>
                    </div>
                    <button
                      className="btn"
                      type="button"
                      onClick={() => {
                        setMsg("");
                        void api.downloadDocument(asset.id, doc.cid, doc.filename).catch((err: unknown) => {
                          setMsg(err instanceof Error ? err.message : "Tải xuống thất bại");
                        });
                      }}
                    >
                      Tải xuống
                    </button>
                  </div>
                );
              })}
            </div>

            {user?.role_label === "issuer" && (
              <form className="grid gap-3 sm:grid-cols-2" onSubmit={onUpload}>
                <div className="sm:col-span-2">
                  <label className="label">Tệp (PDF, ảnh sổ hồng)</label>
                  <input className="input" name="files" type="file" multiple />
                </div>
                <div>
                  <label className="label">Diện tích m²</label>
                  <input className="input" name="area_m2" defaultValue={asset.area_m2 ?? ""} inputMode="decimal" />
                </div>
                <div>
                  <label className="label">Tình trạng pháp lý</label>
                  <input className="input" name="legal_status" defaultValue={asset.legal_status} />
                </div>
                <button className="btn sm:col-span-2 sm:w-fit" type="submit">
                  Tải lên và ghi CID on-chain
                </button>
              </form>
            )}
          </section>

          <section className="panel space-y-3 p-6">
            <h2 className="text-xl font-semibold">Bán sơ cấp</h2>
            {sale ? (
              <p className="text-sm text-[var(--muted)]">
                {sale.open ? "Đang mở" : "Đã đóng"} · giá {fromRaw(sale.price_per_token, USDC_DECIMALS, "mUSDC")} / token
                · tồn {fromRaw(sale.inventory, TOKEN_DECIMALS, asset.symbol)}
              </p>
            ) : (
              <p className="text-sm text-[var(--muted)]">Chưa mở bán.</p>
            )}
            {user?.role_label === "issuer" && (
              <form className="grid gap-3 sm:grid-cols-2" onSubmit={onOpenSale}>
                <div>
                  <label className="label">Số token chào bán</label>
                  <input className="input" name="amount" required placeholder="1000" />
                </div>
                <div>
                  <label className="label">Giá mUSDC / token</label>
                  <input className="input" name="price" required placeholder="50" />
                </div>
                <button className="btn sm:col-span-2 sm:w-fit" type="submit">
                  Mở bán (issuer duyệt allowance)
                </button>
              </form>
            )}
            {user?.role_label === "investor" && sale?.open && (
              <form className="flex flex-wrap items-end gap-3" onSubmit={onBuy}>
                <div>
                  <label className="label">Số lượng mua</label>
                  <input className="input" name="amount" required placeholder="100" />
                </div>
                <button className="btn" type="submit">
                  Mua bằng mUSDC
                </button>
              </form>
            )}
          </section>
        </>
      )}
    </LabShell>
  );
}
