"use client";

import { useState } from "react";
import { CheckCircle2, RefreshCcw, TriangleAlert, WifiOff } from "lucide-react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader, Stat } from "@/components/ui";
import { useLanguage, type TranslateParams } from "@/context/LanguageContext";
import { api, type SyncDrift } from "@/lib/api";
import { isoTime, shortAddr } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

type TFn = (key: string, paramsOrFallback?: string | TranslateParams, fallback?: string) => string;

const KNOWN_DRIFTS = new Set([
  "wrong_chain",
  "missing_core_contracts",
  "missing_onchain_token",
  "metadata_mismatch",
  "valuation_mismatch",
  "status_mismatch",
  "sale_cache_mismatch",
  "listing_cache_mismatch",
  "kyc_not_whitelisted",
  "whitelisted_without_kyc",
  "inspect_incomplete",
]);

function driftLabel(type: string, t: TFn): string {
  return KNOWN_DRIFTS.has(type) ? t(`admin.sync.drift.${type}`) : type;
}

function friendlyServiceName(raw: string, t: TFn): string {
  const lower = raw.toLowerCase();
  if (lower.includes("identity")) return t("admin.service.identityRegistry");
  if (lower.includes("document")) return t("admin.service.documentRegistry");
  if (lower.includes("risk")) return t("admin.service.riskAnchor");
  if (lower.includes("offering") || lower.includes("escrow")) return t("admin.service.offeringEscrow");
  if (lower.includes("market")) return t("admin.service.marketplace");
  if (lower.includes("dividend")) return t("admin.service.dividendDistributor");
  if (lower.includes("redemption")) return t("admin.service.redemptionVault");
  if (lower.includes("valuation") || lower.includes("oracle")) return t("admin.service.valuationOracle");
  if (lower.includes("settlement") || lower.includes("order")) return t("admin.service.orderSettlement");
  if (lower.includes("usdc")) return t("admin.service.musdc");
  if (lower.includes("govern")) return t("admin.service.governance");
  if (lower.includes("token")) return t("admin.service.assetToken");
  return t("admin.service.other");
}

function show(v: unknown): string {
  if (v == null) return "—";
  if (typeof v === "string") return v.startsWith("0x") && v.length > 20 ? shortAddr(v) : v;
  return JSON.stringify(v);
}

function SyncPage() {
  const { t } = useLanguage();
  const { role, notify, fail } = useShell();
  const report = useData(api.syncStatus, fail);
  const { busy, run } = useBusy();
  const [lastFix, setLastFix] = useState<number | null>(null);
  const r = report.data;

  const reconcile = () =>
    run("reconcile", async () => {
      try {
        const res = await api.reconcile();
        report.setData(res.sync_report);
        setLastFix(res.reconciled_records);
        notify(t("admin.sync.notifySynced", { count: res.reconciled_records }));
      } catch (err) {
        fail(err);
      }
    });

  const fixable = (r?.drifts ?? []).filter((d) => d.fixable).length;
  const serviceEntries = r ? Object.entries(r.core_contracts) : [];
  const deployedServices = serviceEntries.filter(([, c]) => c.deployed).length;

  return (
    <>
      <PageHeader
        title={t("admin.sync.title")}
        subtitle={t("admin.sync.subtitle")}
        actions={
          <>
            <button className="btn btn-ghost" disabled={!!busy} onClick={() => void report.reload()}>
              <RefreshCcw className="h-3.5 w-3.5" strokeWidth={1.75} /> {t("admin.sync.recheck")}
            </button>
            {["admin", "compliance", "issuer"].includes(role) && (
              <button className="btn" disabled={!!busy || !r || fixable === 0} onClick={() => void reconcile()}>
                {busy === "reconcile"
                  ? t("admin.sync.syncing")
                  : t("admin.sync.syncBtn", { count: fixable })}
              </button>
            )}
          </>
        }
      />
      <div className="mb-5 grid gap-3 sm:grid-cols-4">
        <Stat
          label={t("admin.sync.stat.status")}
          value={
            !r ? (
              "…"
            ) : r.status === "SYNCED" ? (
              <span className="inline-flex items-center gap-1.5 text-[#0D6A5B]">
                <CheckCircle2 className="h-5 w-5" strokeWidth={1.75} /> {t("admin.sync.status.synced")}
              </span>
            ) : r.status === "OFFLINE" ? (
              <span className="inline-flex items-center gap-1.5 text-[#AD2417]">
                <WifiOff className="h-5 w-5" strokeWidth={1.75} /> {t("admin.sync.status.offline")}
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 text-[#8A5300]">
                <TriangleAlert className="h-5 w-5" strokeWidth={1.75} /> {t("admin.sync.status.drift")}
              </span>
            )
          }
          hint={r ? t("admin.sync.checkedAt", { time: isoTime(r.checked_at) }) : undefined}
        />
        <Stat
          label={t("admin.sync.stat.env")}
          value={
            r
              ? r.chain === "besu"
                ? t("admin.sync.env.private")
                : t("admin.sync.env.demo")
              : "…"
          }
        />
        <Stat
          label={t("admin.sync.stat.services")}
          value={r ? `${deployedServices}/${serviceEntries.length}` : "—"}
          hint={
            r
              ? t("admin.sync.servicesReady", { up: deployedServices, total: serviceEntries.length })
              : undefined
          }
        />
        <Stat
          label={t("admin.sync.stat.block")}
          value={r?.block_number != null ? `#${r.block_number}` : "—"}
          hint={lastFix != null ? t("admin.sync.lastFix", { count: lastFix }) : undefined}
        />
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-3">
        <Card className="lg:col-span-2" title={t("admin.sync.driftsTitle", { count: r?.drift_count ?? 0 })} flush>
          {!r ? (
            <Empty>{t("admin.loading")}</Empty>
          ) : r.drifts.length === 0 ? (
            <Empty>{t("admin.sync.noDrifts")}</Empty>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>{t("admin.sync.col.type")}</th>
                  <th>{t("admin.sync.col.entity")}</th>
                  <th>{t("admin.sync.col.db")}</th>
                  <th>{t("admin.sync.col.ledger")}</th>
                  <th>{t("admin.sync.col.action")}</th>
                </tr>
              </thead>
              <tbody>
                {r.drifts.map((d: SyncDrift, i) => (
                  <tr key={`${d.type}-${d.entity}-${i}`}>
                    <td className="font-medium">{driftLabel(d.type, t)}</td>
                    <td className="text-[13px]">{d.entity}</td>
                    <td className="mono max-w-[180px] truncate" title={show(d.db_value)}>
                      {show(d.db_value)}
                    </td>
                    <td className="mono max-w-[180px] truncate" title={show(d.onchain_value)}>
                      {show(d.onchain_value)}
                    </td>
                    <td>
                      {d.fixable ? (
                        <Badge tone="info">{t("admin.sync.fixAuto")}</Badge>
                      ) : (
                        <Badge tone="warn">{t("admin.sync.fixManual")}</Badge>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>

        <Card title={t("admin.sync.servicesTitle")} flush>
          {!r ? (
            <Empty>{t("admin.loading")}</Empty>
          ) : (
            <ul className="divide-y divide-[var(--line)]">
              {serviceEntries.map(([name, c]) => (
                <li key={name} className="flex items-center justify-between gap-3 px-4 py-2.5">
                  <div className="min-w-0">
                    <div className="font-medium">{friendlyServiceName(name, t)}</div>
                  </div>
                  {c.deployed ? (
                    <Badge tone="ok">{t("admin.sync.serviceActive")}</Badge>
                  ) : (
                    <Badge tone="bad">{t("admin.sync.serviceMissing")}</Badge>
                  )}
                </li>
              ))}
            </ul>
          )}
          {r?.error && (
            <div className="border-t border-[var(--line)] px-4 py-3 text-xs text-[var(--danger)]">{r.error}</div>
          )}
        </Card>
      </div>

      {r && (
        <Card className="mt-5">
          <details className="text-xs text-[var(--muted)]">
            <summary className="cursor-pointer select-none font-medium text-[var(--ink)]">
              {t("admin.techDetails")}
            </summary>
            <dl className="mt-3 grid gap-2 sm:grid-cols-3">
              <div>
                <dt className="text-[var(--muted)]">{t("admin.sync.techActualChain")}</dt>
                <dd className="mono">{r.chain_id ?? "—"}</dd>
              </div>
              <div>
                <dt className="text-[var(--muted)]">{t("admin.sync.techExpectedChain")}</dt>
                <dd className="mono">{r.expected_chain_id ?? "—"}</dd>
              </div>
              <div>
                <dt className="text-[var(--muted)]">{t("admin.network.techEndpoint")}</dt>
                <dd className="mono break-all">{r.rpc_url}</dd>
              </div>
            </dl>
            {serviceEntries.length > 0 && (
              <ul className="mt-3 grid gap-1 border-t border-[var(--line)] pt-2">
                {serviceEntries.map(([name, c]) => (
                  <li key={`tech-svc-${name}`} className="mono flex flex-wrap gap-3">
                    <span className="font-medium text-[var(--ink)]">{name}</span>
                    <span>
                      {t("admin.sync.techContractAddr")}: {c.address ?? "—"}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </details>
        </Card>
      )}
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["admin", "compliance", "issuer", "auditor"]}>
      <SyncPage />
    </AppShell>
  );
}
