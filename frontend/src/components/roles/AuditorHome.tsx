"use client";

import Link from "next/link";
import { useShell } from "@/components/AppShell";
import { Tag } from "@/components/ds/primitives";
import { PageHead, n0 } from "@/components/ds/workflow";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { useLanguage } from "@/context/LanguageContext";
import { api } from "@/lib/api";
import { isoTime, roleLabel, shortAddr } from "@/lib/format";
import { useData } from "@/lib/useData";

export function AuditorHome() {
  const { notify, fail } = useShell();
  const { lang, t } = useLanguage();
  const overview = useData(api.adminOverview, fail);
  const sync = useData(api.syncStatus, fail);
  const anchor = useData(api.auditAnchorStatus, fail);
  const logs = useData(() => api.auditLog(15), fail);

  const a = anchor.data;
  const s = sync.data;
  const ov = overview.data;

  const chainIntegrity = !a
    ? "…"
    : a.chain_ok
      ? t("roles.auditor.integrityOk")
      : t("roles.auditor.integrityBroken");

  const syncLabel = !s
    ? "…"
    : s.status === "SYNCED"
      ? t("roles.auditor.syncOk")
      : s.status === "OFFLINE"
        ? t("roles.auditor.syncOffline")
        : `${t("roles.auditor.syncDrift")} (${s.drift_count})`;

  return (
    <div className="ds-stack">
      <PageHead
        title={t("roles.auditor.title")}
        sub={t("roles.auditor.sub")}
        actions={
          <div className="ds-row">
            <Tag tone="neutral">{t("roles.auditor.readOnlyBadge")}</Tag>
            <Link href="/dashboard/audit" className="ds-btn ds-btn-primary ds-btn-sm">
              {t("roles.auditor.openAudit")}
            </Link>
            <Link href="/dashboard/sync" className="ds-btn ds-btn-secondary ds-btn-sm">
              {t("roles.auditor.openSync")}
            </Link>
            <Link href="/dashboard/dividends" className="ds-btn ds-btn-secondary ds-btn-sm">
              {t("roles.auditor.openPeriodReports")}
            </Link>
          </div>
        }
      />

      <dl className="ds-figures" style={{ background: "var(--ds-surface)", paddingInline: 20, borderRadius: "var(--ds-r-panel)", border: "1px solid var(--ds-line)" }}>
        <div>
          <dt>{t("roles.auditor.kpi.hashChain")}</dt>
          <dd>{chainIntegrity}</dd>
        </div>
        <div>
          <dt>{t("roles.auditor.kpi.entries")}</dt>
          <dd className="num">{a ? n0(a.entries, lang) : "…"}</dd>
        </div>
        <div>
          <dt>{t("roles.auditor.kpi.sync")}</dt>
          <dd>{syncLabel}</dd>
        </div>
        <div>
          <dt>{t("roles.auditor.kpi.assets")}</dt>
          <dd className="num">{ov ? n0(ov.counts.assets, lang) : "…"}</dd>
        </div>
      </dl>

      <section className="ds-panel" aria-labelledby="auditor-exports">
        <div className="ds-panel-head">
          <h2 id="auditor-exports">{t("roles.auditor.exportsTitle")}</h2>
          <span className="ds-faint">{t("roles.auditor.exportsHint")}</span>
        </div>
        <div className="ds-panel-body ds-row">
          <ExportCsvButton path="/export/audit.csv" filename="audit-log.csv" label={t("roles.auditor.exp.audit")} onError={(m) => notify(m, "err")} />
          <ExportCsvButton path="/export/assets.csv" filename="assets.csv" label={t("roles.auditor.exp.assets")} onError={(m) => notify(m, "err")} />
          <ExportCsvButton path="/export/aml-alerts.csv" filename="aml-alerts.csv" label={t("roles.auditor.exp.aml")} onError={(m) => notify(m, "err")} />
          <ExportCsvButton path="/export/sales.csv" filename="primary-sales.csv" label={t("roles.auditor.exp.sales")} onError={(m) => notify(m, "err")} />
          <ExportCsvButton path="/export/listings.csv" filename="market-listings.csv" label={t("roles.auditor.exp.listings")} onError={(m) => notify(m, "err")} />
        </div>
      </section>

      <section className="ds-panel" aria-labelledby="auditor-recent">
        <div className="ds-panel-head">
          <h2 id="auditor-recent">{t("roles.auditor.recentTitle")}</h2>
          <Link href="/dashboard/audit" className="ds-btn ds-btn-quiet ds-btn-sm">
            {t("roles.auditor.viewFullAudit")}
          </Link>
        </div>
        {!logs.data ? (
          <p className="ds-empty">{t("common.loading")}</p>
        ) : logs.data.length === 0 ? (
          <p className="ds-empty">{t("roles.auditor.noLogs")}</p>
        ) : (
          <table className="ds-table">
            <thead>
              <tr>
                <th>{t("roles.auditor.col.time")}</th>
                <th>{t("roles.auditor.col.actor")}</th>
                <th>{t("roles.auditor.col.action")}</th>
                <th>{t("roles.auditor.col.contract")}</th>
                <th>{t("common.tx")}</th>
              </tr>
            </thead>
            <tbody>
              {logs.data.map((r) => (
                <tr key={r.id}>
                  <td className="nowrap ds-muted">{isoTime(r.created_at, lang)}</td>
                  <td>
                    <div className="font-medium">{r.username ?? "—"}</div>
                    <div className="text-xs ds-faint">{roleLabel(r.role_label, lang)}</div>
                  </td>
                  <td className="ds-hash">{r.action}</td>
                  <td className="ds-hash">{r.contract}</td>
                  <td className="ds-hash" title={r.tx_hash}>
                    {r.tx_hash ? shortAddr(r.tx_hash) : "—"}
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
