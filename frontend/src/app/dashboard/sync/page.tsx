"use client";

import { useState } from "react";
import { CheckCircle2, RefreshCcw, TriangleAlert, WifiOff } from "lucide-react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader, Stat } from "@/components/ui";
import { api, type SyncDrift } from "@/lib/api";
import { friendlyBackendText, isoTime, labelContract, shortAddr } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

const DRIFT_LABEL: Record<string, string> = {
  wrong_chain: "Lệch cấu hình kết nối",
  missing_core_contracts: "Thiếu thành phần hệ thống",
  missing_onchain_token: "Cổ phần chưa đồng bộ trên sổ cái",
  metadata_mismatch: "Hồ sơ pháp lý chưa khớp",
  valuation_mismatch: "Định giá chưa khớp",
  status_mismatch: "Trạng thái dự án chưa khớp",
  sale_cache_mismatch: "Dữ liệu đợt mở bán chưa khớp",
  listing_cache_mismatch: "Dữ liệu lệnh chuyển nhượng chưa khớp",
  kyc_not_whitelisted: "Đã duyệt danh tính nhưng chưa cập nhật quyền",
  whitelisted_without_kyc: "Còn quyền giao dịch nhưng hồ sơ danh tính đã hết hiệu lực",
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
        notify(`Đã cập nhật đồng bộ ${res.reconciled_records} bản ghi`);
      } catch (err) {
        fail(err);
      }
    });

  const fixable = (r?.drifts ?? []).filter((d) => d.fixable).length;

  return (
    <>
      <PageHeader
        title="Kiểm tra đồng bộ dữ liệu"
        subtitle="Đối chiếu dữ liệu hiển thị với sổ cái giao dịch. Thao tác đồng bộ chỉ cập nhật lại dữ liệu hiển thị, không phát sinh giao dịch mới."
        actions={
          <>
            <button className="btn btn-ghost" disabled={!!busy} onClick={() => void report.reload()}>
              <RefreshCcw className="h-3.5 w-3.5" strokeWidth={1.75} /> Kiểm tra lại
            </button>
            {role !== "investor" && (
              <button className="btn" disabled={!!busy || !r || fixable === 0} onClick={() => void reconcile()}>
                {busy === "reconcile" ? "Đang đồng bộ…" : `Đồng bộ dữ liệu (${fixable})`}
              </button>
            )}
          </>
        }
      />
      <div className="mb-5 grid gap-3 sm:grid-cols-4">
        <Stat
          label="Trạng thái đồng bộ"
          value={
            !r ? (
              "…"
            ) : r.status === "SYNCED" ? (
              <span className="inline-flex items-center gap-1.5 text-[#1E6B52]">
                <CheckCircle2 className="h-5 w-5" strokeWidth={1.75} /> Đã đồng bộ
              </span>
            ) : r.status === "OFFLINE" ? (
              <span className="inline-flex items-center gap-1.5 text-[#A63A3A]">
                <WifiOff className="h-5 w-5" strokeWidth={1.75} /> Mất kết nối
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 text-[#8F622C]">
                <TriangleAlert className="h-5 w-5" strokeWidth={1.75} /> Có sai lệch
              </span>
            )
          }
          hint={r ? `Kiểm tra lúc ${isoTime(r.checked_at)}` : undefined}
        />
        <Stat
          label="Kết nối hệ thống"
          value={!r ? "…" : r.status === "OFFLINE" ? "Ngắt kết nối" : "Đang hoạt động"}
          hint={!r ? undefined : r.status === "OFFLINE" ? "Vui lòng kiểm tra dịch vụ" : "Sổ cái phản hồi bình thường"}
        />
        <Stat
          label="Số mục sai lệch"
          value={r ? r.drift_count : "—"}
          hint={fixable > 0 ? `${fixable} mục có thể tự đồng bộ` : "Tất cả dữ liệu đều khớp"}
        />
        <Stat
          label="Cập nhật gần nhất"
          value={lastFix != null ? `${lastFix} bản ghi` : "Chưa chạy"}
          hint="Chỉ đồng bộ lại dữ liệu hiển thị"
        />
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-3">
        <Card className="lg:col-span-2" title={`Danh sách sai lệch (${r?.drift_count ?? 0})`} flush>
          {!r ? (
            <Empty>Đang tải…</Empty>
          ) : r.drifts.length === 0 ? (
            <Empty>Không phát hiện sai lệch dữ liệu</Empty>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Loại sai lệch</th>
                  <th>Đối tượng</th>
                  <th>Dữ liệu hiển thị</th>
                  <th>Dữ liệu sổ cái</th>
                  <th>Hướng xử lý</th>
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
                    <td>{d.fixable ? <Badge tone="info">Tự đồng bộ</Badge> : <Badge tone="warn">Cần kiểm tra thủ công</Badge>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>

        <Card title="Thành phần hệ thống" flush>
          {!r ? (
            <Empty>Đang tải…</Empty>
          ) : (
            <ul className="divide-y divide-[var(--line)]">
              {Object.entries(r.core_contracts).map(([name, c]) => (
                <li key={name} className="flex items-center justify-between gap-3 px-4 py-2.5">
                  <div className="min-w-0">
                    <div className="font-medium">{labelContract(name)}</div>
                    <div className="mono truncate text-xs text-[var(--muted)]" title={c.address ?? ""}>
                      {c.address ? shortAddr(c.address) : "—"}
                    </div>
                  </div>
                  {c.deployed ? <Badge tone="ok">Sẵn sàng</Badge> : <Badge tone="bad">Chưa sẵn sàng</Badge>}
                </li>
              ))}
            </ul>
          )}
          {r?.error && (
            <div className="border-t border-[var(--line)] px-4 py-3 text-xs text-[var(--danger)]">
              {friendlyBackendText(r.error)}
            </div>
          )}
        </Card>
      </div>
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["admin", "compliance", "issuer"]}>
      <SyncPage />
    </AppShell>
  );
}
