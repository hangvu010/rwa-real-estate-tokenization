"use client";

import { CheckCheck, Trash2 } from "lucide-react";
import { AppShell, useShell } from "@/components/AppShell";
import { Card, Empty, PageHeader } from "@/components/ui";
import { formatNotifTime, notificationIcon, pingNotifications } from "@/components/ui/NotificationBell";
import { useLanguage } from "@/context/LanguageContext";
import { api } from "@/lib/api";
import { formatNotificationText, shortAddr } from "@/lib/format";
import { useData } from "@/lib/useData";

function NotificationsPage() {
  const { notify, fail } = useShell();
  const { lang } = useLanguage();
  const list = useData(() => api.notifications(100), fail);
  const d = list.data;

  const markAll = async () => {
    try {
      await api.readAllNotifications();
      pingNotifications();
      await list.reload();
    } catch (err) {
      fail(err);
    }
  };

  const clearAll = async () => {
    try {
      await api.clearNotifications();
      pingNotifications();
      notify("Đã xóa tất cả thông báo");
      await list.reload();
    } catch (err) {
      fail(err);
    }
  };

  const markOne = async (id: number) => {
    await api.readNotification(id).catch(() => undefined);
    pingNotifications();
    await list.reload();
  };

  return (
    <>
      <PageHeader
        title="Thông báo"
        subtitle="Cập nhật về xác minh danh tính, trạng thái tài khoản, giao dịch, cổ tức và định giá liên quan đến tài khoản của bạn."
        actions={
          d && d.items.length > 0 ? (
            <div className="flex flex-wrap items-center gap-2">
              {d.unread_count > 0 && (
                <button className="btn btn-ghost" onClick={() => void markAll()}>
                  <CheckCheck className="h-3.5 w-3.5" strokeWidth={1.75} /> Đánh dấu đã đọc ({d.unread_count})
                </button>
              )}
              <button className="btn btn-danger" onClick={() => void clearAll()}>
                <Trash2 className="h-3.5 w-3.5" strokeWidth={1.75} /> Xóa thông báo
              </button>
            </div>
          ) : null
        }
      />
      <Card flush>
        {!d ? (
          <Empty>Đang tải…</Empty>
        ) : d.items.length === 0 ? (
          <Empty>Chưa có thông báo nào cho tài khoản này.</Empty>
        ) : (
          <ul className="divide-y divide-[var(--line)]">
            {d.items.map((n) => (
              <li
                key={n.id}
                onClick={() => !n.is_read && void markOne(n.id)}
                className={`flex cursor-pointer items-start gap-3 px-4 py-3 ${n.is_read ? "" : "bg-[#F8EFE2]/55"}`}
              >
                <div className="mt-0.5">{notificationIcon(n.category)}</div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-3">
                    <span data-no-i18n="true" className={n.is_read ? "font-medium" : "font-semibold"}>
                      {formatNotificationText(n.title, lang)}
                    </span>
                    <span className="shrink-0 text-xs text-[var(--muted)] tabular-nums">{formatNotifTime(n.created_at, lang)}</span>
                  </div>
                  <p data-no-i18n="true" className="mt-0.5 text-[13px] text-[#141413]/65">
                    {formatNotificationText(n.message, lang)}
                  </p>
                  {n.tx_hash && (
                    <div className="mt-1 text-xs text-[var(--muted)]" title={n.tx_hash}>
                      Mã giao dịch: <span className="mono">{shortAddr(n.tx_hash)}</span>
                    </div>
                  )}
                </div>
                {!n.is_read && <span className="mt-2 h-2 w-2 shrink-0 rounded-full bg-[#B8844A]" />}
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}

export default function Page() {
  return (
    <AppShell>
      <NotificationsPage />
    </AppShell>
  );
}
