"use client";

import { useState } from "react";
import { CheckCircle2, RefreshCcw, TriangleAlert, WifiOff } from "lucide-react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader, Stat } from "@/components/ui";
import { api, type SyncDrift } from "@/lib/api";
import { isoTime, shortAddr } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

const DRIFT_LABEL: Record<string, string> = {
  wrong_chain: "Sai chain id",
  missing_core_contracts: "Thiếu hợp đồng lõi",
  missing_onchain_token: "Token không tồn tại on-chain",
  metadata_mismatch: "Metadata (URI/hash) lệch",
  valuation_mismatch: "Định giá lệch",
  status_mismatch: "Trạng thái lệch",
  sale_cache_mismatch: "Cache đợt bán lệch",
  listing_cache_mismatch: "Cache lệnh thị trường lệch",
  kyc_not_whitelisted: "KYC duyệt nhưng chưa whitelist",
  whitelisted_without_kyc: "Whitelist nhưng KYC không còn hiệu lực",
  inspect_incomplete: "Kiểm tra chưa hoàn tất (quá thời gian)",
};

function show(v: unknown): string {
  if (v == null) return "—";
  if (typeof v === "string") return v.startsWith("0x") && v.length > 20 ? shortAddr(v) : v;
  return JSON.stringify(v);
}

function SyncPage() {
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
        notify(`Đã đồng bộ ${res.reconciled_records} bản ghi cache từ chain`);
      } catch (err) {
        fail(err);
      }
    });

  const fixable = (r?.drifts ?? []).filter((d) => d.fixable).length;

  return (
    <>
      <PageHeader
        title="Đồng bộ Chain – DB"
        subtitle="So sánh cache trong cơ sở dữ liệu với trạng thái on-chain. Đồng bộ chỉ ghi lại cache, không gửi giao dịch."
        actions={
          <>
            <button className="btn btn-ghost" disabled={!!busy} onClick={() => void report.reload()}>
              <RefreshCcw className="h-3.5 w-3.5" strokeWidth={1.75} /> Kiểm tra lại
            </button>
            {["admin", "compliance", "issuer"].includes(role) && (
              <button className="btn" disabled={!!busy || !r || fixable === 0} onClick={() => void reconcile()}>
                {busy === "reconcile" ? "Đang đồng bộ…" : `Đồng bộ cache (${fixable})`}
              </button>
            )}
          </>
        }
      />
      <div className="mb-5 grid gap-3 sm:grid-cols-4">
        <Stat
          label="Trạng thái"
          value={
            !r ? (
              "…"
            ) : r.status === "SYNCED" ? (
              <span className="inline-flex items-center gap-1.5 text-[#0D6A5B]">
                <CheckCircle2 className="h-5 w-5" strokeWidth={1.75} /> Đồng bộ
              </span>
            ) : r.status === "OFFLINE" ? (
              <span className="inline-flex items-center gap-1.5 text-[#AD2417]">
                <WifiOff className="h-5 w-5" strokeWidth={1.75} /> Mất kết nối
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 text-[#8A5300]">
                <TriangleAlert className="h-5 w-5" strokeWidth={1.75} /> Có sai lệch
              </span>
            )
          }
          hint={r ? `Kiểm tra lúc ${isoTime(r.checked_at)}` : undefined}
        />
        <Stat label="Mạng" value={r ? (r.chain === "besu" ? "Besu QBFT" : "Anvil") : "…"} hint={r?.rpc_url} />
        <Stat
          label="Chain id"
          value={r?.chain_id ?? "—"}
          hint={r?.expected_chain_id != null ? `Kỳ vọng ${r.expected_chain_id}` : undefined}
        />
        <Stat label="Block" value={r?.block_number != null ? `#${r.block_number}` : "—"} hint={lastFix != null ? `Lần đồng bộ gần nhất: ${lastFix} bản ghi` : undefined} />
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-3">
        <Card className="lg:col-span-2" title={`Sai lệch (${r?.drift_count ?? 0})`} flush>
          {!r ? (
            <Empty>Đang tải…</Empty>
          ) : r.drifts.length === 0 ? (
            <Empty>Không có sai lệch giữa DB và chain</Empty>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Loại</th>
                  <th>Đối tượng</th>
                  <th>DB</th>
                  <th>On-chain</th>
                  <th>Xử lý</th>
                </tr>
              </thead>
              <tbody>
                {r.drifts.map((d: SyncDrift, i) => (
                  <tr key={`${d.type}-${d.entity}-${i}`}>
                    <td className="font-medium">{DRIFT_LABEL[d.type] ?? d.type}</td>
                    <td className="text-[13px]">{d.entity}</td>
                    <td className="mono max-w-[180px] truncate" title={show(d.db_value)} data-no-i18n="true">
                      {show(d.db_value)}
                    </td>
                    <td className="mono max-w-[180px] truncate" title={show(d.onchain_value)} data-no-i18n="true">
                      {show(d.onchain_value)}
                    </td>
                    <td>{d.fixable ? <Badge tone="info">Tự đồng bộ</Badge> : <Badge tone="warn">Cần người xử lý</Badge>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>

        <Card title="Hợp đồng lõi" flush>
          {!r ? (
            <Empty>Đang tải…</Empty>
          ) : (
            <ul className="divide-y divide-[var(--line)]">
              {Object.entries(r.core_contracts).map(([name, c]) => (
                <li key={name} className="flex items-center justify-between gap-3 px-4 py-2.5">
                  <div className="min-w-0">
                    <div className="font-medium">{name}</div>
                    <div className="mono truncate text-[var(--muted)]" title={c.address ?? ""}>
                      {c.address ?? "—"}
                    </div>
                  </div>
                  {c.deployed ? <Badge tone="ok">Có code</Badge> : <Badge tone="bad">Thiếu</Badge>}
                </li>
              ))}
            </ul>
          )}
          {r?.error && <div className="border-t border-[var(--line)] px-4 py-3 text-xs text-[var(--danger)]">{r.error}</div>}
        </Card>
      </div>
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
