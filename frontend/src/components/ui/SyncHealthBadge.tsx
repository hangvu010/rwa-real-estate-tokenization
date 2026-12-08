"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { RefreshCw, WifiOff } from "lucide-react";
import { useLanguage } from "@/context/LanguageContext";
import { api, type SyncReport } from "@/lib/api";

const CAN_VIEW = ["admin", "compliance", "issuer", "auditor"];
const CAN_RECONCILE = ["admin", "compliance", "issuer"];

/** Sidebar chip: chain ↔ DB sync status, wired to /system/sync-status. */
export function SyncHealthBadge({ compact = false, role }: { compact?: boolean; role: string }) {
  const { t } = useLanguage();
  const [report, setReport] = useState<SyncReport | null>(null);
  const [syncing, setSyncing] = useState(false);
  const canView = CAN_VIEW.includes(role);
  const canReconcile = CAN_RECONCILE.includes(role);

  const load = useCallback(async () => {
    try {
      setReport(await api.syncStatus());
    } catch {
      setReport(null);
    }
  }, []);

  useEffect(() => {
    if (!canView) return;
    void load();
    const timer = setInterval(load, 20000);
    return () => clearInterval(timer);
  }, [canView, load]);

  if (!canView || !report) return null;
  const net = report.chain === "besu" ? "Besu" : "Anvil";

  if (report.status === "SYNCED") {
    return (
      <Link
        href="/dashboard/sync"
        title={`Chain ${net} & DB đồng bộ (block #${report.block_number})`}
        className={`ds-sync is-ok${compact ? " is-compact" : ""}`}
      >
        <span className="inline-flex items-center gap-1.5 truncate">
          <span className="ds-sync-dot" aria-hidden="true" />
          {!compact && <span className="truncate">{t("sync.badge.ok", "Chain và DB khớp")}</span>}
        </span>
        {!compact && (
          <span className="num ds-faint">
            #{report.block_number}
          </span>
        )}
      </Link>
    );
  }

  if (report.status === "DRIFT_DETECTED" && (!report.drifts.some((d) => d.fixable) || !canReconcile)) {
    return (
      <Link
        href="/dashboard/sync"
        title={`${report.drift_count} sai lệch cần người xử lý`}
        className="ds-sync is-warn"
      >
        <span className="ds-sync-dot" aria-hidden="true" />
        {!compact && (
          <span className="truncate">
            {canReconcile
              ? `${t("sync.badge.review", "Cần xem")} (${report.drift_count})`
              : `${t("sync.badge.drift", "Lệch chain")} (${report.drift_count})`}
          </span>
        )}
      </Link>
    );
  }

  if (report.status === "DRIFT_DETECTED") {
    return (
      <button
        type="button"
        disabled={syncing}
        onClick={async () => {
          setSyncing(true);
          try {
            const res = await api.reconcile();
            setReport(res.sync_report);
          } catch {
            await load();
          } finally {
            setSyncing(false);
          }
        }}
        title={`Phát hiện ${report.drift_count} sai lệch DB ↔ on-chain. Nhấn để đồng bộ cache.`}
        className="ds-sync is-warn"
      >
        <span className="inline-flex items-center gap-1.5 truncate">
          {syncing ? (
            <RefreshCw className="h-3.5 w-3.5 shrink-0 animate-spin" strokeWidth={1.75} />
          ) : (
            <span className="ds-sync-dot" aria-hidden="true" />
          )}
          {!compact && (
            <span className="truncate">
              {syncing ? t("sync.badge.syncing", "Đang đồng bộ…") : `${t("sync.badge.drift", "Lệch chain")} (${report.drift_count})`}
            </span>
          )}
        </span>
      </button>
    );
  }

  return (
    <Link
      href="/dashboard/sync"
      title={`Node ${net} (${report.rpc_url}) không phản hồi`}
      className="ds-sync is-down"
    >
      <WifiOff className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} />
      {!compact && <span className="truncate">{net} offline</span>}
    </Link>
  );
}
