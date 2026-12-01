"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { RefreshCw, WifiOff } from "lucide-react";
import { api, type SyncReport } from "@/lib/api";

const CAN_RECONCILE = ["admin", "compliance", "issuer"];

/** Sidebar chip: data sync status, wired to /system/sync-status. */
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

  if (report.status === "SYNCED") {
    return (
      <Link
        href="/dashboard/sync"
        title="Dữ liệu hệ thống đã đồng bộ đầy đủ"
        className={`flex w-full items-center ${compact ? "justify-center" : "justify-between"} gap-2 rounded-xl border border-[#F4F1EA]/10 bg-[#F4F1EA]/[0.05] px-2.5 py-1.5 text-[11px] text-[#F4F1EA]/80 transition-colors hover:bg-[#F4F1EA]/[0.1]`}
      >
        <span className="inline-flex items-center gap-1.5 truncate">
          <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400" />
          {!compact && <span className="truncate font-medium text-[#F4F1EA]">Dữ liệu đồng bộ</span>}
        </span>
      </Link>
    );
  }

  if (report.status === "DRIFT_DETECTED" && !report.drifts.some((d) => d.fixable)) {
    return (
      <Link
        href="/dashboard/sync"
        title={`${report.drift_count} mục cần kiểm tra lại`}
        className="flex w-full items-center gap-1.5 rounded-xl border border-[#B8844A]/35 bg-[#B8844A]/20 px-2.5 py-1.5 text-[11px] font-medium text-[#EED7B2] transition-colors hover:bg-[#B8844A]/30"
      >
        <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-[#D7BC8D]" />
        {!compact && <span className="truncate">Cần kiểm tra ({report.drift_count})</span>}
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
        title={`Phát hiện ${report.drift_count} sai lệch dữ liệu. Nhấn để cập nhật đồng bộ.`}
        className="flex w-full items-center justify-between gap-1.5 rounded-xl border border-[#B8844A]/35 bg-[#B8844A]/20 px-2.5 py-1.5 text-[11px] font-medium text-[#EED7B2] transition-colors hover:bg-[#B8844A]/30 cursor-pointer"
      >
        <span className="inline-flex items-center gap-1.5 truncate">
          {syncing ? (
            <RefreshCw className="h-3.5 w-3.5 shrink-0 animate-spin" strokeWidth={1.75} />
          ) : (
            <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-[#D7BC8D]" />
          )}
          {!compact && <span className="truncate">{syncing ? "Đang đồng bộ..." : `Lệch dữ liệu (${report.drift_count})`}</span>}
        </span>
      </button>
    );
  }

  return (
    <Link
      href="/dashboard/sync"
      title="Hệ thống sổ cái tạm thời không phản hồi"
      className="flex w-full items-center gap-1.5 rounded-xl border border-[#A63A3A]/40 bg-[#A63A3A]/20 px-2.5 py-1.5 text-[11px] font-medium text-rose-200"
    >
      <WifiOff className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} />
      {!compact && <span className="truncate">Mất kết nối hệ thống</span>}
    </Link>
  );
}
