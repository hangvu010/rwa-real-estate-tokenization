"use client";

import Link from "next/link";
import { FormEvent } from "react";
import { useShell } from "@/components/AppShell";
import { Card, Empty, Field } from "@/components/ui";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { usePaymentOtp } from "@/components/ui/PaymentOtpModal";
import { api, type Listing } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { TOKEN_DECIMALS, USDC_DECIMALS, pct, toRaw, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { useHoldings } from "@/lib/useHoldings";

/** Secondary Marketplace escrow listings tab (existing P0/P1 behavior preserved verbatim). */
export function EscrowListingsTab() {
  const { user } = useAuth();
  const { notify, fail, refreshUsdc } = useShell();
  const listings = useData(api.listListings, fail);
  const holdings = useHoldings(fail);
  const { busy, run } = useBusy();
  const otp = usePaymentOtp();
  const me = user?.address.toLowerCase();
  const active = (listings.data ?? []).filter((l) => l.active);
  const owned = (holdings.data ?? []).filter((h) => BigInt(h.balance) > BigInt(0));
  const fee = useData(api.marketFee, fail);
  // Listed tokens are escrowed by the Marketplace, so the wallet's unlocked balance is what is left to list.
  const myEscrow = active
    .filter((l) => l.seller.toLowerCase() === me)
    .reduce((sum, l) => sum + BigInt(l.remaining), BigInt(0));
  const myListings = active.filter((l) => l.seller.toLowerCase() === me).length;

  const reloadAll = () => Promise.all([listings.reload(), holdings.reload(), refreshUsdc()]);

  function onList(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const fd = new FormData(form);
    void run("list", async () => {
      try {
        await api.createListing({
          asset_id: Number(fd.get("asset_id")),
          amount: toRaw(String(fd.get("amount") || ""), TOKEN_DECIMALS),
          price_per_token: toRaw(String(fd.get("price") || ""), USDC_DECIMALS),
        });
        notify("Đã niêm yết");
        form.reset();
        await reloadAll();
      } catch (err) {
        fail(err);
      }
    });
  }

  function onBuy(l: Listing, e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const qty = String(new FormData(form).get("amount") || "");
    void run(`buy-${l.chain_id}`, async () => {
      try {
        const raw = toRaw(qty, TOKEN_DECIMALS);
        await otp.guard({ tx_type: "MARKET_BUY", target_id: l.chain_id, amount: raw }, async (code) => {
          const res = await api.buyListing(l.chain_id, raw, code);
          notify(`Đã mua ${qty} ${l.symbol} · ${usdc(res.cost)}`);
          form.reset();
          await reloadAll();
        });
      } catch (err) {
        fail(err);
      }
    });
  }

  const cancel = (l: Listing) =>
    run(`cancel-${l.chain_id}`, async () => {
      try {
        await api.cancelListing(l.chain_id);
        notify(`Đã hủy lệnh #${l.chain_id}; token chưa bán đã về ví`);
        await reloadAll();
      } catch (err) {
        fail(err);
      }
    });

  return (
    <>
      {otp.modal}
      <div className="mb-4 flex items-center justify-between gap-3">
        <p className="ds-muted text-sm">
          Token niêm yết được ký gửi trong hợp đồng sàn tới khi khớp hoặc hủy lệnh; người mua trả tiền và nhận token trong cùng một giao dịch.
        </p>
        <ExportCsvButton path="/export/listings.csv" filename="listings.csv" onError={(m) => notify(m, "err")} />
      </div>
      <div className="grid items-start gap-5 lg:grid-cols-3">
        <Card title="Lệnh đang bán" className="lg:col-span-2" flush>
          {!listings.data ? (
            <Empty>Đang tải…</Empty>
          ) : active.length === 0 ? (
            <Empty>Chưa có lệnh</Empty>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Tài sản</th>
                  <th>Người bán</th>
                  <th className="text-right">Giá / token</th>
                  <th className="text-right">Còn lại</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {active.map((l) => {
                  const mine = l.seller.toLowerCase() === me;
                  return (
                    <tr key={l.chain_id}>
                      <td>
                        <Link className="font-medium hover:text-[var(--accent)]" href={`/dashboard/assets/${l.asset_id}`}>
                          {l.title}
                        </Link>
                        <div className="mono text-[var(--muted)]">
                          #{l.chain_id} · {l.symbol}
                        </div>
                      </td>
                      <td>{mine ? "Bạn" : l.seller_display_name || l.seller_username || l.seller.slice(0, 8)}</td>
                      <td className="text-right tabular-nums">
                        {usdc(l.price_per_token)}
                        {l.fee_bps > 0 && <div className="text-[11px] text-[var(--muted)]">phí sàn {pct(l.fee_bps)}</div>}
                      </td>
                      <td className="text-right tabular-nums">{tokens(l.remaining)}</td>
                      <td className="text-right">
                        {mine ? (
                          <button
                            className="btn btn-danger btn-sm"
                            disabled={busy === `cancel-${l.chain_id}`}
                            onClick={() => void cancel(l)}
                          >
                            Hủy
                          </button>
                        ) : (
                          <form className="flex justify-end gap-2" onSubmit={(e) => onBuy(l, e)}>
                            <input
                              className="input w-24"
                              name="amount"
                              required
                              inputMode="decimal"
                              placeholder="Số lượng"
                              aria-label="Số lượng mua"
                            />
                            <button className="btn btn-sm h-9" type="submit" disabled={busy === `buy-${l.chain_id}`}>
                              {busy === `buy-${l.chain_id}` ? "…" : "Mua"}
                            </button>
                          </form>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </Card>

        <Card title="Niêm yết bán">
          <form className="grid gap-3" onSubmit={onList}>
            <Field label="Tài sản">
              <select className="input" name="asset_id" required defaultValue="">
                <option value="" disabled>
                  {owned.length ? "Chọn tài sản" : "Chưa có token"}
                </option>
                {owned.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.title} · bán được {tokens(a.transferable)}
                    {a.transferable !== a.balance ? ` (đang khóa ${tokens((BigInt(a.balance) - BigInt(a.transferable)).toString())})` : ""}
                  </option>
                ))}
              </select>
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Số lượng">
                <input className="input" name="amount" required inputMode="decimal" placeholder="40" />
              </Field>
              <Field label="Giá (mUSDC)">
                <input className="input" name="price" required inputMode="decimal" placeholder="60" />
              </Field>
            </div>
            <p className="text-[12px] leading-relaxed text-[var(--muted)]">
              {fee.data ? (
                fee.data.fee_bps > 0 ? (
                  <>Phí sàn {pct(fee.data.fee_bps)} trừ vào tiền bạn nhận, giữ nguyên cho lệnh này kể cả khi sàn đổi phí. </>
                ) : (
                  <>Sàn hiện không thu phí. </>
                )
              ) : null}
              Hủy lệnh trả phần chưa bán về ví.
              {myEscrow > BigInt(0) && <> Đang ký gửi {tokens(myEscrow.toString())} trên {myListings} lệnh.</>}
            </p>
            <button className="btn" type="submit" disabled={busy === "list" || owned.length === 0}>
              {busy === "list" ? "Đang niêm yết…" : "Niêm yết"}
            </button>
          </form>
        </Card>
      </div>
    </>
  );
}
