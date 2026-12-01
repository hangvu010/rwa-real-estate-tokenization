"use client";

import { useMemo, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader } from "@/components/ui";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { api } from "@/lib/api";
import { ROLE_LABEL, isoTime, labelAuditAction, labelContract, shortAddr } from "@/lib/format";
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
          [
            r.action,
            labelAuditAction(r.action),
            r.contract,
            labelContract(r.contract),
            r.tx_hash,
            r.username ?? "",
            r.payload,
          ].some((v) => v.toLowerCase().includes(needle))),
    );
  }, [rows, q, role]);

  return (
    <>
      <PageHeader
        title="Lịch sử hoạt động"
        subtitle="Ghi nhận toàn bộ giao dịch và thao tác quan trọng trong hệ thống (như xóa bản nháp, xem số CCCD, đồng bộ dữ liệu)."
        actions={<ExportCsvButton path="/export/audit.csv" filename="audit.csv" onError={(m) => notify(m, "err")} />}
      />
      <Card
        title={`Bản ghi (${filtered.length})`}
        actions={
          <div className="flex gap-2">
            <select className="input h-8 w-40 text-xs" value={role} onChange={(e) => setRole(e.target.value)}>
              <option value="">Tất cả vai trò</option>
              {Object.entries(ROLE_LABEL).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
            <input
              className="input h-8 w-60 text-xs"
              placeholder="Tìm thao tác, người thực hiện, mã…"
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
          </div>
        }
        flush
      >
        {!rows ? (
          <Empty>Đang tải…</Empty>
        ) : filtered.length === 0 ? (
          <Empty>Không có bản ghi nào</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Thời điểm</th>
                <th>Người thực hiện</th>
                <th>Thao tác</th>
                <th>Phạm vi</th>
                <th>Mã giao dịch</th>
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
                    <div className="font-medium">{labelAuditAction(r.action)}</div>
                    {r.payload && r.payload !== "{}" && (
                      <details className="mt-0.5 text-[11px] text-[var(--muted)]">
                        <summary className="cursor-pointer font-medium text-[#B8844A] hover:text-[#1B2A24]">
                          Xem thông tin đối chiếu
                        </summary>
                        <div className="mono mt-1 max-w-[360px] break-all rounded bg-[#FAF8F4] px-2 py-1 text-[11px]" data-no-i18n="true">
                          {r.payload}
                        </div>
                      </details>
                    )}
                  </td>
                  <td>
                    {r.contract === "off-chain" ? (
                      <Badge tone="warn">Nội bộ</Badge>
                    ) : (
                      <span className="text-[13px]">{labelContract(r.contract)}</span>
                    )}
                  </td>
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
