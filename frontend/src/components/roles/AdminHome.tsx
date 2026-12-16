"use client";

import Link from "next/link";
import { useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader, Stat } from "@/components/ui";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { useLanguage } from "@/context/LanguageContext";
import { api } from "@/lib/api";
import { shortAddr, subtypeLabel, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

export function AdminHome() {
  const { notify, fail } = useShell();
  const { lang, t } = useLanguage();
  const { data, reload } = useData(api.adminOverview, fail);
  const { busy, run } = useBusy();

  const togglePause = (id: number, paused: boolean, title: string) =>
    run(`pause-${id}`, async () => {
      try {
        await api.setPaused(id, paused);
        notify(paused ? t("adminHome.toast.paused", { title }) : t("adminHome.toast.resumed", { title }));
        await reload();
      } catch (e) {
        fail(e);
      }
    });

  const c = data?.counts;
  return (
    <>
      <PageHeader
        title={t("adminHome.title")}
        subtitle={t("adminHome.sub")}
        actions={
          <div className="ds-row">
            {Boolean(c?.pending_listing_review) && (
              <Link href="/dashboard/review" className="ds-btn ds-btn-primary ds-btn-sm">
                {t("adminHome.pendingListing", { count: c?.pending_listing_review ?? 0 })}
              </Link>
            )}
            <ExportCsvButton path="/export/assets.csv" filename="assets.csv" onError={(m) => notify(m, "err")} />
          </div>
        }
      />
      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-5">
        <Stat label={t("adminHome.kpi.assets")} value={c?.assets ?? "…"} />
        <Stat label={t("adminHome.kpi.openSales")} value={c?.open_sales ?? "…"} />
        <Stat label={t("adminHome.kpi.listings")} value={c?.active_listings ?? "…"} />
        <Stat label={t("adminHome.kpi.pendingKyc")} value={c?.pending_kyc ?? "…"} />
        <Stat
          label={t("adminHome.kpi.network")}
          value={data ? (data.chain.connected ? t("common.demoEnv") : t("adminHome.kpi.disconnected")) : "…"}
          hint={data?.chain.connected ? t("adminHome.kpi.blockHint", { block: data.chain.block ?? 0 }) : undefined}
        />
      </div>

      <Card title={t("adminHome.tableTitle")} flush>
        {!data ? (
          <Empty>{t("common.loading")}</Empty>
        ) : data.assets.length === 0 ? (
          <Empty>{t("adminHome.empty")}</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>{t("adminHome.col.asset")}</th>
                <th>{t("adminHome.col.type")}</th>
                <th>{t("adminHome.col.token")}</th>
                <th className="text-right">{t("adminHome.col.supply")}</th>
                <th className="text-right">{t("adminHome.col.valuation")}</th>
                <th>{t("adminHome.col.status")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {data.assets.map((a) => (
                <tr key={a.id}>
                  <td className="font-medium">
                    <Link className="ds-asset-name" href={`/dashboard/assets/${a.id}`}>
                      {a.title}
                    </Link>
                  </td>
                  <td>{subtypeLabel(a.subtype, lang)}</td>
                  <td className="mono">
                    {a.symbol} · {shortAddr(a.token_address)}
                  </td>
                  <td className="text-right tabular-nums">{tokens(a.total_supply, "", lang)}</td>
                  <td className="text-right tabular-nums">
                    {a.valuation && a.valuation !== "0" ? usdc(a.valuation, true, lang) : "—"}
                  </td>
                  <td>
                    {a.status === "draft" ? (
                      <Badge tone="warn">{t("adminHome.status.draft")}</Badge>
                    ) : a.paused ? (
                      <Badge tone="warn">{t("adminHome.status.paused")}</Badge>
                    ) : (
                      <Badge tone="ok">{t("adminHome.status.active")}</Badge>
                    )}
                  </td>
                  <td className="text-right">
                    {a.token_address && (
                      <button
                        className={a.paused ? "btn btn-sm" : "btn btn-danger btn-sm"}
                        disabled={busy === `pause-${a.id}`}
                        onClick={() => void togglePause(a.id, !a.paused, a.title)}
                      >
                        {busy === `pause-${a.id}` ? "…" : a.paused ? t("adminHome.action.resume") : t("adminHome.action.pause")}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </>
  );
}
