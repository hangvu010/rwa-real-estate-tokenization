"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Button, Tag } from "@/components/ds/primitives";
import type { Tone } from "@/components/ds/states";
import { PageHead } from "@/components/ds/workflow";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { useLanguage } from "@/context/LanguageContext";
import { api, type AuditorAuditLogItem } from "@/lib/api";
import { isoTime, shortAddr } from "@/lib/format";
import { useData } from "@/lib/useData";

type Tab = "log" | "reconcile" | "reports";

function severityTone(sev: string | undefined, match?: boolean): Tone {
  if (match === false || sev === "bad") return "bad";
  if (sev === "warn") return "legal";
  if (match === true || sev === "ok") return "good";
  return "neutral";
}

function AuditorPortal() {
  const { t } = useLanguage();
  const { fail } = useShell();
  const [tab, setTab] = useState<Tab>("log");
  const [actor, setActor] = useState("");
  const [actorDebounced, setActorDebounced] = useState("");
  const [entityType, setEntityType] = useState("");
  const [logAssetFilter, setLogAssetFilter] = useState("");
  const [reconcileAssetFilter, setReconcileAssetFilter] = useState("");

  useEffect(() => {
    const id = window.setTimeout(() => setActorDebounced(actor.trim()), 300);
    return () => window.clearTimeout(id);
  }, [actor]);

  const assets = useData(async () => (await api.listAssets()).filter((a) => a.token_address), fail);
  const logAssetId = logAssetFilter ? Number(logAssetFilter) : undefined;
  const reconcileAssetId = reconcileAssetFilter ? Number(reconcileAssetFilter) : undefined;

  const logQ = useData(
    () =>
      api.auditorAuditLog({
        actor: actorDebounced || undefined,
        entity_type: entityType || undefined,
        asset_id: logAssetId,
      }),
    fail,
    `log|${actorDebounced}|${entityType}|${logAssetFilter}`,
  );

  const holdersQ = useData(
    () =>
      tab === "reconcile" && reconcileAssetId != null
        ? api.auditorReconcileHolders(reconcileAssetId)
        : Promise.resolve(null),
    fail,
    `holders|${tab}|${reconcileAssetFilter}`,
  );
  const escrowQ = useData(
    () => (tab === "reconcile" ? api.auditorReconcileEscrow() : Promise.resolve(null)),
    fail,
    `escrow|${tab}`,
  );
  const ordersQ = useData(
    () => (tab === "reconcile" ? api.auditorReconcileOrders() : Promise.resolve(null)),
    fail,
    `orders|${tab}`,
  );

  const items: AuditorAuditLogItem[] = logQ.data?.items ?? [];
  const verify = logQ.data?.verify;
  const anchor = logQ.data?.anchor as
    | { anchored?: { head?: string; entries?: number }; matches?: boolean | null; chain_ok?: boolean }
    | undefined;

  const tabs: { id: Tab; label: string }[] = useMemo(
    () => [
      { id: "log", label: t("admin.auditor.tab.log") },
      { id: "reconcile", label: t("admin.auditor.tab.reconcile") },
      { id: "reports", label: t("admin.auditor.tab.reports") },
    ],
    [t],
  );

  return (
    <>
      <PageHead title={t("admin.auditor.title")} sub={t("admin.auditor.subtitle")} />

      <div className="mb-4 flex flex-wrap gap-2">
        {tabs.map((tb) => (
          <Button key={tb.id} variant={tab === tb.id ? "primary" : "quiet"} onClick={() => setTab(tb.id)}>
            {tb.label}
          </Button>
        ))}
      </div>

      {tab === "log" && (
        <section className="ds-panel" aria-labelledby="audit-log">
          <div className="ds-panel-head">
            <h2 id="audit-log">{t("admin.auditor.tab.log")}</h2>
            <div className="flex flex-wrap items-center gap-2">
              <Tag tone={verify?.chain_ok === false ? "bad" : "good"}>
                {verify?.chain_ok === false
                  ? t("admin.auditor.integrityBroken")
                  : t("admin.auditor.integrityOk")}
              </Tag>
              <ExportCsvButton
                path="/auditor/export/audit-log.csv"
                filename="auditor-audit-log.csv"
                label={t("admin.auditor.exportLog")}
                onError={(m) => fail(m)}
              />
            </div>
          </div>
          <div className="ds-panel-body grid gap-3">
            <div className="flex flex-wrap gap-2">
              <input
                className="ds-input"
                placeholder={t("admin.auditor.filterActor")}
                aria-label={t("admin.auditor.filterActor")}
                value={actor}
                onChange={(e) => setActor(e.target.value)}
              />
              <select
                className="ds-input"
                value={entityType}
                onChange={(e) => setEntityType(e.target.value)}
                aria-label={t("admin.auditor.filterAllTypes")}
              >
                <option value="">{t("admin.auditor.filterAllTypes")}</option>
                <option value="enforcement">{t("admin.auditor.type.enforcement")}</option>
                <option value="audit_sign">{t("admin.auditor.type.audit_sign")}</option>
                <option value="asset">{t("admin.auditor.type.asset")}</option>
                <option value="offering">{t("admin.auditor.type.offering")}</option>
                <option value="ticket">{t("admin.auditor.type.ticket")}</option>
              </select>
              <select
                className="ds-input"
                value={logAssetFilter}
                onChange={(e) => setLogAssetFilter(e.target.value)}
                aria-label={t("admin.auditor.filterAllAssets")}
              >
                <option value="">{t("admin.auditor.filterAllAssets")}</option>
                {(assets.data ?? []).map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.symbol}
                  </option>
                ))}
              </select>
            </div>
            {anchor?.anchored?.head && (
              <details className="text-xs text-[var(--muted)]">
                <summary className="cursor-pointer select-none">{t("admin.techDetails")}</summary>
                <p className="ds-faint ds-hash mt-1" title={String(anchor.anchored.head)}>
                  {t("admin.auditor.anchoredHead")}: {String(anchor.anchored.head).slice(0, 18)}…
                  {anchor.matches === false ? ` · ${t("admin.auditor.anchorMismatch")}` : ""}
                </p>
              </details>
            )}
            {!logQ.data ? (
              <p className="ds-faint">{t("admin.loading")}</p>
            ) : items.length === 0 ? (
              <p className="ds-faint">{t("admin.auditor.noLogs")}</p>
            ) : (
              <>
                <p className="ds-faint text-xs" style={{ marginBottom: 8 }}>
                  {t("admin.auditor.chainTimeNote")}
                </p>
                <table className="ds-table">
                  <thead>
                    <tr>
                      <th>{t("admin.auditor.col.time")}</th>
                      <th>{t("admin.auditor.col.source")}</th>
                      <th>{t("admin.auditor.col.actor")}</th>
                      <th>{t("admin.auditor.col.action")}</th>
                      <th>{t("admin.auditor.col.reason")}</th>
                      <th>{t("admin.auditor.col.proof")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((it) => {
                      const proof =
                        it.tx_hash || it.attachment_sha256 || it.basis_doc_sha256 || it.entry_hash || "";
                      return (
                        <tr key={`${it.source}-${it.id}`}>
                          <td className="whitespace-nowrap">{it.created_at ? isoTime(it.created_at) : "—"}</td>
                          <td>{it.source}</td>
                          <td>{it.actor_id ?? it.actor_role ?? "—"}</td>
                          <td>{it.kind || it.action || it.to_state || it.entity_type || "—"}</td>
                          <td className="mono">{it.reason_code || "—"}</td>
                          <td>
                            {proof ? (
                              <details className="text-xs text-[var(--muted)]">
                                <summary className="cursor-pointer select-none">{t("admin.techDetails")}</summary>
                                <span className="mono" title={proof}>
                                  {shortAddr(proof)}
                                </span>
                              </details>
                            ) : (
                              "—"
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </>
            )}
          </div>
        </section>
      )}

      {tab === "reconcile" && (
        <div className="grid gap-4">
          <section className="ds-panel">
            <div className="ds-panel-head">
              <h2>{t("admin.auditor.holdersTitle")}</h2>
              <div className="flex flex-wrap gap-2">
                <select
                  className="ds-input"
                  value={reconcileAssetFilter}
                  onChange={(e) => setReconcileAssetFilter(e.target.value)}
                  aria-label={t("admin.auditor.pickAsset")}
                >
                  <option value="">{t("admin.auditor.pickAsset")}</option>
                  {(assets.data ?? []).map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.title} ({a.symbol})
                    </option>
                  ))}
                </select>
                {reconcileAssetId != null && (
                  <ExportCsvButton
                    path={`/auditor/export/holders.csv?asset_id=${reconcileAssetId}`}
                    filename={`auditor-holders-${reconcileAssetId}.csv`}
                    label={t("admin.auditor.csv")}
                    onError={(m) => fail(m)}
                  />
                )}
              </div>
            </div>
            <div className="ds-panel-body">
              {!reconcileAssetId ? (
                <p className="ds-faint">{t("admin.auditor.pickAsset")}</p>
              ) : !holdersQ.data ? (
                <p className="ds-faint">{t("admin.loading")}</p>
              ) : holdersQ.data.error ? (
                <p className="ds-faint">
                  {t("admin.auditor.reconcileError")}: {String(holdersQ.data.error)}
                </p>
              ) : (
                <>
                  <Tag tone={severityTone(undefined, holdersQ.data.match)}>
                    {holdersQ.data.match ? t("admin.auditor.matchOk") : t("admin.auditor.matchBad")}
                  </Tag>
                  <table className="ds-table" style={{ marginTop: 12 }}>
                    <thead>
                      <tr>
                        <th>{t("comp.enf.wallet")}</th>
                        <th>{t("admin.auditor.col.user")}</th>
                        <th className="text-right">{t("comp.enf.balance")}</th>
                        <th>{t("comp.enf.status")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {holdersQ.data.rows.map((r) => (
                        <tr
                          key={r.address}
                          style={{
                            background: r.match
                              ? undefined
                              : "color-mix(in srgb, var(--ds-rose) 12%, transparent)",
                          }}
                        >
                          <td className="mono">{shortAddr(r.address)}</td>
                          <td>{r.username || "—"}</td>
                          <td className="text-right num" title={r.onchain_balance}>
                            {r.onchain_balance}
                          </td>
                          <td>
                            <Tag tone={severityTone(r.severity, r.match)}>
                              {r.in_db ? t("admin.auditor.inDb") : t("admin.auditor.orphan")}
                            </Tag>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </>
              )}
            </div>
          </section>

          <section className="ds-panel">
            <div className="ds-panel-head">
              <h2>{t("admin.auditor.escrowTitle")}</h2>
              <ExportCsvButton
                path="/auditor/export/reconcile.csv"
                filename="auditor-reconcile.csv"
                label={t("admin.auditor.exportReconcile")}
                onError={(m) => fail(m)}
              />
            </div>
            <div className="ds-panel-body">
              {!escrowQ.data ? (
                <p className="ds-faint">{t("admin.loading")}</p>
              ) : (
                <>
                  <Tag tone={severityTone(undefined, escrowQ.data.match)}>
                    {escrowQ.data.match ? t("admin.auditor.matchOk") : t("admin.auditor.matchBad")}
                  </Tag>
                  <table className="ds-table" style={{ marginTop: 12 }}>
                    <thead>
                      <tr>
                        <th>{t("admin.auditor.col.account")}</th>
                        <th>{t("admin.auditor.col.seller")}</th>
                        <th className="text-right">{t("admin.auditor.col.ledger")}</th>
                        <th className="text-right">{t("admin.auditor.col.db")}</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {escrowQ.data.marketplace.map((r, i) => (
                        <tr
                          key={`m-${i}`}
                          style={{
                            background: r.match
                              ? undefined
                              : "color-mix(in srgb, var(--ds-rose) 12%, transparent)",
                          }}
                        >
                          <td className="mono">
                            {r.error
                              ? `${t("admin.auditor.reconcileError")}: ${String(r.error)}`
                              : shortAddr(String(r.token_address || ""))}
                          </td>
                          <td className="mono">{shortAddr(String(r.seller || ""))}</td>
                          <td className="text-right num">{String(r.onchain_escrow ?? "")}</td>
                          <td className="text-right num">{String(r.db_listings_remaining ?? "")}</td>
                          <td>
                            <Tag tone={severityTone(String(r.severity), Boolean(r.match))}>
                              {r.match ? t("admin.auditor.ok") : t("admin.auditor.drift")}
                            </Tag>
                          </td>
                        </tr>
                      ))}
                      {escrowQ.data.offering_escrow.map((r, i) => (
                        <tr key={`o-${i}`}>
                          <td className="mono">
                            {r.error
                              ? `${t("admin.auditor.reconcileError")}: ${String(r.error)}`
                              : shortAddr(String(r.offering_escrow || ""))}
                          </td>
                          <td>mUSDC</td>
                          <td className="text-right num">{String(r.onchain_musdc ?? "")}</td>
                          <td className="text-right num">{String(r.db_open_offerings ?? "")}</td>
                          <td>
                            <Tag tone={severityTone(String(r.severity), Boolean(r.match))}>
                              {r.match ? t("admin.auditor.ok") : t("admin.auditor.drift")}
                            </Tag>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </>
              )}
            </div>
          </section>

          <section className="ds-panel">
            <div className="ds-panel-head">
              <h2>{t("admin.auditor.ordersTitle")}</h2>
            </div>
            <div className="ds-panel-body">
              {!ordersQ.data ? (
                <p className="ds-faint">{t("admin.loading")}</p>
              ) : (
                <>
                  {ordersQ.data.error && (
                    <p className="ds-faint">
                      {t("admin.auditor.reconcileError")}: {String(ordersQ.data.error)}
                    </p>
                  )}
                  {ordersQ.data.truncated && (
                    <p className="ds-faint">
                      {t("admin.auditor.truncated", {
                        shown: ordersQ.data.rows.length,
                        total: String((ordersQ.data as { total_orders?: number }).total_orders ?? "?"),
                      })}
                    </p>
                  )}
                  <Tag tone={severityTone(undefined, ordersQ.data.match)}>
                    {ordersQ.data.match ? t("admin.auditor.matchOk") : t("admin.auditor.matchBad")}
                  </Tag>
                  <table className="ds-table" style={{ marginTop: 12 }}>
                    <thead>
                      <tr>
                        <th>{t("admin.auditor.col.order")}</th>
                        <th className="text-right">{t("admin.auditor.col.dbFilled")}</th>
                        <th className="text-right">{t("admin.auditor.col.chainFilled")}</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {ordersQ.data.rows.map((r) => (
                        <tr
                          key={r.order_id}
                          style={{
                            background: r.match
                              ? undefined
                              : "color-mix(in srgb, var(--ds-rose) 12%, transparent)",
                          }}
                        >
                          <td className="mono" title={r.order_hash}>
                            #{r.order_id} {shortAddr(r.order_hash)}
                          </td>
                          <td className="text-right num">{r.db_filled_raw}</td>
                          <td className="text-right num">{r.onchain_filled ?? "—"}</td>
                          <td>
                            <Tag tone={severityTone(r.severity, r.match)}>
                              {r.match ? t("admin.auditor.ok") : t("admin.auditor.drift")}
                            </Tag>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </>
              )}
            </div>
          </section>
        </div>
      )}

      {tab === "reports" && (
        <section className="ds-panel">
          <div className="ds-panel-head">
            <h2>{t("admin.auditor.tab.reports")}</h2>
          </div>
          <div className="ds-panel-body grid gap-3">
            <p className="text-sm text-[var(--muted)]">{t("admin.auditor.reportsHint")}</p>
            <div className="flex flex-wrap gap-2">
              <Link className="ds-link" href="/dashboard/dividends">
                {t("admin.auditor.openPeriodReports")} →
              </Link>
              <ExportCsvButton
                path="/auditor/export/enforcement.csv"
                filename="auditor-enforcement.csv"
                label={t("admin.auditor.exportEnforcement")}
                onError={(m) => fail(m)}
              />
            </div>
          </div>
        </section>
      )}
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["auditor", "admin"]}>
      <AuditorPortal />
    </AppShell>
  );
}
