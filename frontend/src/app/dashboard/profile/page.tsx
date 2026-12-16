"use client";

import Link from "next/link";
import { FormEvent } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { LinkedWalletsPanel } from "@/components/LinkedWalletsPanel";
import { Badge, Card, Empty, Field, PageHeader } from "@/components/ui";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { useLanguage } from "@/context/LanguageContext";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { isoTime, roleLabel, shortAddr } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

function ProfilePage() {
  const { user, refresh } = useAuth();
  const { role, notify, fail, config } = useShell();
  const { lang, t } = useLanguage();
  const { busy, run } = useBusy();
  const payment = useData(api.paymentConfig, fail).data;
  const receipts = useData(api.receipts, fail).data;

  function onSave(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const email = String(new FormData(e.currentTarget).get("email") || "").trim();
    void run("save", async () => {
      try {
        await api.updateProfile({ email: email || null });
        await refresh();
        notify(email ? t("profile.emailSaved") : t("profile.emailCleared"));
      } catch (err) {
        fail(err);
      }
    });
  }

  if (!user) return null;
  const holdsFunds = role === "issuer" || role === "investor";

  return (
    <>
      <PageHeader
        title={t("profile.title")}
        actions={
          holdsFunds ? (
            <ExportCsvButton
              path="/export/my-activity.csv"
              filename="my-activity.csv"
              label={t("profile.exportActivity")}
              onError={(m) => notify(m, "err")}
            />
          ) : null
        }
      />
      <div className="grid items-start gap-5 lg:grid-cols-3">
        <Card title={t("profile.cardInfo")}>
          {role === "investor" && (
            <div className="mb-3 rounded border border-[var(--line)] bg-[var(--ds-surface,transparent)] p-3 text-[13px]">
              <div className="font-medium">{t("kyc.profile.card")}</div>
              <p className="mt-1 text-[var(--muted)]">{t("kyc.profile.hint")}</p>
              <Link className="btn btn-sm mt-2 inline-flex" href="/dashboard/kyc">
                {t("kyc.profile.open")}
              </Link>
            </div>
          )}
          <dl className="grid gap-3 text-[13px]">
            <div>
              <dt className="label">{t("profile.displayName")}</dt>
              <dd className="font-medium">{user.display_name}</dd>
            </div>
            <div>
              <dt className="label">{t("profile.username")}</dt>
              <dd className="mono">{user.username}</dd>
            </div>
            <div>
              <dt className="label">{t("profile.role")}</dt>
              <dd>
                <Badge tone="info">{roleLabel(role, lang)}</Badge>
              </dd>
            </div>
            <div>
              <dt className="label">{t("profile.wallet")}</dt>
              <dd className="mono break-all">{user.address}</dd>
            </div>
            {user.full_name && (
              <div>
                <dt className="label">{t("profile.kycName")}</dt>
                <dd>{user.full_name}</dd>
              </div>
            )}
            {user.cccd_masked && (
              <div>
                <dt className="label">{t("profile.kycId")}</dt>
                <dd className="mono">{user.cccd_masked}</dd>
              </div>
            )}
            {config && (
              <div>
                <dt className="label">{t("profile.network")}</dt>
                <dd title={config.network_name}>
                  {t("common.demoEnv")}
                  {config.chain_id != null ? ` · ID ${config.chain_id}` : ""}
                </dd>
              </div>
            )}
          </dl>
        </Card>

        <Card title={t("profile.cardEmail")}>
          <form className="grid gap-3" onSubmit={onSave}>
            <Field label={t("profile.emailLabel")}>
              <input
                className="input"
                name="email"
                type="email"
                defaultValue={user.email ?? ""}
                placeholder={t("register.emailPh")}
                disabled={role === "auditor"}
              />
            </Field>
            {role === "auditor" ? (
              <p className="text-xs text-[var(--muted)]">{t("profile.auditorReadOnly")}</p>
            ) : (
              <button className="btn" type="submit" disabled={busy === "save"}>
                {busy === "save" ? t("common.saving") : t("common.save")}
              </button>
            )}
          </form>
          {payment && (
            <div className="mt-4 space-y-1.5 border-t border-[var(--line)] pt-3 text-xs text-[var(--muted)]">
              <div>
                {t("profile.otpWhenBuying")}{" "}
                {payment.otp_required ? <Badge tone="ok">{t("profile.otpOn")}</Badge> : <Badge>{t("profile.otpOff")}</Badge>}
              </div>
              <div>
                {t("profile.emailDelivery")}{" "}
                {payment.smtp ? (
                  <Badge tone="ok">{t("profile.emailSmtp")}</Badge>
                ) : (
                  <Badge tone="warn">{t("profile.emailDemo")}</Badge>
                )}
              </div>
            </div>
          )}
        </Card>

        <Card title={t("profile.cardReceipts")} flush>
          {!receipts ? (
            <Empty>{t("common.loading")}</Empty>
          ) : receipts.length === 0 ? (
            <Empty>{t("profile.noReceipts")}</Empty>
          ) : (
            <ul className="divide-y divide-[var(--line)]">
              {receipts.map((r) => (
                <li key={r.id} className="px-4 py-2.5 text-[13px]">
                  <div className="font-medium">{r.subject}</div>
                  <div className="text-xs text-[var(--muted)]">
                    {isoTime(r.created_at, lang)} · {r.delivery === "smtp" ? t("profile.deliveryEmail") : t("profile.deliveryDemo")}
                    {r.tx_hash ? ` · ${shortAddr(r.tx_hash)}` : ""}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
      {role === "investor" && (
        <div className="mt-5">
          <LinkedWalletsPanel />
        </div>
      )}
    </>
  );
}

export default function Page() {
  return (
    <AppShell>
      <ProfilePage />
    </AppShell>
  );
}
