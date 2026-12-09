"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { Landmark, ShieldAlert } from "lucide-react";
import { Tag } from "@/components/ds/primitives";
import { useLanguage } from "@/context/LanguageContext";
import { api, type OrderbookSnapshot } from "@/lib/api";
import { tokens, usdc } from "@/lib/format";
import { levelTotalRaw } from "./orderStates";

export function CompactOrderBookPanel({
  assetId,
  symbol,
  tokenAddress,
  foreignOnly,
  displayStatus,
  canTrade,
  activeEscrowListings,
}: {
  assetId: number;
  symbol: string;
  tokenAddress: string | null;
  foreignOnly: boolean;
  displayStatus: string;
  canTrade: boolean;
  activeEscrowListings: number;
}) {
  const { t } = useLanguage();
  const [book, setBook] = useState<OrderbookSnapshot | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!tokenAddress) return;
    let cancelled = false;
    setLoading(true);
    void api
      .orderbook(assetId, 5)
      .then((snap) => {
        if (!cancelled) setBook(snap);
      })
      .catch(() => {
        if (!cancelled) setBook(null);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [assetId, tokenAddress]);

  const topBids = useMemo(() => (book?.bids ?? []).slice(0, 5), [book]);
  const topAsks = useMemo(() => (book?.asks ?? []).slice(0, 5), [book]);

  const maxBid = useMemo(
    () => topBids.reduce((mx, lv) => (BigInt(lv.total_remaining_raw) > mx ? BigInt(lv.total_remaining_raw) : mx), BigInt(1)),
    [topBids],
  );
  const maxAsk = useMemo(
    () => topAsks.reduce((mx, lv) => (BigInt(lv.total_remaining_raw) > mx ? BigInt(lv.total_remaining_raw) : mx), BigInt(1)),
    [topAsks],
  );

  const isTrading = displayStatus === "trading";

  return (
    <section className="ds-panel" aria-labelledby="sec-market">
      <div className="ds-panel-head flex-wrap">
        <div className="flex flex-wrap items-center gap-2">
          <h2 id="sec-market" className="inline-flex items-center gap-2">
            <Landmark className="h-4 w-4 text-[var(--ds-blue)]" strokeWidth={1.75} aria-hidden="true" />
            {t("asset.market.title")}
          </h2>
          {foreignOnly && <Tag tone="legal">NQ05</Tag>}
          {book?.halted && <Tag tone="bad">{t("trading.haltedBadge")}</Tag>}
        </div>

        <div className="flex items-center gap-2">
          {canTrade && tokenAddress && isTrading && (
            <Link href={`/dashboard/trading?asset=${assetId}`} className="ds-btn ds-btn-primary ds-btn-sm">
              {t("asset.market.placeOrder")}
            </Link>
          )}
        </div>
      </div>

      <div className="ds-panel-body ds-stack">
        {!tokenAddress ? (
          <p className="ds-faint text-sm">{t("asset.market.notTokenized")}</p>
        ) : (
          <>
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
                  {book?.price_band?.min_price_raw && book.price_band.max_price_raw ? (
                    <>
                      {usdc(book.price_band.min_price_raw, false)} – {usdc(book.price_band.max_price_raw, false)}
                      <small>mUSDC</small>
                    </>
                  ) : (
                    <span className="text-base font-normal text-[var(--ds-ink-3)]">{t("trading.fig.bandSkipped")}</span>
                  )}
                </dd>
              </div>
            </dl>

            {book?.halted && (
              <div className="ds-err-box flex items-start gap-2 text-xs" role="alert">
                <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                <span>
                  <strong>{t("trading.haltedBadge")}</strong>
                  {book.halt_reason ? ` — ${book.halt_reason}` : ""}
                </span>
              </div>
            )}

            <div className="text-xs font-medium text-[var(--ds-ink-3)]">
              {t("asset.market.topLevels")} · {symbol}
            </div>

            <div className="grid divide-y divide-[var(--ds-line)] rounded-[var(--ds-r-control)] border border-[var(--ds-line)] md:grid-cols-2 md:divide-x md:divide-y-0">
              <div>
                <div className="border-b border-[var(--ds-line)] bg-[#f7f9fa] px-3 py-1.5 text-xs font-semibold text-[var(--ds-jade)]">
                  {t("trading.book.bids")}
                </div>
                {loading && !book ? (
                  <div className="p-4 text-center text-xs ds-faint">{t("trading.syncing")}</div>
                ) : topBids.length === 0 ? (
                  <div className="p-4 text-center text-xs ds-faint">{t("trading.book.emptyBids")}</div>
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
                      {topBids.map((lv) => {
                        const depthPct = Number((BigInt(lv.total_remaining_raw) * BigInt(100)) / maxBid);
                        return (
                          <tr key={`c-bid-${lv.price_raw}`}>
                            <td>
                              <div className="relative">
                                <span
                                  aria-hidden="true"
                                  className="pointer-events-none absolute inset-y-0 left-0 rounded-[2px] bg-[var(--ds-jade-soft)] opacity-75"
                                  style={{ width: `${Math.max(4, Math.min(100, depthPct))}%` }}
                                />
                                <span className="relative z-10 font-semibold text-[var(--ds-jade)] num">
                                  {usdc(lv.price_raw, false)}
                                </span>
                              </div>
                            </td>
                            <td className="r num">{tokens(lv.total_remaining_raw)}</td>
                            <td className="r num ds-muted">{usdc(levelTotalRaw(lv.total_remaining_raw, lv.price_raw), false)}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                )}
              </div>

              <div>
                <div className="border-b border-[var(--ds-line)] bg-[#f7f9fa] px-3 py-1.5 text-xs font-semibold text-[var(--ds-red)]">
                  {t("trading.book.asks")}
                </div>
                {loading && !book ? (
                  <div className="p-4 text-center text-xs ds-faint">{t("trading.syncing")}</div>
                ) : topAsks.length === 0 ? (
                  <div className="p-4 text-center text-xs ds-faint">{t("trading.book.emptyAsks")}</div>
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
                      {topAsks.map((lv) => {
                        const depthPct = Number((BigInt(lv.total_remaining_raw) * BigInt(100)) / maxAsk);
                        return (
                          <tr key={`c-ask-${lv.price_raw}`}>
                            <td>
                              <div className="relative">
                                <span
                                  aria-hidden="true"
                                  className="pointer-events-none absolute inset-y-0 left-0 rounded-[2px] bg-[var(--ds-red-soft)] opacity-75"
                                  style={{ width: `${Math.max(4, Math.min(100, depthPct))}%` }}
                                />
                                <span className="relative z-10 font-semibold text-[var(--ds-red)] num">
                                  {usdc(lv.price_raw, false)}
                                </span>
                              </div>
                            </td>
                            <td className="r num">{tokens(lv.total_remaining_raw)}</td>
                            <td className="r num ds-muted">{usdc(levelTotalRaw(lv.total_remaining_raw, lv.price_raw), false)}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                )}
              </div>
            </div>

            {canTrade && activeEscrowListings > 0 && (
              <div>
                <Link href="/dashboard/market?tab=escrow" className="ds-btn ds-btn-secondary ds-btn-sm">
                  {t("asset.market.escrowLink")} ({activeEscrowListings})
                </Link>
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
}
