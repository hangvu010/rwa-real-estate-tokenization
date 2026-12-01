"use client";

import { FormEvent } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field, PageHeader } from "@/components/ui";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ROLE_LABEL, friendlyBackendText, isoTime, shortAddr } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

function ProfilePage() {
  const { user, refresh } = useAuth();
  const { role, notify, fail, config } = useShell();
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
        notify(email ? "Đã lưu email: giao dịch mua sẽ yêu cầu mã xác thực 6 số" : "Đã xóa email");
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
        title="Hồ sơ cá nhân"
        actions={
          holdsFunds ? (
            <ExportCsvButton path="/export/my-activity.csv" filename="my-activity.csv" label="Xuất lịch sử giao dịch" onError={(m) => notify(m, "err")} />
          ) : null
        }
      />
      <div className="grid items-start gap-5 lg:grid-cols-3">
        <Card title="Thông tin tài khoản">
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
              <dt className="label">Mã ví giao dịch</dt>
              <dd className="mono break-all">{user.address}</dd>
            </div>
            {user.full_name && (
              <div>
                <dt className="label">Họ tên xác minh</dt>
                <dd>{user.full_name}</dd>
              </div>
            )}
            {user.cccd_masked && (
              <div>
                <dt className="label">Số CCCD (đã mã hóa)</dt>
                <dd className="mono">{user.cccd_masked}</dd>
              </div>
            )}
            {config && (
              <div>
                <dt className="label">Trạng thái hệ thống</dt>
                <dd>
                  <Badge tone="ok">Đang hoạt động</Badge>
                </dd>
              </div>
            )}
          </dl>
        </Card>

        <Card title="Email & bảo mật thanh toán">
          <form className="grid gap-3" onSubmit={onSave}>
            <Field label="Email nhận mã xác thực & biên nhận">
              <input className="input" name="email" type="email" defaultValue={user.email ?? ""} placeholder="ban@example.com" />
            </Field>
            <button className="btn" type="submit" disabled={busy === "save"}>
              {busy === "save" ? "Đang lưu…" : "Lưu thay đổi"}
            </button>
          </form>
          {payment && (
            <div className="mt-4 space-y-1.5 border-t border-[var(--line)] pt-3 text-xs text-[var(--muted)]">
              <div>
                Xác thực 2 lớp khi mua:{" "}
                {payment.otp_required ? <Badge tone="ok">Đang bật</Badge> : <Badge>Đang tắt</Badge>}
              </div>
              <div>
                Hình thức gửi mã:{" "}
                {payment.smtp ? <Badge tone="ok">Gửi qua email</Badge> : <Badge tone="warn">Chế độ dùng thử (hiển thị trực tiếp)</Badge>}
              </div>
            </div>
          )}
        </Card>

        <Card title="Biên nhận thanh toán" flush>
          {!receipts ? (
            <Empty>Đang tải…</Empty>
          ) : receipts.length === 0 ? (
            <Empty>Chưa có biên nhận nào</Empty>
          ) : (
            <ul className="divide-y divide-[var(--line)]">
              {receipts.map((r) => (
                <li key={r.id} className="px-4 py-2.5 text-[13px]">
                  <div className="font-medium">{friendlyBackendText(r.subject)}</div>
                  <div className="text-xs text-[var(--muted)]">
                    {isoTime(r.created_at)} · {r.delivery === "smtp" ? "đã gửi qua email" : "lưu ở chế độ dùng thử"}
                    {r.tx_hash ? ` · mã GD ${shortAddr(r.tx_hash)}` : ""}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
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
