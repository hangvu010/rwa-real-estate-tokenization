"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { RefreshCw, WifiOff } from "lucide-react";
import { api, type SyncReport } from "@/lib/api";

const CAN_RECONCILE = ["admin", "compliance", "issuer"];

/** Sidebar chip: chain ↔ DB sync status, wired to /system/sync-status. */
export function SyncHealthBadge({ compact = false, role }: { compact?: boolean; role: string }) {
  const [report, setReport] = useState<SyncReport | null>(null);
  const [syncing, setSyncing] = useState(false);
  const canReconcile = CAN_RECONCILE.includes(role);

  const load = useCallback(async () => {
    try {
      setReport(await api.syncStatus());
    } catch {
      setReport(null);
    }
  }, []);

  useEffect(() => {
    if (!canReconcile) return;
    void load();
    const timer = setInterval(load, 20000);
    return () => clearInterval(timer);
  }, [canReconcile, load]);

  if (!canReconcile || !report) return null;
  const net = report.chain === "besu" ? "Besu" : "Anvil";

  if (report.status === "SYNCED") {
    return (
      <Link
        href="/dashboard/sync"
        title={`Chain ${net} & DB đồng bộ (block #${report.block_number})`}
        className={`flex w-full items-center ${compact ? "justify-center" : "justify-between"} gap-2 rounded-xl border border-[#EEF1F4]/10 bg-[#EEF1F4]/[0.05] px-2.5 py-1.5 text-[11px] text-[#EEF1F4]/80 transition-colors hover:bg-[#EEF1F4]/[0.1]`}
      >
        <span className="inline-flex items-center gap-1.5 truncate">
          <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400" />
          {!compact && <span className="truncate font-medium text-[#EEF1F4]">Đã đồng bộ</span>}
        </span>
        {!compact && (
          <span className="shrink-0 font-mono text-[10.5px] font-medium text-[#8FD3C1] tabular-nums">
            #{report.block_number}
          </span>
        )}
      </Link>
    );
  }

  if (report.status === "DRIFT_DETECTED" && !report.drifts.some((d) => d.fixable)) {
    return (
      <Link
        href="/dashboard/sync"
        title={`${report.drift_count} sai lệch cần người xử lý`}
        className="flex w-full items-center gap-1.5 rounded-xl border border-[#2C5584]/35 bg-[#2C5584]/20 px-2.5 py-1.5 text-[11px] font-medium text-[#C9D3DF] transition-colors hover:bg-[#2C5584]/30"
      >
        <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-[#C9D3DF]" />
        {!compact && <span className="truncate">Cần xem ({report.drift_count})</span>}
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
        className="flex w-full items-center justify-between gap-1.5 rounded-xl border border-[#2C5584]/35 bg-[#2C5584]/20 px-2.5 py-1.5 text-[11px] font-medium text-[#C9D3DF] transition-colors hover:bg-[#2C5584]/30 cursor-pointer"
      >
        <span className="inline-flex items-center gap-1.5 truncate">
          {syncing ? (
            <RefreshCw className="h-3.5 w-3.5 shrink-0 animate-spin" strokeWidth={1.75} />
          ) : (
            <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-[#C9D3DF]" />
          )}
          {!compact && <span className="truncate">{syncing ? "Đang đồng bộ..." : `Lệch chain (${report.drift_count})`}</span>}
        </span>
      </button>
    );
  }

  return (
    <Link
      href="/dashboard/sync"
      title={`Node ${net} (${report.rpc_url}) không phản hồi`}
      className="flex w-full items-center gap-1.5 rounded-xl border border-[#AD2417]/40 bg-[#AD2417]/20 px-2.5 py-1.5 text-[11px] font-medium text-rose-200"
    >
      <WifiOff className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} />
      {!compact && <span className="truncate">{net} offline</span>}
    </Link>
  );
}
