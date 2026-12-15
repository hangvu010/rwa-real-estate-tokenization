"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { Building2, Search } from "lucide-react";
import { AssetStatusBadge } from "@/components/asset/AssetOverviewView";
import { PublicHeader } from "@/components/asset/PublicHeader";
import { Tag } from "@/components/ds/primitives";
import { PageHead, SUBTYPES, musdc, n0 } from "@/components/ds/workflow";
import { useLanguage } from "@/context/LanguageContext";
import { api, type PublicAssetItem } from "@/lib/api";
import { APP_NAME, APP_TAGLINE } from "@/lib/brand";
import { friendlyError, isoTime, pct } from "@/lib/format";

const FILTER_STATUSES = ["all", "offering", "upcoming", "trading", "liquidating"] as const;

export default function PublicAssetsPage() {
  const { t } = useLanguage();
  const [items, setItems] = useState<PublicAssetItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<(typeof FILTER_STATUSES)[number]>("all");
  const [query, setQuery] = useState("");
  const [nq05Only, setNq05Only] = useState(false);
  const [brokenIds, setBrokenIds] = useState<Record<number, boolean>>({});
  const [reloadTick, setReloadTick] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    api
      .publicAssets()
      .then((rows) => {
        if (!cancelled) {
          setItems(rows);
          setError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) setError(friendlyError(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [reloadTick]);

  const counts = useMemo(() => {
    const out: Record<(typeof FILTER_STATUSES)[number] | "nq05", number> = {
      all: items.length,
      offering: 0,
      upcoming: 0,
      trading: 0,
      liquidating: 0,
      nq05: 0,
    };
    for (const item of items) {
      if (item.display_status === "offering") out.offering += 1;
      else if (item.display_status === "upcoming") out.upcoming += 1;
      else if (item.display_status === "trading") out.trading += 1;
      else if (item.display_status === "liquidating") out.liquidating += 1;
      if (item.foreign_only) out.nq05 += 1;
    }
    return out;
  }, [items]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return items.filter((item) => {
      if (statusFilter !== "all" && item.display_status !== statusFilter) return false;
      if (nq05Only && !item.foreign_only) return false;
      if (q) {
        const hay = `${item.title} ${item.symbol} ${item.location} ${item.province}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [items, statusFilter, nq05Only, query]);

  const subtypeLabel = (value: string) => SUBTYPES.find((s) => s.value === value)?.label ?? value;

  return (
    <div className="ds-land">
      <a href="#main" className="ds-skip">
        {t("publicAssets.skipToContent")}
      </a>
      <PublicHeader />

      <main id="main" style={{ paddingTop: 28, paddingBottom: 56 }}>
        <PageHead title={t("publicAssets.title")} sub={t("publicAssets.sub")} />

        <dl className="ds-figures" style={{ marginBottom: 24 }}>
          <div>
            <dt>{t("publicAssets.fig.total")}</dt>
            <dd className="num">{n0(counts.all)}</dd>
          </div>
          <div>
            <dt>{t("publicAssets.fig.offering")}</dt>
            <dd className="num">{n0(counts.offering)}</dd>
          </div>
          <div>
            <dt>{t("publicAssets.fig.nq05")}</dt>
            <dd className="num">{n0(counts.nq05)}</dd>
          </div>
        </dl>

        <section className="ds-panel" aria-label={t("publicAssets.title")}>
          <div className="ds-filter" role="group" aria-label={t("publicAssets.filterAria")}>
            {FILTER_STATUSES.map((st) => (
              <button
                key={st}
                type="button"
                aria-pressed={statusFilter === st}
                onClick={() => setStatusFilter(st)}
              >
                {t(`publicAssets.filter.${st}`)}
                <span className="num">{counts[st] ?? 0}</span>
              </button>
            ))}
          </div>

          <div
            className="ds-row"
            style={{ padding: "12px 16px", borderBottom: "1px solid var(--ds-line)", justifyContent: "space-between" }}
          >
            <div className="relative" style={{ width: 340, maxWidth: "100%" }}>
              <Search
                className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-[var(--ds-ink-3)]"
                strokeWidth={1.75}
                aria-hidden="true"
              />
              <input
                type="search"
                name="q"
                autoComplete="off"
                className="ds-input"
                style={{ paddingLeft: 34, height: 34 }}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={t("publicAssets.search")}
                aria-label={t("publicAssets.search")}
              />
            </div>
            <label className="ds-checkrow cursor-pointer">
              <input
                type="checkbox"
                checked={nq05Only}
                onChange={(e) => setNq05Only(e.target.checked)}
              />
              <span>{t("publicAssets.nq05Only")}</span>
            </label>
          </div>

          {loading ? (
            <p className="ds-empty">{t("publicAssets.loading")}</p>
          ) : error ? (
            <div className="ds-empty">
              <div className="ds-err-box">
                {t("publicAssets.loadError")}: {error}
              </div>
              <button
                type="button"
                className="ds-btn ds-btn-secondary ds-btn-sm"
                onClick={() => setReloadTick((n) => n + 1)}
              >
                {t("publicAssets.retry")}
              </button>
            </div>
          ) : filtered.length === 0 ? (
            <p className="ds-empty">{t("publicAssets.empty")}</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="ds-table">
                <thead>
                  <tr>
                    <th>{t("publicAssets.col.asset")}</th>
                    <th className="r">{t("publicAssets.col.price")}</th>
                    <th className="r">{t("publicAssets.col.yield")}</th>
                    <th>{t("publicAssets.col.funded")}</th>
                    <th>{t("publicAssets.col.status")}</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((item) => {
                    const fill = item.hard_cap_tokens
                      ? Math.min(100, (item.sold_tokens / item.hard_cap_tokens) * 100)
                      : 0;
                    const soft = item.hard_cap_tokens
                      ? Math.min(100, (item.soft_cap_tokens / item.hard_cap_tokens) * 100)
                      : 0;
                    const softReached = item.soft_cap_tokens > 0 && item.sold_tokens >= item.soft_cap_tokens;
                    const showPhoto = Boolean(item.cover_photo && !brokenIds[item.id]);

                    return (
                      <tr key={item.id}>
                        <td>
                          <div className="flex items-start gap-3">
                            <div
                              className="flex h-[52px] w-[72px] shrink-0 items-center justify-center overflow-hidden rounded-[var(--ds-r-control)] border border-[var(--ds-line)] bg-[var(--ds-sunken)]"
                            >
                              {showPhoto ? (
                                // eslint-disable-next-line @next/next/no-img-element
                                <img
                                  src={api.publicAssetMediaUrl(item.id, item.cover_photo!.cid)}
                                  alt={item.title}
                                  width={72}
                                  height={52}
                                  loading="lazy"
                                  className="h-[52px] w-[72px] object-cover"
                                  onError={() => setBrokenIds((prev) => ({ ...prev, [item.id]: true }))}
                                />
                              ) : (
                                <Building2
                                  className="h-5 w-5 text-[var(--ds-ink-3)]"
                                  strokeWidth={1.5}
                                  aria-hidden="true"
                                />
                              )}
                            </div>
                            <div className="min-w-0">
                              <div className="flex flex-wrap items-center gap-2">
                                <Link href={`/assets/${item.id}`} className="ds-asset-name">
                                  {item.title}
                                </Link>
                                <span className="ds-faint num text-xs">{item.symbol}</span>
                              </div>
                              <div className="ds-muted mt-0.5 text-xs">
                                {subtypeLabel(item.subtype)}
                                {item.area_m2 != null ? ` · ${n0(item.area_m2)} m²` : ""}
                              </div>
                              <div className="ds-faint mt-0.5 text-xs">
                                {item.location}
                                {item.province && !item.location.includes(item.province) ? `, ${item.province}` : ""}
                              </div>
                            </div>
                          </div>
                        </td>
                        <td className="r nowrap num">
                          <strong>{musdc(item.price_raw)}</strong>{" "}
                          <span className="ds-faint text-xs">mUSDC</span>
                        </td>
                        <td className="r nowrap num">
                          {item.expected_yield_bps ? pct(item.expected_yield_bps) : "—"}
                        </td>
                        <td className="nowrap">
                          {item.hard_cap_tokens > 0 ? (
                            <div>
                              <div className="ds-minicap" aria-hidden="true">
                                <i className={softReached ? "ok" : ""} style={{ width: `${fill}%` }} />
                                <b style={{ left: `${soft}%` }} />
                              </div>
                              <div className="ds-minicap-label">
                                {item.progress_pct}% ({n0(item.sold_tokens)} / {n0(item.hard_cap_tokens)})
                              </div>
                            </div>
                          ) : (
                            <span className="ds-faint num">{item.progress_pct}%</span>
                          )}
                        </td>
                        <td>
                          <div className="flex flex-wrap items-center gap-1.5">
                            <AssetStatusBadge status={item.display_status} />
                            {item.foreign_only && <Tag tone="legal">{t("asset.nq05Badge")}</Tag>}
                          </div>
                          {item.closes_at && (
                            <div className="ds-faint mt-1 text-xs">
                              {t("asset.action.closesAt")}: {isoTime(item.closes_at)}
                            </div>
                          )}
                        </td>
                        <td className="r nowrap">
                          <Link href={`/assets/${item.id}`} className="ds-btn ds-btn-secondary ds-btn-sm">
                            {t("publicAssets.viewDetail")}
                          </Link>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </main>

      <footer className="ds-land-foot">
        <span>
          {APP_NAME}, {APP_TAGLINE.toLowerCase()}
        </span>
        <Link href="/login" className="ds-link">
          {t("public.nav.login")}
        </Link>
      </footer>
    </div>
  );
}
