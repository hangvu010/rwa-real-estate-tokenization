"use client";

import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader, Who } from "@/components/ui";
import { useLanguage } from "@/context/LanguageContext";
import { api, type ManagedRole, type RoleRow } from "@/lib/api";
import { ROLE_LABEL, pct } from "@/lib/format";
import { FormEvent } from "react";
import { useBusy, useData } from "@/lib/useData";

type OnchainManaged = "issuer" | "compliance";
type AppManaged = "appraiser" | "property_manager" | "auditor";
const APP_ROLES: AppManaged[] = ["appraiser", "property_manager", "auditor"];

function RolesPage() {
  const { notify, fail } = useShell();
  const { t } = useLanguage();
  const { data, reload } = useData(api.adminRoles, fail);
  const fee = useData(api.marketFee, fail);
  const { busy, run } = useBusy();

  const saveFee = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const bps = Number(new FormData(e.currentTarget).get("fee_bps"));
    void run("fee", async () => {
      try {
        await api.setMarketFee(bps);
        notify(`Phí sàn mới: ${pct(bps)} (áp dụng cho lệnh niêm yết từ giờ)`);
        await fee.reload();
      } catch (err) {
        fail(err);
      }
    });
  };

  const toggle = (row: RoleRow, role: ManagedRole, has: boolean) =>
    run(`${row.id}-${role}`, async () => {
      try {
        if (has) await api.revokeRole(row.id, role);
        else await api.grantRole(row.id, role);
        notify(`${has ? "Đã thu hồi" : "Đã cấp"} quyền ${ROLE_LABEL[role]} · ${row.display_name}`);
        await reload();
      } catch (e) {
        fail(e);
      }
    });

  const cell = (row: RoleRow, role: OnchainManaged) => {
    if (row.roles.admin) return <span className="text-[var(--muted)]">—</span>;
    const has = row.roles[role];
    if (!has && APP_ROLES.includes(row.role_label as AppManaged)) {
      return (
        <span className="text-xs text-[var(--muted)]" title={t("roles.admin.revokeAppFirst", "Thu hồi vai trò ứng dụng trước")}>
          {t("roles.admin.appRoleLocked", "Đang giữ vai trò ứng dụng")}
        </span>
      );
    }
    const key = `${row.id}-${role}`;
    return (
      <div className="flex items-center gap-2">
        {has ? <Badge tone="ok">{t("roles.admin.yes", "Có")}</Badge> : <Badge>{t("roles.admin.no", "Không")}</Badge>}
        <button
          className={has ? "btn btn-danger btn-sm" : "btn btn-ghost btn-sm"}
          disabled={busy === key}
          onClick={() => void toggle(row, role, has)}
        >
          {busy === key ? "…" : has ? t("roles.admin.revoke", "Thu hồi") : t("roles.admin.grant", "Cấp")}
        </button>
      </div>
    );
  };

  const appCell = (row: RoleRow, role: AppManaged) => {
    if (row.roles.admin || row.role_label === "admin") return <span className="text-[var(--muted)]">—</span>;
    const holdsOnchain =
      row.roles.issuer ||
      row.roles.compliance ||
      row.role_label === "issuer" ||
      row.role_label === "compliance";
    if (holdsOnchain) {
      return (
        <span className="text-xs text-[var(--muted)]" title={t("roles.admin.revokeOnchainFirst", "Thu hồi vai trò on-chain trước")}>
          {t("roles.admin.onchainLocked", "Đang giữ quyền on-chain")}
        </span>
      );
    }
    const has = row.role_label === role;
    const key = `${row.id}-${role}`;
    return (
      <div className="flex items-center gap-2">
        {has ? <Badge tone="ok">{t("roles.admin.yes", "Có")}</Badge> : <Badge>{t("roles.admin.no", "Không")}</Badge>}
        <button
          className={has ? "btn btn-danger btn-sm" : "btn btn-ghost btn-sm"}
          disabled={busy === key}
          onClick={() => void toggle(row, role, has)}
        >
          {busy === key ? "…" : has ? t("roles.admin.revoke", "Thu hồi") : t("roles.admin.grant", "Cấp")}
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
      <Card title={t("roles.admin.appRolesTitle", "Vai trò ứng dụng (nghiệp vụ)")} className="mt-5" flush>
        {!data ? (
          <Empty>Đang tải…</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>{t("roles.admin.col.wallet", "Ví")}</th>
                <th>{t("roles.admin.currentRole", "Vai trò hiện tại")}</th>
                <th>{t("roles.role.appraiser", ROLE_LABEL.appraiser)}</th>
                <th>{t("roles.role.property_manager", ROLE_LABEL.property_manager)}</th>
                <th>{t("roles.role.auditor", ROLE_LABEL.auditor)}</th>
              </tr>
            </thead>
            <tbody>
              {data.map((row) => (
                <tr key={`app-${row.id}`}>
                  <td>
                    <Who name={row.display_name} address={row.address} />
                  </td>
                  <td>
                    <Badge tone={APP_ROLES.includes(row.role_label as AppManaged) ? "info" : "plain"}>
                      {ROLE_LABEL[row.role_label] ?? row.role_label}
                    </Badge>
                  </td>
                  <td>{appCell(row, "appraiser")}</td>
                  <td>{appCell(row, "property_manager")}</td>
                  <td>{appCell(row, "auditor")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <Card title="Phí sàn thứ cấp" className="mt-5">
        {!fee.data ? (
          <Empty>Đang tải…</Empty>
        ) : (
          <form className="flex flex-wrap items-end gap-3" onSubmit={saveFee}>
            <label className="grid gap-1 text-[13px]">
              <span className="label">Phí (bps, tối đa {fee.data.max_fee_bps})</span>
              <input
                key={fee.data.fee_bps}
                className="input w-32"
                name="fee_bps"
                type="number"
                min={0}
                max={fee.data.max_fee_bps}
                step={1}
                required
                defaultValue={fee.data.fee_bps}
              />
            </label>
            <button className="btn btn-sm h-9" type="submit" disabled={busy === "fee"}>
              {busy === "fee" ? "…" : "Lưu"}
            </button>
            <p className="basis-full text-[12px] text-[var(--muted)]">
              Hiện {pct(fee.data.fee_bps)}, trả cho ví <span className="mono">{fee.data.fee_recipient}</span>. Lệnh đang
              mở giữ mức phí lúc niêm yết.
            </p>
          </form>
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
