"use client";

import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader, Who } from "@/components/ui";
import { api, type RoleRow } from "@/lib/api";
import { ROLE_LABEL } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

type Managed = "issuer" | "compliance";

function RolesPage() {
  const { notify, fail } = useShell();
  const { data, reload } = useData(api.adminRoles, fail);
  const { busy, run } = useBusy();

  const toggle = (row: RoleRow, role: Managed) =>
    run(`${row.id}-${role}`, async () => {
      const has = row.roles[role];
      try {
        if (has) await api.revokeRole(row.id, role);
        else await api.grantRole(row.id, role);
        notify(`${has ? "Đã thu hồi" : "Đã cấp"} quyền ${ROLE_LABEL[role]} · ${row.display_name}`);
        await reload();
      } catch (e) {
        fail(e);
      }
    });

  const cell = (row: RoleRow, role: Managed) => {
    if (row.roles.admin) return <span className="text-[var(--muted)]">—</span>;
    const has = row.roles[role];
    const key = `${row.id}-${role}`;
    return (
      <div className="flex items-center gap-2">
        {has ? <Badge tone="ok">Có</Badge> : <Badge>Không</Badge>}
        <button
          className={has ? "btn btn-danger btn-sm" : "btn btn-ghost btn-sm"}
          disabled={busy === key}
          onClick={() => void toggle(row, role)}
        >
          {busy === key ? "…" : has ? "Thu hồi" : "Cấp"}
        </button>
      </div>
    );
  };

  return (
    <>
      <PageHeader title="Quản lý vai trò" subtitle="Cấp / thu hồi vai trò on-chain (AccessControl). Đóng băng và chuyển cưỡng chế chỉ thuộc COMPLIANCE_ROLE, không thuộc Admin." />
      <Card flush>
        {!data ? (
          <Empty>Đang tải…</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Ví</th>
                <th>Tài khoản</th>
                <th>Quản trị</th>
                <th>Phát hành</th>
                <th>Tuân thủ</th>
              </tr>
            </thead>
            <tbody>
              {data.map((row) => (
                <tr key={row.id}>
                  <td>
                    <Who name={row.display_name} address={row.address} />
                  </td>
                  <td>{ROLE_LABEL[row.role_label] ?? row.role_label}</td>
                  <td>{row.roles.admin ? <Badge tone="ok">Có</Badge> : <Badge>Không</Badge>}</td>
                  <td>{cell(row, "issuer")}</td>
                  <td>{cell(row, "compliance")}</td>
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
    <AppShell allow={["admin"]}>
      <RolesPage />
    </AppShell>
  );
}
