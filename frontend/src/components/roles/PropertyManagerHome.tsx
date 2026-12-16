"use client";

import Link from "next/link";
import { useShell } from "@/components/AppShell";
import { Tag } from "@/components/ds/primitives";
import { PageHead, musdc, n0 } from "@/components/ds/workflow";
import { useLanguage } from "@/context/LanguageContext";
import { api } from "@/lib/api";
import { shortAddr, subtypeLabel } from "@/lib/format";
import { useData } from "@/lib/useData";

export function PropertyManagerHome() {
  const { fail } = useShell();
  const { lang, t } = useLanguage();
  const assets = useData(api.listAssets, fail);
  const tokenized = (assets.data ?? []).filter((a) => !!a.token_address);

  const modules = [
    {
      href: "/dashboard/operations?tab=leases",
      title: t("roles.pm.mod.lease.title"),
      desc: t("roles.pm.mod.lease.desc"),
    },
    {
      href: "/dashboard/operations?tab=ledger",
      title: t("roles.pm.mod.ledger.title"),
      desc: t("roles.pm.mod.ledger.desc"),
    },
    {
      href: "/dashboard/operations?tab=ledger",
      title: t("roles.pm.mod.reserve.title"),
      desc: t("roles.pm.mod.reserve.desc"),
    },
    {
      href: "/dashboard/operations?tab=incidents",
      title: t("roles.pm.mod.incidents.title"),
      desc: t("roles.pm.mod.incidents.desc"),
    },
  ];

  return (
    <div className="ds-stack">
      <PageHead
        title={t("roles.pm.title")}
        sub={t("roles.pm.sub")}
        actions={
          <Link href="/dashboard/operations" className="ds-btn ds-btn-primary ds-btn-sm">
            {t("roles.pm.openOps")}
          </Link>
        }
      />

      <section className="ds-panel" aria-labelledby="pm-modules">
        <div className="ds-panel-head">
          <h2 id="pm-modules">{t("roles.pm.roadmapTitle")}</h2>
          <Tag tone="good">{t("roles.pm.badge")}</Tag>
        </div>
        <div className="ds-panel-body">
          <div className="grid gap-4 md:grid-cols-2">
            {modules.map((m) => (
              <Link key={m.title} href={m.href} className="ds-sunken flex flex-col gap-1.5 no-underline hover:opacity-90">
                <div className="flex items-center justify-between gap-2">
                  <strong className="text-[14px] text-[var(--ds-ink)]">{m.title}</strong>
                  <Tag tone="good">{t("pmHome.moduleTag")}</Tag>
                </div>
                <p className="text-[13px] ds-muted">{m.desc}</p>
              </Link>
            ))}
          </div>
        </div>
      </section>

      <section className="ds-panel" aria-labelledby="pm-assets">
        <div className="ds-panel-head">
          <h2 id="pm-assets">{t("roles.pm.assetsTitle")}</h2>
          <span className="ds-faint num">{assets.data ? n0(tokenized.length, lang) : "…"}</span>
        </div>
        {!assets.data ? (
          <p className="ds-empty">{t("common.loading")}</p>
        ) : tokenized.length === 0 ? (
          <p className="ds-empty">{t("roles.pm.noAssets")}</p>
        ) : (
          <table className="ds-table">
            <thead>
              <tr>
                <th>{t("roles.pm.col.asset")}</th>
                <th>{t("common.token")}</th>
                <th className="r">{t("roles.pm.col.valuation")}</th>
                <th>{t("roles.pm.col.status")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {tokenized.map((a) => (
                <tr key={a.id}>
                  <td>
                    <Link className="ds-asset-name" href={`/dashboard/operations?asset=${a.id}`}>
                      {a.title}
                    </Link>
                    <div className="ds-parcel">
                      {[subtypeLabel(a.subtype, lang), a.location].filter(Boolean).join(" · ")}
                    </div>
                  </td>
                  <td className="ds-hash">
                    {a.symbol} · {shortAddr(a.token_address)}
                  </td>
                  <td className="r num">{a.valuation && a.valuation !== "0" ? musdc(a.valuation, lang) : "—"}</td>
                  <td>
                    <Tag tone="good">{t("roles.pm.operating")}</Tag>
                  </td>
                  <td className="r">
                    <Link href={`/dashboard/operations?asset=${a.id}`} className="ds-btn ds-btn-secondary ds-btn-sm">
                      {t("roles.pm.openOps")}
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
