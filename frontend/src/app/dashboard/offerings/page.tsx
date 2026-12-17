"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Tag } from "@/components/ds/primitives";
import { MiniCap, OfferingStateTag, PageHead, musdc, n0 } from "@/components/ds/workflow";
import { useLanguage } from "@/context/LanguageContext";
import { api } from "@/lib/api";
import { isoTime } from "@/lib/format";
import { useData } from "@/lib/useData";

const TABS = [
  { key: "live", states: ["open", "paused"] },
  { key: "soon", states: ["scheduled"] },
  { key: "done", states: ["succeeded", "settled", "failed", "cancelled"] },
] as const;

const H48 = 48 * 3600 * 1000;
const ms = (iso: string | null) => {
  if (!iso) return NaN;
  const norm = /[zZ]$|[+-]\d{2}:\d{2}$/.test(iso) ? iso : `${iso}Z`;
  return new Date(norm).getTime();
};

function OfferingsPage() {
  const { role, fail } = useShell();
  const { t } = useLanguage();
  const list = useData(() => api.offerings(), fail);
  const [tab, setTab] = useState<(typeof TABS)[number]["key"]>("live");
  const all = list.data;

  const figures = useMemo(() => {
    const now = Date.now();
    const rows = all ?? [];
    const live = rows.filter((o) => o.state === "open" || o.state === "paused");
    return {
      live: live.length,
      escrow: live.reduce((s, o) => s + o.sold_tokens * Number(o.price_raw), 0),
      closing: live.filter((o) => {
        const delta = ms(o.closes_at) - now;
        return delta > 0 && delta < H48;
      }).length,
      investors: live.reduce((s, o) => s + o.investor_count, 0),
    };
  }, [all]);

  const rows = (all ?? []).filter((o) =>
    (TABS.find((item) => item.key === tab)!.states as readonly string[]).includes(o.state)
  );

  return (
    <>
      <PageHead
        title={t("trading.offerings.title")}
        sub={role === "investor" ? t("trading.offerings.investorSub") : undefined}
      />
      <dl className="ds-figures" style={{ marginBottom: 24 }}>
        <div>
          <dt>{t("trading.offerings.fig.live")}</dt>
          <dd>
            {all ? n0(figures.live) : "—"}
            <small>{t("trading.offerings.fig.roundsUnit")}</small>
          </dd>
        </div>
        <div>
          <dt>{t("trading.offerings.fig.escrow")}</dt>
          <dd>
            {all ? musdc(figures.escrow) : "—"}
            <small>mUSDC</small>
          </dd>
        </div>
        <div>
          <dt>{t("trading.offerings.fig.investors")}</dt>
          <dd>{all ? n0(figures.investors) : "—"}</dd>
        </div>
        <div>
          <dt>{t("trading.offerings.fig.closing48h")}</dt>
          <dd style={figures.closing ? { color: "var(--ds-amber)" } : undefined}>
            {all ? n0(figures.closing) : "—"}
          </dd>
        </div>
      </dl>
      <section className="ds-panel" aria-label={t("trading.offerings.listAria")}>
        <div className="ds-filter" role="group" aria-label={t("trading.offerings.filterAria")}>
          {TABS.map((item) => (
            <button key={item.key} type="button" aria-pressed={tab === item.key} onClick={() => setTab(item.key)}>
              {t(`trading.offerings.tab.${item.key}`)}
              <span className="num">
                {(all ?? []).filter((o) => (item.states as readonly string[]).includes(o.state)).length}
              </span>
            </button>
          ))}
        </div>
        {all == null ? (
          <p className="ds-empty">{t("trading.offerings.loading")}</p>
        ) : rows.length === 0 ? (
          <p className="ds-empty">{t(`trading.offerings.empty.${tab}`)}</p>
        ) : (
          <table className="ds-table">
            <thead>
              <tr>
                <th>{t("trading.offerings.colAsset")}</th>
                <th>{t("trading.offerings.colStatus")}</th>
                <th className="r">{t("trading.offerings.colPrice")}</th>
                <th>{t("trading.offerings.colProgress")}</th>
                <th className="r">{t("trading.offerings.colInvestors")}</th>
                <th>{tab === "soon" ? t("trading.offerings.colOpensAt") : t("trading.offerings.colClosesAt")}</th>
                <th>
                  <span className="sr-only">{t("trading.offerings.colActionSr")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((o) => {
                const delta = ms(o.closes_at) - Date.now();
                const closing = (o.state === "open" || o.state === "paused") && delta > 0 && delta < H48;
                return (
                  <tr key={o.id}>
                    <td>
                      <Link className="ds-asset-name" href={`/dashboard/offerings/${o.id}`}>
                        {o.title}
                      </Link>
                      <div className="ds-parcel">
                        {o.symbol ?? "—"}
                        {o.foreign_only ? t("trading.offerings.foreignOnlyNote") : ""}
                      </div>
                    </td>
                    <td>
                      <OfferingStateTag state={o.state} />
                    </td>
                    <td className="r num">{musdc(o.price_raw)}</td>
                    <td>
                      <MiniCap o={o} />
                    </td>
                    <td className="r num">{n0(o.investor_count)}</td>
                    <td className="nowrap">
                      {isoTime(tab === "soon" ? o.opens_at : o.closes_at)}
                      {closing && (
                        <>
                          {" "}
                          <Tag tone="action">{t("trading.offerings.closingSoon")}</Tag>
                        </>
                      )}
                    </td>
                    <td className="r">
                      <Link href={`/dashboard/offerings/${o.id}`} className="ds-btn ds-btn-secondary ds-btn-sm">
                        {role === "investor" && o.state === "open"
                          ? t("trading.offerings.viewAndSubscribe")
                          : t("trading.offerings.detailsBtn")}
                      </Link>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["admin", "compliance", "issuer", "investor", "property_manager", "auditor"]}>
      <OfferingsPage />
    </AppShell>
  );
}
