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
import { ROLE_LABEL, isoTime, shortAddr } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

function ProfilePage() {
  const { user, refresh } = useAuth();
  const { role, notify, fail, config } = useShell();
  const { t } = useLanguage();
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
        notify(email ? "Đã lưu email: giao dịch mua sẽ cần OTP" : "Đã xóa email");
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
        title="Hồ sơ tài khoản"
        actions={
          holdsFunds ? (
            <ExportCsvButton path="/export/my-activity.csv" filename="my-activity.csv" label="Xuất lịch sử giao dịch" onError={(m) => notify(m, "err")} />
          ) : null
        }
      />
      <div className="grid items-start gap-5 lg:grid-cols-3">
        <Card title="Thông tin">
          {role === "investor" && (
            <div className="mb-3 rounded border border-[var(--line)] bg-[var(--ds-surface,transparent)] p-3 text-[13px]">
              <div className="font-medium">{t("kyc.profile.card", "Onboarding KYC")}</div>
              <p className="mt-1 text-[var(--muted)]">
                {t("kyc.profile.hint", "Hoàn tất wizard 5 bước: hồ sơ, giấy tờ, selfie, bảng hỏi, ví.")}
              </p>
              <Link className="btn btn-sm mt-2 inline-flex" href="/dashboard/kyc">
                {t("kyc.profile.open", "Mở wizard KYC")}
              </Link>
            </div>
          )}
          <dl className="grid gap-3 text-[13px]">
            <div>
              <dt className="label">Tên hiển thị</dt>
              <dd className="font-medium">{user.display_name}</dd>
            </div>
            <div>
              <dt className="label">Tên đăng nhập</dt>
              <dd className="mono">{user.username}</dd>
            </div>
            <div>
              <dt className="label">Vai trò</dt>
              <dd>
                <Badge tone="info">{ROLE_LABEL[role]}</Badge>
              </dd>
            </div>
            <div>
              <dt className="label">Ví</dt>
              <dd className="mono break-all">{user.address}</dd>
            </div>
            {user.full_name && (
              <div>
                <dt className="label">Họ tên KYC</dt>
                <dd>{user.full_name}</dd>
              </div>
            )}
            {user.cccd_masked && (
              <div>
                <dt className="label">CCCD (đã mã hóa)</dt>
                <dd className="mono">{user.cccd_masked}</dd>
              </div>
            )}
            {config && (
              <div>
                <dt className="label">Mạng</dt>
                <dd>
                  {config.network_name}
                  {config.chain_id != null ? ` · chainId ${config.chain_id}` : ""}
                </dd>
              </div>
            )}
          </dl>
        </Card>

        <Card title="Email & xác thực thanh toán">
          <form className="grid gap-3" onSubmit={onSave}>
            <Field label="Email">
              <input className="input" name="email" type="email" defaultValue={user.email ?? ""} placeholder="ban@example.com" disabled={role === "auditor"} />
            </Field>
            {role === "auditor" ? (
              <p className="text-xs text-[var(--muted)]">Tài khoản kiểm toán chỉ có quyền đọc, không thể cập nhật email.</p>
            ) : (
              <button className="btn" type="submit" disabled={busy === "save"}>
                {busy === "save" ? "Đang lưu…" : "Lưu"}
              </button>
            )}
          </form>
          {payment && (
            <div className="mt-4 space-y-1.5 border-t border-[var(--line)] pt-3 text-xs text-[var(--muted)]">
              <div>
                OTP khi mua:{" "}
                {payment.otp_required ? <Badge tone="ok">Bật</Badge> : <Badge>Tắt</Badge>} (chế độ {payment.otp_mode})
              </div>
              <div>
                Gửi email: {payment.smtp ? <Badge tone="ok">SMTP</Badge> : <Badge tone="warn">Lab (không gửi thật, ghi log)</Badge>}
              </div>
            </div>
          )}
        </Card>

        <Card title="Biên nhận thanh toán" flush>
          {!receipts ? (
            <Empty>Đang tải…</Empty>
          ) : receipts.length === 0 ? (
            <Empty>Chưa có biên nhận</Empty>
          ) : (
            <ul className="divide-y divide-[var(--line)]">
              {receipts.map((r) => (
                <li key={r.id} className="px-4 py-2.5 text-[13px]">
                  <div className="font-medium">{r.subject}</div>
                  <div className="text-xs text-[var(--muted)]">
                    {isoTime(r.created_at)} · {r.delivery === "smtp" ? "đã gửi email" : "lab (log)"}
                    {r.tx_hash ? ` · tx ${shortAddr(r.tx_hash)}` : ""}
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
