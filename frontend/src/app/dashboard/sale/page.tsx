"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { LabShell } from "@/components/LabShell";
import { api, type PrimarySale } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { TOKEN_DECIMALS, USDC_DECIMALS, fromRaw, toRaw } from "@/lib/format";

export default function SalePage() {
  const { user } = useAuth();
  const [sales, setSales] = useState<PrimarySale[]>([]);
  const [msg, setMsg] = useState("");

  const reload = useCallback(async () => {
    if (!user) return;
    setSales(await api.listSales());
  }, [user]);

  useEffect(() => {
    if (user) void reload().catch((e: Error) => setMsg(e.message));
  }, [user, reload]);

  async function onBuy(assetId: number, e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    setMsg("");
    try {
      const res = await api.buySale(assetId, toRaw(String(fd.get("amount") || ""), TOKEN_DECIMALS));
      setMsg(`Mua thành công · ${fromRaw(res.cost, USDC_DECIMALS, "mUSDC")} · tx ${res.tx_hash}`);
      await reload();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Buy failed");
    }
  }

  return (
    <LabShell>
      <section className="panel space-y-4 p-6">
        <h2 className="text-2xl font-semibold" style={{ fontFamily: "var(--font-fraunces), serif" }}>
          Bán sơ cấp
        </h2>
        <p className="text-sm text-[var(--muted)]">
          Issuer mở bán trên trang hồ sơ từng tài sản. Nhà đầu tư cần mUSDC (nút faucet ở trên) và đã được whitelist KYC.
        </p>
        {msg && (
          <p className="break-all rounded-xl px-4 py-3 text-sm" style={{ background: "var(--accent-soft)" }}>
            {msg}
          </p>
        )}
        {sales.length === 0 && <p className="text-sm text-[var(--muted)]">Chưa có đợt bán.</p>}
        <div className="space-y-3">
          {sales.map((sale) => (
            <article key={sale.id} className="rounded-xl border border-[var(--line)] bg-white px-4 py-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="font-medium">
                    {sale.title} <span className="text-sm text-[var(--muted)]">({sale.symbol})</span>
                  </div>
                  <div className="text-sm text-[var(--muted)]">
                    {sale.open ? "Đang mở" : "Đã đóng"} · {fromRaw(sale.price_per_token, USDC_DECIMALS, "mUSDC")} / token
                    · tồn {fromRaw(sale.inventory, TOKEN_DECIMALS, sale.symbol)} · {sale.seller_username}
                  </div>
                </div>
                <Link className="btn btn-ghost" href={`/dashboard/assets/${sale.asset_id}`}>
                  Hồ sơ
                </Link>
              </div>
              {user?.role_label === "investor" && sale.open && (
                <form className="mt-3 flex flex-wrap items-end gap-3" onSubmit={(e) => onBuy(sale.asset_id, e)}>
                  <div>
                    <label className="label">Số lượng</label>
                    <input className="input" name="amount" required placeholder="10" />
                  </div>
                  <button className="btn" type="submit">
                    Mua
                  </button>
                </form>
              )}
            </article>
          ))}
        </div>
      </section>
    </LabShell>
  );
}
