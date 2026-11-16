"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { LabShell } from "@/components/LabShell";
import { api, type Listing } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { TOKEN_DECIMALS, USDC_DECIMALS, fromRaw, toRaw } from "@/lib/format";

type Asset = { id: number; title: string; symbol: string; token_address: string | null };

export default function MarketPage() {
  const { user } = useAuth();
  const [listings, setListings] = useState<Listing[]>([]);
  const [assets, setAssets] = useState<Asset[]>([]);
  const [msg, setMsg] = useState("");
  const canTrade = user?.role_label === "investor" || user?.role_label === "issuer";

  const reload = useCallback(async () => {
    if (!user) return;
    const [rows, owned] = await Promise.all([api.listListings(), api.listAssets()]);
    setListings(rows);
    setAssets(owned.filter((item) => item.token_address));
  }, [user]);

  useEffect(() => {
    if (user) void reload().catch((e: Error) => setMsg(e.message));
  }, [user, reload]);

  async function onList(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const fd = new FormData(form);
    setMsg("");
    try {
      const res = await api.createListing({
        asset_id: Number(fd.get("asset_id")),
        amount: toRaw(String(fd.get("amount") || ""), TOKEN_DECIMALS),
        price_per_token: toRaw(String(fd.get("price") || ""), USDC_DECIMALS),
      });
      setMsg(`Đã niêm yết #${res.chain_id} · tx ${res.tx_hash ?? ""}`);
      form.reset();
      await reload();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "List failed");
    }
  }

  async function onBuy(chainId: number, e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    setMsg("");
    try {
      const res = await api.buyListing(chainId, toRaw(String(fd.get("amount") || ""), TOKEN_DECIMALS));
      setMsg(
        `Đã mua · ${fromRaw(res.cost, USDC_DECIMALS, "mUSDC")} · còn ${fromRaw(res.remaining, TOKEN_DECIMALS)} · tx ${res.tx_hash}`
      );
      await reload();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Buy failed");
    }
  }

  async function onCancel(chainId: number) {
    setMsg("");
    try {
      await api.cancelListing(chainId);
      setMsg(`Đã hủy lệnh #${chainId}`);
      await reload();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Cancel failed");
    }
  }

  return (
    <LabShell>
      <section className="panel space-y-4 p-6">
        <h2 className="text-2xl font-semibold" style={{ fontFamily: "var(--font-fraunces), serif" }}>
          Thị trường thứ cấp
        </h2>
        <p className="text-sm text-[var(--muted)]">
          Giá cố định, thanh toán bằng mUSDC. Người bán approve token cho Marketplace; hợp đồng kéo token từ người bán
          sang người mua trong cùng một giao dịch (không giữ hộ). Cả hai phải KYC và không bị đóng băng.
        </p>
        {msg && (
          <p className="break-all rounded-xl px-4 py-3 text-sm" style={{ background: "var(--accent-soft)" }}>
            {msg}
          </p>
        )}
        {canTrade && (
          <form className="grid gap-3 sm:grid-cols-3" onSubmit={onList}>
            <div className="sm:col-span-3">
              <label className="label">Tài sản</label>
              <select className="input" name="asset_id" required defaultValue="">
                <option value="" disabled>
                  Chọn asset
                </option>
                {assets.map((asset) => (
                  <option key={asset.id} value={asset.id}>
                    #{asset.id} {asset.title} ({asset.symbol})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="label">Số lượng</label>
              <input className="input" name="amount" required placeholder="40" />
            </div>
            <div>
              <label className="label">Giá mUSDC / token</label>
              <input className="input" name="price" required placeholder="60" />
            </div>
            <div className="flex items-end">
              <button className="btn w-full" type="submit">
                Niêm yết
              </button>
            </div>
          </form>
        )}
      </section>

      <section className="space-y-3">
        {listings.length === 0 && <p className="text-sm text-[var(--muted)]">Chưa có lệnh.</p>}
        {listings.map((listing) => {
          const mine = user?.address.toLowerCase() === listing.seller.toLowerCase();
          return (
            <article key={listing.chain_id} className="panel space-y-3 px-4 py-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="font-medium">
                    #{listing.chain_id} {listing.title}{" "}
                    <span className="text-sm text-[var(--muted)]">
                      ({listing.symbol}) · {listing.active ? "đang bán" : "đã đóng"}
                    </span>
                  </div>
                  <div className="text-sm text-[var(--muted)]">
                    Người bán {listing.seller_username || listing.seller} · còn{" "}
                    {fromRaw(listing.remaining, TOKEN_DECIMALS, listing.symbol)} · giá{" "}
                    {fromRaw(listing.price_per_token, USDC_DECIMALS, "mUSDC")}
                  </div>
                </div>
                <Link className="btn btn-ghost" href={`/dashboard/assets/${listing.asset_id}`}>
                  Hồ sơ
                </Link>
              </div>
              {listing.active && canTrade && !mine && (
                <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => onBuy(listing.chain_id, e)}>
                  <div>
                    <label className="label">Mua một phần hoặc toàn bộ</label>
                    <input className="input" name="amount" required placeholder="25" />
                  </div>
                  <button className="btn" type="submit">
                    Mua
                  </button>
                </form>
              )}
              {listing.active && mine && (
                <button className="btn btn-ghost" onClick={() => void onCancel(listing.chain_id)}>
                  Hủy lệnh
                </button>
              )}
            </article>
          );
        })}
      </section>
    </LabShell>
  );
}
