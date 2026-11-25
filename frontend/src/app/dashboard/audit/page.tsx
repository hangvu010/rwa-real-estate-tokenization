"use client";

import { useMemo, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader } from "@/components/ui";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { api } from "@/lib/api";
import { ROLE_LABEL, isoTime, shortAddr } from "@/lib/format";
import { useData } from "@/lib/useData";

function AuditPage() {
  const { notify, fail } = useShell();
  const rows = useData(() => api.auditLog(500), fail).data;
  const [q, setQ] = useState("");
  const [role, setRole] = useState("");

  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return (rows ?? []).filter(
      (r) =>
        (!role || r.role_label === role) &&
        (!needle ||
          [r.action, r.contract, r.tx_hash, r.username ?? "", r.payload].some((v) => v.toLowerCase().includes(needle)))
    );
  }, [rows, q, role]);

  return (
    <>
      <PageHeader
        title="Nhật ký kiểm toán"
        subtitle="Mọi thao tác ký giao dịch hoặc thay đổi off-chain nhạy cảm (xóa bản nháp, xem CCCD, đồng bộ cache)."
        actions={<ExportCsvButton path="/export/audit.csv" filename="audit.csv" onError={(m) => notify(m, "err")} />}
      />
      <Card
        title={`Bản ghi (${filtered.length})`}
        actions={
          <div className="flex gap-2">
            <select className="input h-8 w-36 text-xs" value={role} onChange={(e) => setRole(e.target.value)}>
              <option value="">Tất cả vai trò</option>
              {Object.entries(ROLE_LABEL).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
            <input className="input h-8 w-56 text-xs" placeholder="Tìm hành động, hợp đồng, tx…" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
        }
        flush
      >
        {!rows ? (
          <Empty>Đang tải…</Empty>
        ) : filtered.length === 0 ? (
          <Empty>Không có bản ghi</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Thời điểm</th>
                <th>Người thực hiện</th>
                <th>Hành động</th>
                <th>Hợp đồng</th>
                <th>Tx</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((r) => (
                <tr key={r.id}>
                  <td className="whitespace-nowrap text-[13px]">{isoTime(r.created_at)}</td>
                  <td>
                    <div className="font-medium">{r.username ?? "—"}</div>
                    <div className="text-xs text-[var(--muted)]">{ROLE_LABEL[r.role_label] ?? r.role_label}</div>
                  </td>
                  <td>
                    <span className="mono font-semibold" data-no-i18n="true">
                      {r.action}
                    </span>
                    {r.payload && r.payload !== "{}" && (
                      <div className="mono max-w-[360px] truncate text-[var(--muted)]" title={r.payload} data-no-i18n="true">
                        {r.payload}
                      </div>
                    )}
                  </td>
                  <td>{r.contract === "off-chain" ? <Badge tone="warn">off-chain</Badge> : <span className="mono">{r.contract}</span>}</td>
                  <td className="mono" title={r.tx_hash}>
                    {r.tx_hash ? shortAddr(r.tx_hash) : "—"}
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

export default function Page() {
  return (
    <AppShell allow={["admin", "compliance"]}>
      <AuditPage />
    </AppShell>
  );
}
