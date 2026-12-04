"use client";
/* eslint-disable @next/next/no-img-element */

import Link from "next/link";
import { FormEvent, Fragment, useMemo, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field, PageHeader } from "@/components/ui";
import { api, resolveCoverUrl, type Listing } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { TOKEN_DECIMALS, USDC_DECIMALS, toRaw, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { useHoldings } from "@/lib/useHoldings";
import { usePaymentOtp } from "@/components/ui/PaymentOtpModal";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { PurchaseCalculator } from "@/components/ui/PurchaseCalculator";
import { TableFilterBar, matchesPriceRange, matchesSearch, type FilterOption } from "@/components/ui/TableFilterBar";

const MARKET_SORT_OPTIONS: FilterOption[] = [
  { value: "newest", vi: "Mới nhất", en: "Newest" },
  { value: "price_asc", vi: "Giá thấp → cao", en: "Price: Low → High" },
  { value: "price_desc", vi: "Giá cao → thấp", en: "Price: High → Low" },
  { value: "remaining_desc", vi: "Còn lại nhiều nhất", en: "Most available" },
];

function MarketPage() {
  const { user } = useAuth();
  const { notify, fail, usdcRaw, refreshUsdc } = useShell();
  const listings = useData(api.listListings, fail);
  const holdings = useHoldings(fail);
  const flags = useData(api.myFlags);
  const pausedSet = useMemo(
    () => new Set((flags.data ?? []).filter((f) => f.paused).map((f) => f.asset_id)),
    [flags.data]
  );
  const { busy, run } = useBusy();
  const otp = usePaymentOtp();
  const me = user?.address.toLowerCase();
  const [buyQty, setBuyQty] = useState<Record<number, string>>({});
  const [query, setQuery] = useState("");
  const [subtype, setSubtype] = useState("all");
  const [minPrice, setMinPrice] = useState("");
  const [maxPrice, setMaxPrice] = useState("");
  const [sort, setSort] = useState("newest");

  const active = useMemo(() => (listings.data ?? []).filter((l) => l.active), [listings.data]);
  const visibleListings = useMemo(() => {
    const filtered = active.filter((l) => {
      if (!matchesSearch([l.title, l.symbol, l.location, `#${l.chain_id}`], query)) return false;
      if (subtype !== "all" && (l.subtype || "").toLowerCase() !== subtype) return false;
      if (!matchesPriceRange(l.price_per_token, minPrice, maxPrice)) return false;
      return true;
    });
    return [...filtered].sort((a, b) => {
      if (sort === "price_asc") return Number(BigInt(a.price_per_token) - BigInt(b.price_per_token));
      if (sort === "price_desc") return Number(BigInt(b.price_per_token) - BigInt(a.price_per_token));
      if (sort === "remaining_desc") return BigInt(b.remaining) > BigInt(a.remaining) ? 1 : BigInt(b.remaining) < BigInt(a.remaining) ? -1 : 0;
      return b.chain_id - a.chain_id;
    });
  }, [active, query, subtype, minPrice, maxPrice, sort]);

  const hasFilters = Boolean(query.trim() || subtype !== "all" || minPrice.trim() || maxPrice.trim() || sort !== "newest");
  const resetFilters = () => {
    setQuery("");
    setSubtype("all");
    setMinPrice("");
    setMaxPrice("");
    setSort("newest");
  };
  const owned = (holdings.data ?? []).filter((h) => BigInt(h.balance) > BigInt(0));
  // What can still be listed: unlocked balance minus what my other active listings already promise.
  const listable = (assetId: number, transferable: string) => {
    const promised = active
      .filter((l) => l.asset_id === assetId && l.seller.toLowerCase() === me)
      .reduce((sum, l) => sum + BigInt(l.remaining), BigInt(0));
    const left = BigInt(transferable) - promised;
    return left > BigInt(0) ? left.toString() : "0";
  };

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
        notify("Đã đăng lệnh bán cổ phần");
        form.reset();
        await reloadAll();
      } catch (err) {
        fail(err);
      }
    });
  }

  function onBuy(l: Listing, e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (pausedSet.has(l.asset_id)) {
      notify(`Cổ phần ${l.symbol} đang tạm dừng giao dịch theo quyết định của quản trị hệ thống`, "err");
      return;
    }
    const form = e.currentTarget;
    const qty = String(new FormData(form).get("amount") || "");
    let raw: string;
    try {
      raw = toRaw(qty, TOKEN_DECIMALS);
    } catch (err) {
      fail(err);
      return;
    }
    const qtyRaw = BigInt(raw);
    if (qtyRaw <= BigInt(0)) {
      notify("Số cổ phần phải lớn hơn 0", "err");
      return;
    }
    const available = BigInt(l.remaining || "0");
    if (qtyRaw > available) {
      notify(`Lệnh bán chỉ còn ${tokens(l.remaining)} ${l.symbol}`, "err");
      return;
    }
    const costRaw = (qtyRaw * BigInt(l.price_per_token || "0")) / BigInt("1000000000000000000");
    if (usdcRaw != null && BigInt(usdcRaw) < costRaw) {
      notify(`Cần ${usdc(costRaw.toString())}, ví chỉ có ${usdc(usdcRaw)}. Hãy nhận thêm USD trước.`, "err");
      return;
    }
    void run(`buy-${l.chain_id}`, async () => {
      try {
        await otp.guard({ tx_type: "MARKET_BUY", target_id: l.chain_id, amount: raw }, async (code) => {
          const res = await api.buyListing(l.chain_id, raw, code);
          notify(`Đã mua ${qty} ${l.symbol} · ${usdc(res.cost)}`);
          setBuyQty((prev) => ({ ...prev, [l.chain_id]: "" }));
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
        notify(`Đã hủy lệnh bán #${l.chain_id}`);
        await reloadAll();
      } catch (err) {
        fail(err);
      }
    });

  return (
    <>
      <PageHeader
        title="Sàn chuyển nhượng"
        subtitle="Mua bán lại cổ phần bất động sản giữa các nhà đầu tư bằng USD — cổ phần được giữ nguyên trong tài khoản người bán cho tới lúc khớp lệnh."
        actions={<ExportCsvButton path="/export/listings.csv" filename="listings.csv" onError={(m) => notify(m, "err")} />}
      />
      {otp.modal}
      <div className="grid items-start gap-5 lg:grid-cols-3">
        <Card title="Lệnh đang chào bán" className="lg:col-span-2" flush>
          {active.length > 0 && (
            <TableFilterBar
              query={query}
              onQueryChange={setQuery}
              subtype={subtype}
              onSubtypeChange={setSubtype}
              minPrice={minPrice}
              maxPrice={maxPrice}
              onMinPriceChange={setMinPrice}
              onMaxPriceChange={setMaxPrice}
              sort={sort}
              onSortChange={setSort}
              sortOptions={MARKET_SORT_OPTIONS}
              totalCount={active.length}
              shownCount={visibleListings.length}
              hasActiveFilters={hasFilters}
              onReset={resetFilters}
            />
          )}
          {!listings.data ? (
            <Empty>Đang tải…</Empty>
          ) : active.length === 0 ? (
            <Empty>Hiện chưa có lệnh chào bán nào</Empty>
          ) : visibleListings.length === 0 ? (
            <Empty>Không có lệnh bán nào phù hợp với bộ lọc hiện tại</Empty>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Bất động sản</th>
                  <th>Người bán</th>
                  <th className="text-right">Đơn giá / cổ phần</th>
                  <th className="text-right">Còn lại</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {visibleListings.map((l) => {
                  const mine = l.seller.toLowerCase() === me;
                  const qtyVal = buyQty[l.chain_id] ?? "";
                  const isPaused = pausedSet.has(l.asset_id);
                  return (
                    <Fragment key={l.chain_id}>
                      <tr className={isPaused ? "bg-[#FAF8F4]/60" : undefined}>
                        <td>
                          <div className="flex items-center gap-3">
                            <img
                              src={resolveCoverUrl(l.cover_url, l.subtype)}
                              alt={l.title}
                              className="h-9 w-12 shrink-0 rounded-lg object-cover border border-[#1B2A24]/10"
                            />
                            <div>
                              <div className="flex flex-wrap items-center gap-1.5">
                                <Link className="font-medium hover:text-[var(--accent)]" href={`/dashboard/assets/${l.asset_id}`}>
                                  {l.title}
                                </Link>
                                {isPaused && <Badge tone="warn">Tạm dừng</Badge>}
                              </div>
                              <div className="mono text-[var(--muted)]">
                                Lệnh #{l.chain_id} · {l.symbol}
                              </div>
                            </div>
                          </div>
                        </td>
                        <td>{mine ? "Bạn" : l.seller_display_name || l.seller_username || l.seller.slice(0, 8)}</td>
                        <td className="text-right tabular-nums">{usdc(l.price_per_token)}</td>
                        <td className="text-right tabular-nums">{tokens(l.remaining)}</td>
                        <td className="text-right">
                          {mine ? (
                            <button
                              className="btn btn-danger btn-sm"
                              disabled={busy === `cancel-${l.chain_id}`}
                              onClick={() => void cancel(l)}
                            >
                              Hủy lệnh
                            </button>
                          ) : (
                            <form className="flex justify-end gap-2" onSubmit={(e) => onBuy(l, e)}>
                              <input
                                className="input w-24"
                                name="amount"
                                value={qtyVal}
                                onChange={(e) => setBuyQty((prev) => ({ ...prev, [l.chain_id]: e.target.value }))}
                                required
                                disabled={isPaused}
                                inputMode="decimal"
                                placeholder="Số cổ phần"
                                aria-label="Số cổ phần mua"
                              />
                              <button
                                className="btn btn-sm h-9"
                                type="submit"
                                disabled={busy === `buy-${l.chain_id}` || isPaused}
                                title={isPaused ? "Tài sản đang tạm dừng giao dịch" : undefined}
                              >
                                {busy === `buy-${l.chain_id}` ? "…" : isPaused ? "Tạm dừng" : "Mua ngay"}
                              </button>
                            </form>
                          )}
                        </td>
                      </tr>
                      {!mine && qtyVal.trim() !== "" && (
                        <tr className="bg-[#FAF8F4]/70">
                          <td colSpan={5} className="pt-0 pb-3">
                            <PurchaseCalculator
                              amountInput={qtyVal}
                              pricePerTokenRaw={l.price_per_token}
                              symbol={l.symbol}
                              availableRaw={l.remaining}
                              usdcBalanceRaw={usdcRaw}
                              totalSupplyRaw={l.total_supply}
                              compact
                            />
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          )}
        </Card>

        <Card title="Đăng bán cổ phần">
          <form className="grid gap-3" onSubmit={onList}>
            <Field label="Bất động sản">
              <select className="input" name="asset_id" required defaultValue="">
                <option value="" disabled>
                  {owned.length ? "Chọn bất động sản" : "Bạn chưa sở hữu cổ phần nào"}
                </option>
                {owned.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.title} · có thể bán {tokens(listable(a.id, a.transferable))}
                    {a.transferable !== a.balance ? ` (đang hạn chế chuyển ${tokens((BigInt(a.balance) - BigInt(a.transferable)).toString())})` : ""}
                  </option>
                ))}
              </select>
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Số lượng cổ phần">
                <input className="input" name="amount" required inputMode="decimal" placeholder="40" />
              </Field>
              <Field label="Đơn giá (USD)">
                <input className="input" name="price" required inputMode="decimal" placeholder="60" />
              </Field>
            </div>
            <button className="btn" type="submit" disabled={busy === "list" || owned.length === 0}>
              {busy === "list" ? "Đang đăng bán…" : "Đăng bán"}
            </button>
          </form>
        </Card>
      </div>
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["investor"]}>
      <MarketPage />
    </AppShell>
  );
}
