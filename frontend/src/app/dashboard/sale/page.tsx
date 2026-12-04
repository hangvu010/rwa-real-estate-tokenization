"use client";
/* eslint-disable @next/next/no-img-element */

import Link from "next/link";
import { FormEvent, Fragment, useMemo, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field, PageHeader } from "@/components/ui";
import { api, resolveCoverUrl, type PrimarySale } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { TOKEN_DECIMALS, USDC_DECIMALS, toRaw, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { useHoldings } from "@/lib/useHoldings";
import { usePaymentOtp } from "@/components/ui/PaymentOtpModal";
import { usePurchaseAck } from "@/components/ui/PurchaseAckModal";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { PurchaseCalculator } from "@/components/ui/PurchaseCalculator";
import { TableFilterBar, matchesPriceRange, matchesSearch, type FilterOption } from "@/components/ui/TableFilterBar";

const SALE_SORT_OPTIONS: FilterOption[] = [
  { value: "newest", vi: "Mới nhất", en: "Newest" },
  { value: "price_asc", vi: "Giá thấp → cao", en: "Price: Low → High" },
  { value: "price_desc", vi: "Giá cao → thấp", en: "Price: High → Low" },
  { value: "inventory_desc", vi: "Còn lại nhiều nhất", en: "Most available" },
];

const SALE_STATUS_OPTIONS: FilterOption[] = [
  { value: "all", vi: "Tất cả trạng thái", en: "All statuses" },
  { value: "open", vi: "Đang mở", en: "Open" },
  { value: "closed", vi: "Đã đóng", en: "Closed" },
];

function SalePage() {
  const { user } = useAuth();
  const { role, notify, fail, usdcRaw, refreshUsdc } = useShell();
  const sales = useData(api.listSales, fail);
  const holdings = useHoldings(fail);
  const kyc = useData(api.kycStatus);
  const flags = useData(api.myFlags);
  const pausedSet = useMemo(
    () => new Set((flags.data ?? []).filter((f) => f.paused).map((f) => f.asset_id)),
    [flags.data]
  );
  const { busy, run } = useBusy();
  const otp = usePaymentOtp();
  const ack = usePurchaseAck();
  const isIssuer = role === "issuer";
  const me = user?.address.toLowerCase();
  const [buyQty, setBuyQty] = useState<Record<number, string>>({});
  const [query, setQuery] = useState("");
  const [subtype, setSubtype] = useState("all");
  const [status, setStatus] = useState("all");
  const [minPrice, setMinPrice] = useState("");
  const [maxPrice, setMaxPrice] = useState("");
  const [sort, setSort] = useState("newest");

  const baseRows = useMemo(
    () => (sales.data ?? []).filter((s) => (isIssuer ? s.seller.toLowerCase() === me : s.open)),
    [sales.data, isIssuer, me]
  );

  const rows = useMemo(() => {
    const filtered = baseRows.filter((s) => {
      if (!matchesSearch([s.title, s.symbol, s.location], query)) return false;
      if (subtype !== "all" && s.subtype.toLowerCase() !== subtype) return false;
      if (isIssuer && status !== "all") {
        if (status === "open" && !s.open) return false;
        if (status === "closed" && s.open) return false;
      }
      if (!matchesPriceRange(s.price_per_token, minPrice, maxPrice)) return false;
      return true;
    });
    return [...filtered].sort((a, b) => {
      if (sort === "price_asc") return Number(BigInt(a.price_per_token) - BigInt(b.price_per_token));
      if (sort === "price_desc") return Number(BigInt(b.price_per_token) - BigInt(a.price_per_token));
      if (sort === "inventory_desc") return BigInt(b.inventory) > BigInt(a.inventory) ? 1 : BigInt(b.inventory) < BigInt(a.inventory) ? -1 : 0;
      return b.id - a.id;
    });
  }, [baseRows, query, subtype, isIssuer, status, minPrice, maxPrice, sort]);

  const hasFilters = Boolean(query.trim() || subtype !== "all" || (isIssuer && status !== "all") || minPrice.trim() || maxPrice.trim() || sort !== "newest");
  const resetFilters = () => {
    setQuery("");
    setSubtype("all");
    setStatus("all");
    setMinPrice("");
    setMaxPrice("");
    setSort("newest");
  };

  function onOpen(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const fd = new FormData(form);
    void run("open", async () => {
      try {
        await api.openSale({
          asset_id: Number(fd.get("asset_id")),
          amount: toRaw(String(fd.get("amount") || ""), TOKEN_DECIMALS),
          price_per_token: toRaw(String(fd.get("price") || ""), USDC_DECIMALS),
        });
        notify("Đã mở đợt bán lần đầu");
        form.reset();
        await Promise.all([sales.reload(), holdings.reload()]);
      } catch (err) {
        fail(err);
      }
    });
  }

  function onBuy(s: PrimarySale, e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (pausedSet.has(s.asset_id)) {
      notify(`Cổ phần ${s.symbol} đang tạm dừng giao dịch theo quyết định của quản trị hệ thống`, "err");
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
    const available = BigInt(s.inventory || "0");
    if (qtyRaw > available) {
      notify(`Đợt bán chỉ còn ${tokens(s.inventory)} ${s.symbol}`, "err");
      return;
    }
    const costRaw = (qtyRaw * BigInt(s.price_per_token || "0")) / BigInt("1000000000000000000");
    if (usdcRaw != null && BigInt(usdcRaw) < costRaw) {
      notify(`Cần ${usdc(costRaw.toString())}, ví chỉ có ${usdc(usdcRaw)}. Hãy nhận thêm USD trước.`, "err");
      return;
    }
    // Step 1: PurchaseAck (read the signed deed). Step 2: OTP + payment.
    ack.guard({ assetId: s.asset_id, amount: raw, symbol: s.symbol }, () =>
      run(`buy-${s.asset_id}`, async () => {
        try {
          await otp.guard({ tx_type: "PRIMARY_BUY", target_id: s.asset_id, amount: raw }, async (code) => {
            const res = await api.buySale(s.asset_id, raw, code);
            notify(`Đã mua ${qty} ${s.symbol} · ${usdc(res.cost)}`);
            setBuyQty((prev) => ({ ...prev, [s.asset_id]: "" }));
            form.reset();
            await Promise.all([sales.reload(), refreshUsdc()]);
          });
        } catch (err) {
          fail(err);
        }
      })
    );
  }

  const close = (s: PrimarySale) =>
    run(`close-${s.asset_id}`, async () => {
      try {
        await api.closeSale(s.asset_id);
        notify(`Đã đóng đợt mở bán ${s.symbol}`);
        await sales.reload();
      } catch (err) {
        fail(err);
      }
    });

  const table = (
    <Card title={isIssuer ? "Đợt mở bán của bạn" : "Dự án đang mở bán"} className={isIssuer ? "lg:col-span-2" : ""} flush>
      {baseRows.length > 0 && (
        <TableFilterBar
          query={query}
          onQueryChange={setQuery}
          subtype={subtype}
          onSubtypeChange={setSubtype}
          status={isIssuer ? status : undefined}
          onStatusChange={isIssuer ? setStatus : undefined}
          statusOptions={isIssuer ? SALE_STATUS_OPTIONS : undefined}
          minPrice={minPrice}
          maxPrice={maxPrice}
          onMinPriceChange={setMinPrice}
          onMaxPriceChange={setMaxPrice}
          sort={sort}
          onSortChange={setSort}
          sortOptions={SALE_SORT_OPTIONS}
          totalCount={baseRows.length}
          shownCount={rows.length}
          hasActiveFilters={hasFilters}
          onReset={resetFilters}
        />
      )}
      {!sales.data ? (
        <Empty>Đang tải…</Empty>
      ) : baseRows.length === 0 ? (
        <Empty>Hiện chưa có đợt mở bán nào</Empty>
      ) : rows.length === 0 ? (
        <Empty>Không có đợt mở bán nào phù hợp với bộ lọc hiện tại</Empty>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Bất động sản</th>
              <th className="text-right">Đơn giá / cổ phần</th>
              <th className="text-right">Còn lại</th>
              {isIssuer && <th>Trạng thái</th>}
              <th />
            </tr>
          </thead>
          <tbody>
            {rows.map((s) => {
              const qtyVal = buyQty[s.asset_id] ?? "";
              const isPaused = pausedSet.has(s.asset_id);
              return (
                <Fragment key={s.id}>
                  <tr className={isPaused ? "bg-[#FAF8F4]/60" : undefined}>
                    <td>
                      <div className="flex items-center gap-3">
                        <img
                          src={resolveCoverUrl(s.cover_url, s.subtype)}
                          alt={s.title}
                          className="h-9 w-12 shrink-0 rounded-lg object-cover border border-[#1B2A24]/10"
                        />
                        <div>
                          <div className="flex flex-wrap items-center gap-1.5">
                            <Link className="font-medium hover:text-[var(--accent)]" href={`/dashboard/assets/${s.asset_id}`}>
                              {s.title}
                            </Link>
                            {isPaused && <Badge tone="warn">Tạm dừng</Badge>}
                          </div>
                          <div className="mono text-[var(--muted)]">
                            {s.symbol}
                            {s.location ? ` · ${s.location}` : ""}
                          </div>
                        </div>
                      </div>
                      {s.open && s.seller_frozen && (
                        <div className="mt-1 text-xs font-medium text-[var(--danger)]">
                          {isIssuer
                            ? "Tài khoản của bạn đang bị tạm khóa với bất động sản này: nhà đầu tư chưa thể mua cho đến khi Bộ phận tuân thủ mở khóa."
                            : "Tài khoản bên bán đang bị tạm khóa: tạm thời chưa thể mua trong đợt mở bán này."}
                        </div>
                      )}
                    </td>
                    <td className="text-right tabular-nums">{usdc(s.price_per_token)}</td>
                    <td className="text-right tabular-nums">{tokens(s.inventory)}</td>
                    {isIssuer && <td>{s.open ? <Badge tone="ok">Đang mở</Badge> : <Badge>Đã đóng</Badge>}</td>}
                    <td className="text-right">
                      {isIssuer ? (
                        s.open && (
                          <button
                            className="btn btn-danger btn-sm"
                            disabled={busy === `close-${s.asset_id}`}
                            onClick={() => void close(s)}
                          >
                            Đóng bán
                          </button>
                        )
                      ) : (
                        <form className="flex justify-end gap-2" onSubmit={(e) => onBuy(s, e)}>
                          <input
                            className="input w-24"
                            name="amount"
                            value={qtyVal}
                            onChange={(e) => setBuyQty((prev) => ({ ...prev, [s.asset_id]: e.target.value }))}
                            required
                            disabled={isPaused}
                            inputMode="decimal"
                            placeholder="Số cổ phần"
                            aria-label="Số cổ phần mua"
                          />
                          <button
                            className="btn btn-sm h-9"
                            type="submit"
                            disabled={busy === `buy-${s.asset_id}` || !!s.seller_frozen || isPaused}
                            title={isPaused ? "Tài sản đang tạm dừng giao dịch" : undefined}
                          >
                            {busy === `buy-${s.asset_id}` ? "…" : isPaused ? "Tạm dừng" : "Mua ngay"}
                          </button>
                        </form>
                      )}
                    </td>
                  </tr>
                  {!isIssuer && qtyVal.trim() !== "" && (
                    <tr className="bg-[#FAF8F4]/70">
                      <td colSpan={4} className="pt-0 pb-3">
                        <PurchaseCalculator
                          amountInput={qtyVal}
                          pricePerTokenRaw={s.price_per_token}
                          symbol={s.symbol}
                          availableRaw={s.inventory}
                          usdcBalanceRaw={usdcRaw}
                          totalSupplyRaw={s.total_supply}
                          foreignCapBps={s.foreign_cap_bps}
                          foreignHeldRaw={s.foreign_held}
                          isForeignBuyer={kyc.data?.foreign}
                          lockupSeconds={s.lockup_seconds}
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
  );

  if (!isIssuer)
    return (
      <>
        <PageHeader title="Mở bán lần đầu" subtitle="Mua cổ phần bất động sản trực tiếp từ Đơn vị phát hành bằng USD." />
        {table}
        {ack.modal}
        {otp.modal}
      </>
    );

  return (
    <>
      <PageHeader
        title="Mở bán lần đầu"
        subtitle="Tạo đợt mở bán cho dự án: nhà đầu tư thanh toán bằng USD và nhận cổ phần trực tiếp từ tài khoản phát hành."
        actions={<ExportCsvButton path="/export/sales.csv" filename="sales.csv" onError={(m) => notify(m, "err")} />}
      />
      <div className="grid items-start gap-5 lg:grid-cols-3">
        {table}
        <Card title="Tạo đợt mở bán">
          <form className="grid gap-3" onSubmit={onOpen}>
            <Field label="Bất động sản">
              <select className="input" name="asset_id" required defaultValue="">
                <option value="" disabled>
                  Chọn bất động sản
                </option>
                {(holdings.data ?? []).map((a) => {
                  // One running sale per asset: close it before opening a new one.
                  const running = (sales.data ?? []).some((s) => s.asset_id === a.id && s.open);
                  return (
                    <option key={a.id} value={a.id} disabled={running}>
                      {a.title} · hiện có {tokens(a.balance)}
                      {running ? " · đang mở bán" : ""}
                    </option>
                  );
                })}
              </select>
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Số lượng cổ phần">
                <input className="input" name="amount" required inputMode="decimal" placeholder="1000" />
              </Field>
              <Field label="Đơn giá (USD)">
                <input className="input" name="price" required inputMode="decimal" placeholder="50" />
              </Field>
            </div>
            <button className="btn" type="submit" disabled={busy === "open"}>
              {busy === "open" ? "Đang mở bán…" : "Mở bán"}
            </button>
          </form>
        </Card>
      </div>
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["issuer", "investor"]}>
      <SalePage />
    </AppShell>
  );
}
