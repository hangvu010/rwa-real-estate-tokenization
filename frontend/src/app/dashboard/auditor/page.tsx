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
      { id: "log", label: t("auditor.tab.log", "Nhật ký kiểm toán") },
      { id: "reconcile", label: t("auditor.tab.reconcile", "Đối chiếu Sổ cái–DB") },
      { id: "reports", label: t("auditor.tab.reports", "Báo cáo kỳ") },
    ],
    [t],
  );

  return (
    <>
      <PageHead
        title={t("auditor.title", "Cổng Kiểm toán")}
        sub={t(
          "auditor.sub",
          "Chỉ đọc: nhật ký hợp nhất, đối chiếu Sổ cái với DB, xuất CSV. Không có quyền ghi.",
        )}
      />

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
            <h2 id="audit-log">{t("auditor.tab.log", "Nhật ký kiểm toán")}</h2>
            <div className="flex flex-wrap items-center gap-2">
              <Tag tone={verify?.chain_ok === false ? "bad" : "good"}>
                {verify?.chain_ok === false
                  ? t("roles.auditor.integrityBroken", "Chuỗi băm bị đứt")
                  : t("roles.auditor.integrityOk", "Chuỗi băm nguyên vẹn")}
              </Tag>
              <ExportCsvButton
                path="/auditor/export/audit-log.csv"
                filename="auditor-audit-log.csv"
                label={t("auditor.exportLog", "Xuất CSV nhật ký")}
                onError={(m) => fail(m)}
              />
            </div>
          </div>
          <div className="ds-panel-body grid gap-3">
            <div className="flex flex-wrap gap-2">
              <input
                className="ds-input"
                placeholder={t("auditor.filterActor", "Lọc người (id/username)")}
                value={actor}
                onChange={(e) => setActor(e.target.value)}
              />
              <select className="ds-input" value={entityType} onChange={(e) => setEntityType(e.target.value)}>
                <option value="">{t("auditor.filterAllTypes", "Mọi loại")}</option>
                <option value="enforcement">enforcement</option>
                <option value="audit_sign">audit_sign</option>
                <option value="asset">asset</option>
                <option value="offering">offering</option>
                <option value="ticket">ticket</option>
              </select>
              <select className="ds-input" value={logAssetFilter} onChange={(e) => setLogAssetFilter(e.target.value)}>
                <option value="">{t("auditor.filterAllAssets", "Mọi tài sản")}</option>
                {(assets.data ?? []).map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.symbol}
                  </option>
                ))}
              </select>
            </div>
            {anchor?.anchored?.head && (
              <p className="ds-faint ds-hash" title={String(anchor.anchored.head)}>
                {t("auditor.anchoredHead", "Head đã neo")}: {String(anchor.anchored.head).slice(0, 18)}…
                {anchor.matches === false ? ` · ${t("auditor.anchorMismatch", "không khớp")}` : ""}
              </p>
            )}
            {!logQ.data ? (
              <p className="ds-faint">{t("enf.loading", "Đang tải…")}</p>
            ) : items.length === 0 ? (
              <p className="ds-faint">{t("roles.auditor.noLogs", "Chưa có bản ghi kiểm toán nào.")}</p>
            ) : (
              <>
              <p className="ds-faint text-xs" style={{ marginBottom: 8 }}>
                {t("auditor.chainTimeNote", "Mốc thời gian của đề xuất quản trị ghi theo giờ chuỗi; trên lab Anvil giờ chuỗi có thể đã được tua nên khác giờ thực.")}
              </p>
              <table className="ds-table">
                <thead>
                  <tr>
                    <th>{t("roles.auditor.col.time", "Thời điểm")}</th>
                    <th>{t("auditor.col.source", "Nguồn")}</th>
                    <th>{t("roles.auditor.col.actor", "Người thực hiện")}</th>
                    <th>{t("roles.auditor.col.action", "Hành động")}</th>
                    <th>{t("enf.reasonCode", "Mã lý do")}</th>
                    <th>Tx / hash</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((it) => (
                    <tr key={`${it.source}-${it.id}`}>
                      <td className="whitespace-nowrap">{it.created_at ? isoTime(it.created_at) : "—"}</td>
                      <td>{it.source}</td>
                      <td>{it.actor_id ?? it.actor_role ?? "—"}</td>
                      <td>{it.kind || it.action || it.to_state || it.entity_type || "—"}</td>
                      <td className="mono">{it.reason_code || "—"}</td>
                      <td className="mono" title={it.tx_hash || it.entry_hash || it.basis_doc_sha256}>
                        {it.tx_hash
                          ? shortAddr(it.tx_hash)
                          : it.attachment_sha256 || it.basis_doc_sha256
                            ? shortAddr(it.attachment_sha256 || it.basis_doc_sha256)
                            : "—"}
                      </td>
                    </tr>
                  ))}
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
              <h2>{t("auditor.holdersTitle", "Sổ cổ đông (Sổ cái) vs DB")}</h2>
              <div className="flex flex-wrap gap-2">
                <select
                  className="ds-input"
                  value={reconcileAssetFilter}
                  onChange={(e) => setReconcileAssetFilter(e.target.value)}
                >
                  <option value="">{t("auditor.pickAsset", "Chọn tài sản")}</option>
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
                    label="CSV"
                    onError={(m) => fail(m)}
                  />
                )}
              </div>
            </div>
            <div className="ds-panel-body">
              {!reconcileAssetId ? (
                <p className="ds-faint">{t("auditor.pickAsset", "Chọn tài sản")}</p>
              ) : !holdersQ.data ? (
                <p className="ds-faint">{t("enf.loading", "Đang tải…")}</p>
              ) : holdersQ.data.error ? (
                <p className="ds-faint">
                  {t("auditor.reconcileError", "Lỗi đối chiếu")}: {String(holdersQ.data.error)}
                </p>
              ) : (
                <>
                  <Tag tone={severityTone(undefined, holdersQ.data.match)}>
                    {holdersQ.data.match ? t("auditor.matchOk", "Khớp") : t("auditor.matchBad", "Có lệch")}
                  </Tag>
                  <table className="ds-table" style={{ marginTop: 12 }}>
                    <thead>
                      <tr>
                        <th>{t("enf.wallet", "Ví")}</th>
                        <th>{t("auditor.col.user", "Người dùng")}</th>
                        <th className="text-right">{t("enf.balance", "Số dư")}</th>
                        <th>{t("enf.status", "Trạng thái")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {holdersQ.data.rows.map((r) => (
                        <tr
                          key={r.address}
                          style={{
                            background: r.match ? undefined : "color-mix(in srgb, var(--ds-rose) 12%, transparent)",
                          }}
                        >
                          <td className="mono">{shortAddr(r.address)}</td>
                          <td>{r.username || "—"}</td>
                          <td className="text-right num" title={r.onchain_balance}>
                            {r.onchain_balance}
                          </td>
                          <td>
                            <Tag tone={severityTone(r.severity, r.match)}>
                              {r.in_db ? t("auditor.col.db", "DB") : t("auditor.orphan", "Không trong DB")}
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
              <h2>{t("auditor.escrowTitle", "Ký quỹ Marketplace / OfferingEscrow")}</h2>
              <ExportCsvButton
                path="/auditor/export/reconcile.csv"
                filename="auditor-reconcile.csv"
                label={t("auditor.exportReconcile", "Xuất CSV đối chiếu")}
                onError={(m) => fail(m)}
              />
            </div>
            <div className="ds-panel-body">
              {!escrowQ.data ? (
                <p className="ds-faint">{t("enf.loading", "Đang tải…")}</p>
              ) : (
                <>
                  <Tag tone={severityTone(undefined, escrowQ.data.match)}>
                    {escrowQ.data.match ? t("auditor.matchOk", "Khớp") : t("auditor.matchBad", "Có lệch")}
                  </Tag>
                  <table className="ds-table" style={{ marginTop: 12 }}>
                    <thead>
                      <tr>
                        <th>{t("auditor.col.token", "Token / ký quỹ")}</th>
                        <th>{t("auditor.col.seller", "Người bán")}</th>
                        <th className="text-right">{t("auditor.col.onchain", "Sổ cái")}</th>
                        <th className="text-right">{t("auditor.col.db", "DB")}</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {escrowQ.data.marketplace.map((r, i) => (
                        <tr
                          key={`m-${i}`}
                          style={{
                            background: r.match ? undefined : "color-mix(in srgb, var(--ds-rose) 12%, transparent)",
                          }}
                        >
                          <td className="mono">
                            {r.error
                              ? `${t("auditor.reconcileError", "Lỗi đối chiếu")}: ${String(r.error)}`
                              : shortAddr(String(r.token_address || ""))}
                          </td>
                          <td className="mono">{shortAddr(String(r.seller || ""))}</td>
                          <td className="text-right num">{String(r.onchain_escrow ?? "")}</td>
                          <td className="text-right num">{String(r.db_listings_remaining ?? "")}</td>
                          <td>
                            <Tag tone={severityTone(String(r.severity), Boolean(r.match))}>
                              {r.match ? t("auditor.ok", "OK") : t("auditor.drift", "LỆCH")}
                            </Tag>
                          </td>
                        </tr>
                      ))}
                      {escrowQ.data.offering_escrow.map((r, i) => (
                        <tr key={`o-${i}`}>
                          <td className="mono">
                            {r.error
                              ? `${t("auditor.reconcileError", "Lỗi đối chiếu")}: ${String(r.error)}`
                              : shortAddr(String(r.offering_escrow || ""))}
                          </td>
                          <td>mUSDC</td>
                          <td className="text-right num">{String(r.onchain_musdc ?? "")}</td>
                          <td className="text-right num">{String(r.db_open_offerings ?? "")}</td>
                          <td>
                            <Tag tone={severityTone(String(r.severity), Boolean(r.match))}>
                              {r.match ? t("auditor.ok", "OK") : t("auditor.drift", "LỆCH")}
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
              <h2>{t("auditor.ordersTitle", "OrderSettlement.filled vs orders.filled_raw")}</h2>
            </div>
            <div className="ds-panel-body">
              {!ordersQ.data ? (
                <p className="ds-faint">{t("enf.loading", "Đang tải…")}</p>
              ) : (
                <>
                  {ordersQ.data.error && (
                    <p className="ds-faint">
                      {t("auditor.reconcileError", "Lỗi đối chiếu")}: {String(ordersQ.data.error)}
                    </p>
                  )}
                  {ordersQ.data.truncated && (
                    <p className="ds-faint">
                      {t("auditor.truncated", "Đã cắt bớt kết quả")} ({ordersQ.data.rows.length}/
                      {String((ordersQ.data as { total_orders?: number }).total_orders ?? "?")})
                    </p>
                  )}
                  <Tag tone={severityTone(undefined, ordersQ.data.match)}>
                    {ordersQ.data.match ? t("auditor.matchOk", "Khớp") : t("auditor.matchBad", "Có lệch")}
                  </Tag>
                  <table className="ds-table" style={{ marginTop: 12 }}>
                    <thead>
                      <tr>
                        <th>{t("auditor.col.order", "Lệnh")}</th>
                        <th className="text-right">{t("auditor.col.dbFilled", "Đã khớp (DB)")}</th>
                        <th className="text-right">{t("auditor.col.chainFilled", "Đã khớp (Sổ cái)")}</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {ordersQ.data.rows.map((r) => (
                        <tr
                          key={r.order_id}
                          style={{
                            background: r.match ? undefined : "color-mix(in srgb, var(--ds-rose) 12%, transparent)",
                          }}
                        >
                          <td className="mono" title={r.order_hash}>
                            #{r.order_id} {shortAddr(r.order_hash)}
                          </td>
                          <td className="text-right num">{r.db_filled_raw}</td>
                          <td className="text-right num">{r.onchain_filled ?? "—"}</td>
                          <td>
                            <Tag tone={severityTone(r.severity, r.match)}>
                              {r.match ? t("auditor.ok", "OK") : t("auditor.drift", "LỆCH")}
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
            <h2>{t("auditor.tab.reports", "Báo cáo kỳ")}</h2>
          </div>
          <div className="ds-panel-body grid gap-3">
            <p className="text-sm text-[var(--muted)]">
              {t(
                "auditor.reportsHint",
                "Ký và xem báo cáo kỳ (P2-06) trên màn Cổ tức / Thu nhập. Cổng này chỉ liên kết, không ghi.",
              )}
            </p>
            <div className="flex flex-wrap gap-2">
              <Link className="ds-link" href="/dashboard/dividends">
                {t("roles.auditor.openPeriodReports", "Báo cáo kỳ")} →
              </Link>
              <ExportCsvButton
                path="/auditor/export/enforcement.csv"
                filename="auditor-enforcement.csv"
                label={t("auditor.exportEnforcement", "Xuất CSV cưỡng chế")}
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
