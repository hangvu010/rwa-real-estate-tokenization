"use client";

import { FormEvent } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader, Who } from "@/components/ui";
import { useLanguage, type TranslateParams } from "@/context/LanguageContext";
import { api, type ManagedRole, type RoleRow } from "@/lib/api";
import { useBusy, useData } from "@/lib/useData";

type TFn = (key: string, paramsOrFallback?: string | TranslateParams, fallback?: string) => string;

type OnchainManaged = "issuer" | "compliance";
type AppManaged = "appraiser" | "property_manager" | "auditor";
const APP_ROLES: AppManaged[] = ["appraiser", "property_manager", "auditor"];

function roleText(role: string, t: TFn): string {
  const known = ["admin", "compliance", "issuer", "investor", "appraiser", "property_manager", "auditor"];
  return known.includes(role) ? t(`admin.role.${role}`) : role;
}

function formatPct(bps: number, lang: string): string {
  return `${(bps / 100).toLocaleString(lang === "en" ? "en-US" : "vi-VN", { maximumFractionDigits: 2 })}%`;
}

function RolesPage() {
  const { notify, fail } = useShell();
  const { t, lang } = useLanguage();
  const { data, reload } = useData(api.adminRoles, fail);
  const fee = useData(api.marketFee, fail);
  const { busy, run } = useBusy();

  const saveFee = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const bps = Number(new FormData(e.currentTarget).get("fee_bps"));
    void run("fee", async () => {
      try {
        await api.setMarketFee(bps);
        notify(t("admin.roles.feeSaved", { pct: formatPct(bps, lang) }));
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
        notify(
          has
            ? t("admin.roles.notifyRevoked", { role: roleText(role, t), name: row.display_name })
            : t("admin.roles.notifyGranted", { role: roleText(role, t), name: row.display_name }),
        );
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
        <span className="text-xs text-[var(--muted)]" title={t("admin.roles.revokeAppFirst")}>
          {t("admin.roles.appLocked")}
        </span>
      );
    }
    const key = `${row.id}-${role}`;
    return (
      <div className="flex items-center gap-2">
        {has ? <Badge tone="ok">{t("admin.yes")}</Badge> : <Badge>{t("admin.no")}</Badge>}
        <button
          className={has ? "btn btn-danger btn-sm" : "btn btn-ghost btn-sm"}
          disabled={busy === key}
          onClick={() => void toggle(row, role, has)}
        >
          {busy === key ? "…" : has ? t("admin.roles.revoke") : t("admin.roles.grant")}
        </button>
      </div>
    );
  };

  const appCell = (row: RoleRow, role: AppManaged) => {
    if (row.roles.admin || row.role_label === "admin") return <span className="text-[var(--muted)]">—</span>;
    const holdsCore =
      row.roles.issuer ||
      row.roles.compliance ||
      row.role_label === "issuer" ||
      row.role_label === "compliance";
    if (holdsCore) {
      return (
        <span className="text-xs text-[var(--muted)]" title={t("admin.roles.revokeCoreFirst")}>
          {t("admin.roles.coreLocked")}
        </span>
      );
    }
    const has = row.role_label === role;
    const key = `${row.id}-${role}`;
    return (
      <div className="flex items-center gap-2">
        {has ? <Badge tone="ok">{t("admin.yes")}</Badge> : <Badge>{t("admin.no")}</Badge>}
        <button
          className={has ? "btn btn-danger btn-sm" : "btn btn-ghost btn-sm"}
          disabled={busy === key}
          onClick={() => void toggle(row, role, has)}
        >
          {busy === key ? "…" : has ? t("admin.roles.revoke") : t("admin.roles.grant")}
        </button>
      </div>
    );
  };

  return (
    <>
      <PageHeader title={t("admin.roles.title")} subtitle={t("admin.roles.subtitle")} />
      <Card title={t("admin.roles.coreTitle")} flush>
        {!data ? (
          <Empty>{t("admin.loading")}</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>{t("admin.roles.col.wallet")}</th>
                <th>{t("admin.roles.col.account")}</th>
                <th>{t("admin.roles.col.admin")}</th>
                <th>{t("admin.roles.col.issuer")}</th>
                <th>{t("admin.roles.col.compliance")}</th>
              </tr>
            </thead>
            <tbody>
              {data.map((row) => (
                <tr key={row.id}>
                  <td>
                    <Who name={row.display_name} address={row.address} />
                  </td>
                  <td>{roleText(row.role_label, t)}</td>
                  <td>{row.roles.admin ? <Badge tone="ok">{t("admin.yes")}</Badge> : <Badge>{t("admin.no")}</Badge>}</td>
                  <td>{cell(row, "issuer")}</td>
                  <td>{cell(row, "compliance")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <Card title={t("admin.roles.appTitle")} className="mt-5" flush>
        {!data ? (
          <Empty>{t("admin.loading")}</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>{t("admin.roles.col.wallet")}</th>
                <th>{t("admin.roles.col.account")}</th>
                <th>{t("admin.role.appraiser")}</th>
                <th>{t("admin.role.property_manager")}</th>
                <th>{t("admin.role.auditor")}</th>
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
                      {roleText(row.role_label, t)}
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
      <Card title={t("admin.roles.feeTitle")} className="mt-5">
        {!fee.data ? (
          <Empty>{t("admin.loading")}</Empty>
        ) : (
          <form className="flex flex-wrap items-end gap-3" onSubmit={saveFee}>
            <label className="grid gap-1 text-[13px]">
              <span className="label">{t("admin.roles.feeLabel", { max: fee.data.max_fee_bps })}</span>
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
              {busy === "fee" ? "…" : t("admin.save")}
            </button>
            <p className="basis-full text-[12px] text-[var(--muted)]">
              {t("admin.roles.feeCurrent", { pct: formatPct(fee.data.fee_bps, lang) })}
            </p>
            <details className="basis-full text-[12px] text-[var(--muted)]">
              <summary className="cursor-pointer select-none">{t("admin.techDetails")}</summary>
              <div className="mt-1">
                {t("admin.roles.feeRecipient")}: <span className="mono">{fee.data.fee_recipient}</span>
              </div>
            </details>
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
