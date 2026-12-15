"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { AlertTriangle, CheckCircle2, RefreshCcw, ShieldAlert } from "lucide-react";
import { useShell } from "@/components/AppShell";
import { Button, Field, Tag } from "@/components/ds/primitives";
import { Notice } from "@/components/ds/workflow";
import { useLanguage } from "@/context/LanguageContext";
import { api, type AssetRules, type OrderItem, type OrderbookSnapshot, type PublicAssetItem } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { TOKEN_DECIMALS, USDC_DECIMALS, formatUnitsSafe, pct, shortAddr, tokens, usdc } from "./orderbookFmt";
import { approveForSettlement, readAllowance, readChainNowSeconds } from "./allowance";
import { MyOrdersTable } from "./MyOrdersTable";
import { levelTotalRaw, quoteOrder, tryParseRaw } from "./orderStates";
import { signTypedData } from "@/lib/wallet";

type ExpiryOption = "24h" | "7d" | "30d";
const EXPIRY_SECONDS: Record<ExpiryOption, number> = {
  "24h": 24 * 3600,
  "7d": 7 * 86400,
  "30d": 30 * 86400,
};

export function OrderBookTab({ initialAssetId }: { initialAssetId?: number | null }) {
  const { user } = useAuth();
  const { config, notify, fail, usdcRaw, refreshUsdc } = useShell();
  const { t } = useLanguage();

  const [assets, setAssets] = useState<PublicAssetItem[]>([]);
  const [assetsLoaded, setAssetsLoaded] = useState(false);
  const [selectedAssetId, setSelectedAssetId] = useState<number | null>(initialAssetId ?? null);

  const [book, setBook] = useState<OrderbookSnapshot | null>(null);
  const [bookLoading, setBookLoading] = useState(false);
  const [rules, setRules] = useState<AssetRules | null>(null);
  const [myOrders, setMyOrders] = useState<OrderItem[]>([]);
  const [ordersLoading, setOrdersLoading] = useState(false);
  const [wallets, setWallets] = useState<{ address: string; label: string }[]>([]);
  const [selectedWallet, setSelectedWallet] = useState<string>("");
  const [tokenBal, setTokenBal] = useState<{ balance: string; transferable: string } | null>(null);

  const [side, setSide] = useState<"buy" | "sell">("buy");
  const [amountInput, setAmountInput] = useState("");
  const [priceInput, setPriceInput] = useState("");
  const [expiryChoice, setExpiryChoice] = useState<ExpiryOption>("7d");

  const [allowance, setAllowance] = useState<bigint | null>(null);
  const [approving, setApproving] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const settlementAddress = config?.contracts?.OrderSettlement ?? null;
  const usdcAddress = config?.contracts?.MockUSDC ?? null;
  const chainId = config?.chain_id ?? null;
  const rpcUrl = config?.rpc_url;

  const makerAddress = selectedWallet || user?.address || "";

  // Load tradable assets (trading status only) and approved wallets.
  useEffect(() => {
    let cancelled = false;
    async function loadBase() {
      try {
        const [tradingList, linkedRes] = await Promise.all([
          api.publicAssets("trading").catch(() => []),
          api.myLinkedWallets().catch(() => null),
        ]);
        if (cancelled) return;

        let list = tradingList;
        if (initialAssetId && !list.some((a) => a.id === initialAssetId)) {
          try {
            const ov = await api.assetOverview(initialAssetId);
            if (!cancelled && ov.token_address && ov.header.display_status === "trading") {
              list = [
                {
                  id: ov.id,
                  symbol: ov.symbol,
                  title: ov.header.title,
                  subtype: ov.header.subtype,
                  location: ov.header.address,
                  province: ov.header.province,
                  area_m2: ov.header.area_m2,
                  price_raw: ov.action.price_raw,
                  expected_yield_bps: ov.investment.expected_yield_bps,
                  soft_cap_tokens: ov.action.soft_cap_tokens,
                  hard_cap_tokens: ov.action.hard_cap_tokens,
                  sold_tokens: ov.action.sold_tokens,
                  progress_pct: ov.action.progress_pct,
                  display_status: ov.header.display_status,
                  foreign_only: ov.foreign_only,
                  closes_at: ov.action.closes_at,
                  cover_photo: ov.header.photos[0] ?? null,
                },
                ...list,
              ];
            }
          } catch {
            /* ignore inaccessible asset id */
          }
        }

        setAssets(list);
        setAssetsLoaded(true);
        setSelectedAssetId((prev) => {
          if (prev && list.some((a) => a.id === prev)) return prev;
          if (initialAssetId && list.some((a) => a.id === initialAssetId)) return initialAssetId;
          return list[0]?.id ?? null;
        });

        const approvedWallets: { address: string; label: string }[] = [];
        const seen = new Set<string>();
        const primary = linkedRes?.primary_address || user?.address;
        if (primary) {
          seen.add(primary.toLowerCase());
          approvedWallets.push({ address: primary, label: user?.display_name || shortAddr(primary) });
        }
        for (const w of linkedRes?.wallets ?? []) {
          if (w.status === "approved" && !seen.has(w.address.toLowerCase())) {
            seen.add(w.address.toLowerCase());
            approvedWallets.push({ address: w.address, label: w.label || shortAddr(w.address) });
          }
        }
        setWallets(approvedWallets);
        setSelectedWallet((prev) => prev || approvedWallets[0]?.address || "");
      } catch (err) {
        if (!cancelled) {
          setAssetsLoaded(true);
          fail(err);
        }
      }
    }
    void loadBase();
    return () => {
      cancelled = true;
    };
  }, [initialAssetId, user?.address, user?.display_name, fail]);

  const loadOrders = useCallback(async () => {
    setOrdersLoading(true);
    try {
      const res = await api.myOrders();
      setMyOrders(res.items ?? []);
    } catch (err) {
      fail(err);
    } finally {
      setOrdersLoading(false);
    }
  }, [fail]);

  const loadAssetMarket = useCallback(
    async (assetId: number, walletAddr: string) => {
      setBookLoading(true);
      try {
        const [snap, ruleData, balData] = await Promise.all([
          api.orderbook(assetId, 50),
          api.rules(assetId).catch(() => null),
          walletAddr ? api.balance(assetId, walletAddr).catch(() => null) : Promise.resolve(null),
        ]);
        setBook(snap);
        setRules(ruleData);
        setTokenBal(balData ? { balance: balData.balance, transferable: balData.transferable } : null);
      } catch (err) {
        fail(err);
      } finally {
        setBookLoading(false);
      }
    },
    [fail],
  );

  const reloadAll = useCallback(async () => {
    await Promise.all([
      selectedAssetId != null ? loadAssetMarket(selectedAssetId, makerAddress) : Promise.resolve(),
      loadOrders(),
      refreshUsdc().catch(() => undefined),
    ]);
  }, [selectedAssetId, makerAddress, loadAssetMarket, loadOrders, refreshUsdc]);

  useEffect(() => {
    void loadOrders();
  }, [loadOrders]);

  useEffect(() => {
    if (selectedAssetId == null) {
      setBook(null);
      setRules(null);
      setTokenBal(null);
      return;
    }
    void loadAssetMarket(selectedAssetId, makerAddress);
  }, [selectedAssetId, makerAddress, loadAssetMarket]);

  const selectedAsset = useMemo(
    () => assets.find((a) => a.id === selectedAssetId) ?? null,
    [assets, selectedAssetId],
  );

  const foreignOnly = Boolean(rules?.foreign_only ?? selectedAsset?.foreign_only);
  const feeBps = book?.fee_bps ?? 50;
  const taxBps = book?.tax_bps ?? 10;

  const amountRaw = useMemo(() => tryParseRaw(amountInput, TOKEN_DECIMALS), [amountInput]);
  const priceRaw = useMemo(() => tryParseRaw(priceInput, USDC_DECIMALS), [priceInput]);

  const quote = useMemo(() => {
    if (!amountRaw || !priceRaw) return null;
    return quoteOrder(amountRaw, priceRaw, feeBps, taxBps);
  }, [amountRaw, priceRaw, feeBps, taxBps]);

  const priceBand = book?.price_band ?? null;
  const outOfBand = useMemo(() => {
    if (!priceRaw || !priceBand?.min_price_raw || !priceBand?.max_price_raw) return false;
    return priceRaw < BigInt(priceBand.min_price_raw) || priceRaw > BigInt(priceBand.max_price_raw);
  }, [priceRaw, priceBand]);

  // Read ERC-20 allowance for OrderSettlement (mUSDC for buy, AssetToken for sell).
  const allowanceToken = side === "buy" ? usdcAddress : (book?.token_address ?? null);
  const requiredAllowance = side === "buy" ? (quote?.costRaw ?? BigInt(0)) : (amountRaw ?? BigInt(0));

  const refreshAllowance = useCallback(async () => {
    if (!allowanceToken || !makerAddress || !settlementAddress) {
      setAllowance(null);
      return;
    }
    try {
      const val = await readAllowance({
        tokenAddress: allowanceToken,
        owner: makerAddress,
        spender: settlementAddress,
        rpcUrl,
      });
      setAllowance(val);
    } catch {
      setAllowance(null);
    }
  }, [allowanceToken, makerAddress, settlementAddress, rpcUrl]);

  useEffect(() => {
    void refreshAllowance();
  }, [refreshAllowance]);

  const needsApproval = Boolean(
    allowance !== null &&
      requiredAllowance > BigInt(0) &&
      allowance < requiredAllowance &&
      allowanceToken &&
      settlementAddress &&
      chainId != null,
  );

  const maxBidTotal = useMemo(() => {
    if (!book?.bids.length) return BigInt(1);
    return book.bids.reduce((mx, lv) => {
      const val = BigInt(lv.total_remaining_raw || "0");
      return val > mx ? val : mx;
    }, BigInt(1));
  }, [book]);

  const maxAskTotal = useMemo(() => {
    if (!book?.asks.length) return BigInt(1);
    return book.asks.reduce((mx, lv) => {
      const val = BigInt(lv.total_remaining_raw || "0");
      return val > mx ? val : mx;
    }, BigInt(1));
  }, [book]);

  function fillFromLevel(rawPrice: string) {
    setPriceInput(formatUnitsSafe(rawPrice, USDC_DECIMALS));
  }

  async function handleApprove() {
    if (!allowanceToken || !settlementAddress || !makerAddress || chainId == null || requiredAllowance <= BigInt(0)) {
      return;
    }
    const label = side === "buy" ? "mUSDC" : (book?.symbol ?? selectedAsset?.symbol ?? "Token");
    setApproving(true);
    try {
      await approveForSettlement({
        tokenAddress: allowanceToken,
        owner: makerAddress,
        spender: settlementAddress,
        amount: requiredAllowance,
        chainId,
        rpcUrl,
      });
      notify(t("trading.form.approvedOk").replace("{asset}", label));
      await refreshAllowance();
    } catch (err) {
      fail(err);
    } finally {
      setApproving(false);
    }
  }

  async function handleSubmitOrder(e: FormEvent) {
    e.preventDefault();
    if (selectedAssetId == null || !amountRaw || !priceRaw || !quote || quote.costRaw <= BigInt(0)) return;
    setSubmitting(true);
    try {
      let expiry: number | undefined;
      if (expiryChoice !== "7d") {
        const now = await readChainNowSeconds(rpcUrl);
        expiry = now + EXPIRY_SECONDS[expiryChoice];
      }
      const td = await api.orderTypedData(selectedAssetId, {
        side,
        amount: amountRaw.toString(),
        price: priceRaw.toString(),
        ...(expiry != null ? { expiry } : {}),
        ...(makerAddress ? { wallet: makerAddress } : {}),
      });
      const signature = await signTypedData(td.signer, td.typed_data);
      const res = await api.submitOrder({
        order: td.order,
        signature,
        asset_id: selectedAssetId,
      });

      const settledCount = res.fills.filter((f) => f.status === "settled").length;
      const revertedCount = res.fills.filter((f) => f.status === "reverted").length;
      if (settledCount > 0) {
        notify(
          t("trading.form.submittedMatched")
            .replace("{id}", String(res.order.id))
            .replace("{count}", String(settledCount)),
        );
      } else if (revertedCount > 0 || res.order.error_code) {
        notify(t("trading.form.submittedReverted").replace("{id}", String(res.order.id)), "err");
      } else {
        notify(t("trading.form.submittedOpen").replace("{id}", String(res.order.id)));
      }
      setAmountInput("");
      await Promise.all([reloadAll(), refreshAllowance()]);
    } catch (err) {
      fail(err);
    } finally {
      setSubmitting(false);
    }
  }

  if (assetsLoaded && assets.length === 0) {
    return (
      <div className="ds-stack">
        <section className="ds-panel">
          <div className="ds-empty">
            <strong>{t("trading.noTradingAssets")}</strong>
            <p className="ds-muted text-sm">{t("trading.noTradingAssetsHint")}</p>
          </div>
        </section>
        <MyOrdersTable orders={myOrders} selectedAssetId={null} loading={ordersLoading} onChanged={reloadAll} />
      </div>
    );
  }

  const bestBid = book?.bids[0] ? usdc(book.bids[0].price_raw, false) : "—";
  const bestAsk = book?.asks[0] ? usdc(book.asks[0].price_raw, false) : "—";
  const allowanceLabel = side === "buy" ? "mUSDC" : (book?.symbol ?? selectedAsset?.symbol ?? "Token");

  return (
    <div className="ds-stack" style={{ gap: 20 }}>
      {/* Top Asset Selector + Market Status Strip */}
      <section className="ds-panel" aria-label={t("trading.assetLabel")}>
        <div className="ds-panel-body ds-stack">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div className="min-w-[260px] flex-1 max-w-md">
              <Field id="trading-asset-select" label={t("trading.assetLabel")}>
                <select
                  id="trading-asset-select"
                  className="ds-input"
                  value={selectedAssetId ?? ""}
                  onChange={(e) => setSelectedAssetId(Number(e.target.value))}
                >
                  {assets.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.symbol} — {a.title}
                    </option>
                  ))}
                </select>
              </Field>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {foreignOnly && <Tag tone="legal">{t("trading.nq05Badge")}</Tag>}
              {book?.halted && <Tag tone="bad">{t("trading.haltedBadge")}</Tag>}
              {selectedAssetId != null && (
                <Link href={`/dashboard/assets/${selectedAssetId}`} className="ds-btn ds-btn-secondary ds-btn-sm">
                  {t("trading.viewAsset")}
                </Link>
              )}
              <Button
                variant="secondary"
                size="sm"
                disabled={bookLoading}
                onClick={() => void Promise.all([reloadAll(), refreshAllowance()])}
              >
                <RefreshCcw className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                {t("trading.refresh")}
              </Button>
            </div>
          </div>

          <dl className="ds-figures">
            <div>
              <dt>{t("trading.fig.lastTrade")}</dt>
              <dd className="num">
                {book?.last_trade ? (
                  <>
                    {usdc(book.last_trade.price_raw, false)}
                    <small>mUSDC</small>
                  </>
                ) : (
                  <span className="text-base font-normal text-[var(--ds-ink-3)]">{t("trading.fig.noTradeYet")}</span>
                )}
              </dd>
            </div>
            <div>
              <dt>{t("trading.fig.priceBand")}</dt>
              <dd className="num" style={{ fontSize: 18 }}>
                {priceBand?.min_price_raw && priceBand?.max_price_raw ? (
                  <>
                    {usdc(priceBand.min_price_raw, false)} – {usdc(priceBand.max_price_raw, false)}
                    <small>mUSDC</small>
                  </>
                ) : (
                  <span className="text-base font-normal text-[var(--ds-ink-3)]">{t("trading.fig.bandSkipped")}</span>
                )}
              </dd>
              {priceBand?.reference_price_raw && (
                <span className="ds-faint text-xs">
                  {t("trading.fig.bandDetail")
                    .replace("{pct}", String(priceBand.band_pct))
                    .replace("{ref}", usdc(priceBand.reference_price_raw))}
                </span>
              )}
            </div>
            <div>
              <dt>{t("trading.fig.bestBidAsk")}</dt>
              <dd className="num" style={{ fontSize: 18 }}>
                <span className="text-[var(--ds-jade)]">{bestBid}</span>
                <span className="mx-1.5 text-[var(--ds-ink-3)]">/</span>
                <span className="text-[var(--ds-red)]">{bestAsk}</span>
                <small>mUSDC</small>
              </dd>
            </div>
            <div>
              <dt>{t("trading.fig.feeTax")}</dt>
              <dd className="num" style={{ fontSize: 18 }}>
                {pct(feeBps)} / {pct(taxBps)}
              </dd>
              <span className="ds-faint text-xs">
                {t("trading.fig.feeTaxDetail").replace("{fee}", pct(feeBps)).replace("{tax}", pct(taxBps))}
              </span>
            </div>
          </dl>

          {book?.halted && (
            <div className="ds-err-box flex items-start gap-2" role="alert">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
              <div>
                <strong>{t("trading.haltedBadge")}</strong>
                {book.halt_reason && <p className="mt-0.5 text-xs">{book.halt_reason}</p>}
              </div>
            </div>
          )}

          {foreignOnly && <Notice tone="legal">{t("trading.nq05Notice")}</Notice>}
        </div>
      </section>

      {/* Main Split: 2-Column Order Book + Sticky Order Ticket */}
      <div className="ds-split">
        {/* Left: Bids / Asks Order Book */}
        <section className="ds-panel" aria-labelledby="sec-orderbook">
          <div className="ds-panel-head">
            <h2 id="sec-orderbook">{t("trading.book.title")}</h2>
            <span className="ds-faint text-xs">{t("trading.book.clickPriceHint")}</span>
          </div>
          <div className="grid divide-y divide-[var(--ds-line)] md:grid-cols-2 md:divide-x md:divide-y-0">
            {/* Bids (Buy) */}
            <div>
              <div className="flex items-center justify-between border-b border-[var(--ds-line)] bg-[var(--ds-sunken)] px-4 py-2 text-xs font-semibold text-[var(--ds-jade)]">
                <span>{t("trading.book.bids")}</span>
                <span className="num">{book?.bids.length ?? 0}</span>
              </div>
              {!book && bookLoading ? (
                <div className="ds-empty">{t("trading.syncing")}</div>
              ) : !book || book.bids.length === 0 ? (
                <div className="ds-empty text-sm">{t("trading.book.emptyBids")}</div>
              ) : (
                <table className="ds-table">
                  <thead>
                    <tr>
                      <th>{t("trading.book.price")}</th>
                      <th className="r">{t("trading.book.volume")}</th>
                      <th className="r">{t("trading.book.total")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {book.bids.map((lv) => {
                      const depthPct = Number((BigInt(lv.total_remaining_raw) * BigInt(100)) / maxBidTotal);
                      const rowTotal = levelTotalRaw(lv.total_remaining_raw, lv.price_raw);
                      return (
                        <tr key={`bid-${lv.price_raw}`} className="relative">
                          <td>
                            <div className="relative flex items-center gap-2">
                              <span
                                aria-hidden="true"
                                className="pointer-events-none absolute inset-y-0 left-0 rounded-[2px] bg-[var(--ds-jade-soft)] opacity-75"
                                style={{ width: `${Math.max(4, Math.min(100, depthPct))}%` }}
                              />
                              <button
                                type="button"
                                onClick={() => fillFromLevel(lv.price_raw)}
                                className="relative z-10 cursor-pointer font-semibold text-[var(--ds-jade)] underline-offset-2 hover:underline num"
                              >
                                {usdc(lv.price_raw, false)}
                              </button>
                            </div>
                          </td>
                          <td className="r num">{tokens(lv.total_remaining_raw)}</td>
                          <td className="r num ds-muted">{usdc(rowTotal, false)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>

            {/* Asks (Sell) */}
            <div>
              <div className="flex items-center justify-between border-b border-[var(--ds-line)] bg-[var(--ds-sunken)] px-4 py-2 text-xs font-semibold text-[var(--ds-red)]">
                <span>{t("trading.book.asks")}</span>
                <span className="num">{book?.asks.length ?? 0}</span>
              </div>
              {!book && bookLoading ? (
                <div className="ds-empty">{t("trading.syncing")}</div>
              ) : !book || book.asks.length === 0 ? (
                <div className="ds-empty text-sm">{t("trading.book.emptyAsks")}</div>
              ) : (
                <table className="ds-table">
                  <thead>
                    <tr>
                      <th>{t("trading.book.price")}</th>
                      <th className="r">{t("trading.book.volume")}</th>
                      <th className="r">{t("trading.book.total")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {book.asks.map((lv) => {
                      const depthPct = Number((BigInt(lv.total_remaining_raw) * BigInt(100)) / maxAskTotal);
                      const rowTotal = levelTotalRaw(lv.total_remaining_raw, lv.price_raw);
                      return (
                        <tr key={`ask-${lv.price_raw}`} className="relative">
                          <td>
                            <div className="relative flex items-center gap-2">
                              <span
                                aria-hidden="true"
                                className="pointer-events-none absolute inset-y-0 left-0 rounded-[2px] bg-[var(--ds-red-soft)] opacity-75"
                                style={{ width: `${Math.max(4, Math.min(100, depthPct))}%` }}
                              />
                              <button
                                type="button"
                                onClick={() => fillFromLevel(lv.price_raw)}
                                className="relative z-10 cursor-pointer font-semibold text-[var(--ds-red)] underline-offset-2 hover:underline num"
                              >
                                {usdc(lv.price_raw, false)}
                              </button>
                            </div>
                          </td>
                          <td className="r num">{tokens(lv.total_remaining_raw)}</td>
                          <td className="r num ds-muted">{usdc(rowTotal, false)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        </section>

        {/* Right: Sticky EIP-712 Limit Order Ticket */}
        <aside className="ds-panel ds-sticky" aria-labelledby="sec-order-ticket">
          <div className="ds-panel-head">
            <h2 id="sec-order-ticket">{t("trading.form.title")}</h2>
          </div>
          <form className="ds-panel-body ds-stack" onSubmit={handleSubmitOrder}>
            {/* Segmented Buy / Sell */}
            <div role="group" aria-label={t("trading.form.sideLabel")} className="grid grid-cols-2 gap-1 rounded-[var(--ds-r-control)] border border-[var(--ds-line)] bg-[var(--ds-paper)] p-1">
              <button
                type="button"
                aria-pressed={side === "buy"}
                onClick={() => setSide("buy")}
                className={`h-9 rounded-[4px] text-sm font-semibold transition-colors ${
                  side === "buy"
                    ? "bg-[var(--ds-jade)] text-white"
                    : "bg-transparent text-[var(--ds-ink-2)] hover:text-[var(--ds-ink)]"
                }`}
              >
                {t("trading.form.buy")}
              </button>
              <button
                type="button"
                aria-pressed={side === "sell"}
                onClick={() => setSide("sell")}
                className={`h-9 rounded-[4px] text-sm font-semibold transition-colors ${
                  side === "sell"
                    ? "bg-[var(--ds-red)] text-white"
                    : "bg-transparent text-[var(--ds-ink-2)] hover:text-[var(--ds-ink)]"
                }`}
              >
                {t("trading.form.sell")}
              </button>
            </div>

            {wallets.length > 1 && (
              <Field id="order-wallet" label={t("trading.form.wallet")}>
                <select
                  id="order-wallet"
                  className="ds-input"
                  value={makerAddress}
                  onChange={(e) => setSelectedWallet(e.target.value)}
                >
                  {wallets.map((w) => (
                    <option key={w.address} value={w.address}>
                      {w.label} ({shortAddr(w.address)})
                    </option>
                  ))}
                </select>
              </Field>
            )}

            <Field
              id="order-amount"
              label={t("trading.form.amount")}
              hint={
                side === "sell" && tokenBal
                  ? `${t("trading.form.available")}: ${tokens(tokenBal.transferable)} ${selectedAsset?.symbol ?? ""}`
                  : side === "buy" && usdcRaw != null
                    ? `${t("trading.form.available")}: ${usdc(usdcRaw)}`
                    : undefined
              }
            >
              <div className="ds-affix">
                <input
                  id="order-amount"
                  name="amount"
                  className="ds-input num"
                  inputMode="decimal"
                  autoComplete="off"
                  placeholder="10"
                  value={amountInput}
                  onChange={(e) => setAmountInput(e.target.value)}
                  required
                />
                <span>{selectedAsset?.symbol ?? "TOKEN"}</span>
              </div>
            </Field>

            <Field id="order-price" label={t("trading.form.price")}>
              <div className="ds-affix">
                <input
                  id="order-price"
                  name="price"
                  className="ds-input num"
                  inputMode="decimal"
                  autoComplete="off"
                  placeholder="50"
                  aria-invalid={outOfBand ? "true" : undefined}
                  value={priceInput}
                  onChange={(e) => setPriceInput(e.target.value)}
                  required
                />
                <span>mUSDC</span>
              </div>
            </Field>

            {priceBand?.oracle_error === "oracle_flagged" && (
              <div className="ds-err-box text-xs" role="alert">
                {t("trading.form.oracleFlagged")}
              </div>
            )}
            {priceBand?.oracle_error === "oracle_expired" && (
              <div className="ds-err-box text-xs" role="alert">
                {t("trading.form.oracleExpired")}
              </div>
            )}
            {outOfBand && priceBand?.min_price_raw && priceBand?.max_price_raw && (
              <div className="ds-err-box flex items-start gap-2 text-xs" role="alert">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                <span>
                  {t("trading.form.outOfBand")
                    .replace("{price}", `${priceInput} mUSDC`)
                    .replace("{min}", usdc(priceBand.min_price_raw))
                    .replace("{max}", usdc(priceBand.max_price_raw))}
                </span>
              </div>
            )}

            <Field id="order-expiry" label={t("trading.form.expiry")}>
              <select
                id="order-expiry"
                className="ds-input"
                value={expiryChoice}
                onChange={(e) => setExpiryChoice(e.target.value as ExpiryOption)}
              >
                <option value="24h">{t("trading.form.expiry24h")}</option>
                <option value="7d">{t("trading.form.expiry7d")}</option>
                <option value="30d">{t("trading.form.expiry30d")}</option>
              </select>
            </Field>

            {/* Estimated Fees & Tax Breakdown */}
            <div className="ds-sunken ds-stack text-xs" style={{ gap: 8 }}>
              <div className="flex items-center justify-between">
                <span className="ds-muted">{t("trading.form.subtotal")}</span>
                <span className="num font-semibold">{quote ? usdc(quote.costRaw.toString()) : "—"}</span>
              </div>
              <div className="flex items-center justify-between">
                <span className="ds-muted">{t("trading.form.platformFee").replace("{pct}", pct(feeBps))}</span>
                <span className="num">
                  {quote ? usdc(quote.feeRaw.toString()) : "—"}
                  {side === "buy" && (
                    <span className="ml-1 ds-faint">({t("trading.form.platformFeeSellerNote")})</span>
                  )}
                </span>
              </div>
              {side === "sell" && (
                <div className="flex items-center justify-between">
                  <span className="ds-muted">{t("trading.form.tncnTax").replace("{pct}", pct(taxBps))}</span>
                  <span className="num">{quote ? usdc(quote.taxRaw.toString()) : "—"}</span>
                </div>
              )}
              <div className="flex items-center justify-between border-t border-[var(--ds-line)] pt-2 text-sm font-semibold">
                <span>{side === "buy" ? t("trading.form.netPay") : t("trading.form.netReceive")}</span>
                <span className="num text-[var(--ds-ink)]">
                  {quote
                    ? usdc(side === "buy" ? quote.costRaw.toString() : quote.sellerProceedsRaw.toString())
                    : "—"}
                </span>
              </div>
            </div>

            {/* ERC-20 Approval Step for OrderSettlement when allowance is insufficient */}
            {needsApproval && (
              <div className="ds-sunken ds-stack border border-[var(--ds-amber)]" style={{ gap: 10 }}>
                <strong className="text-xs text-[var(--ds-amber)]">{t("trading.form.approveTitle")}</strong>
                <p className="ds-muted text-xs">
                  {t("trading.form.approveDesc")
                    .replace(
                      "{current}",
                      side === "buy"
                        ? usdc((allowance ?? BigInt(0)).toString())
                        : `${tokens((allowance ?? BigInt(0)).toString())} ${allowanceLabel}`,
                    )
                    .replace(
                      "{needed}",
                      side === "buy"
                        ? usdc(requiredAllowance.toString())
                        : `${tokens(requiredAllowance.toString())} ${allowanceLabel}`,
                    )}
                </p>
                <Button
                  variant="secondary"
                  block
                  disabled={approving}
                  onClick={() => void handleApprove()}
                >
                  {approving
                    ? t("trading.form.approving")
                    : t("trading.form.approveBtn").replace("{asset}", allowanceLabel)}
                </Button>
              </div>
            )}

            <Button
              type="submit"
              variant="primary"
              block
              disabled={
                submitting ||
                approving ||
                selectedAssetId == null ||
                Boolean(book?.halted) ||
                !amountRaw ||
                !priceRaw ||
                !quote ||
                quote.costRaw <= BigInt(0) ||
                outOfBand ||
                Boolean(priceBand?.oracle_error) ||
                needsApproval
              }
            >
              <CheckCircle2 className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
              {submitting ? t("trading.form.submitting") : t("trading.form.submit")}
            </Button>

            <p className="ds-faint text-xs">{t("trading.form.signHint")}</p>
          </form>
        </aside>
      </div>

      {/* Bottom: My Orders */}
      <MyOrdersTable
        orders={myOrders}
        selectedAssetId={selectedAssetId}
        loading={ordersLoading}
        onChanged={reloadAll}
      />
    </div>
  );
}
