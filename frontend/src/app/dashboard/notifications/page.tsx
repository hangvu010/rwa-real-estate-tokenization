"use client";

import Link from "next/link";
import { useEffect, useRef } from "react";
import { CheckCheck } from "lucide-react";
import { AppShell, useShell } from "@/components/AppShell";
import { Card, Empty, PageHeader } from "@/components/ui";
import { formatNotifTime, notificationIcon, pingNotifications } from "@/components/ui/NotificationBell";
import { useLanguage } from "@/context/LanguageContext";
import { api } from "@/lib/api";
import { shortAddr } from "@/lib/format";
import { useData } from "@/lib/useData";

function NotificationsPage() {
  const { role, fail } = useShell();
  const { lang, t } = useLanguage();
  const isReadOnly = role === "auditor";
  const list = useData(() => api.notifications(100), fail);
  const d = list.data;

  const prevLangRef = useRef(lang);
  useEffect(() => {
    if (prevLangRef.current !== lang) {
      prevLangRef.current = lang;
      void list.reload();
    }
  }, [lang, list]);

  const markAll = async () => {
    try {
      await api.readAllNotifications();
      pingNotifications();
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
        title={t("notifPage.title")}
        subtitle={t("notifPage.sub")}
        actions={
          !isReadOnly && d && d.unread_count > 0 ? (
            <button className="btn btn-ghost" onClick={() => void markAll()}>
              <CheckCheck className="h-3.5 w-3.5" strokeWidth={1.75} /> {t("notifPage.markAllCount", { count: d.unread_count })}
            </button>
          ) : null
        }
      />
      <Card flush>
        {!d ? (
          <Empty>{t("common.loading")}</Empty>
        ) : d.items.length === 0 ? (
          <Empty>{t("notif.empty")}</Empty>
        ) : (
          <ul className="divide-y divide-[var(--line)]">
            {d.items.map((n) => (
              <li
                key={n.id}
                onClick={() => !isReadOnly && !n.is_read && void markOne(n.id)}
                onKeyDown={(e) => !isReadOnly && (e.key === "Enter" || e.key === " ") && !n.is_read && void markOne(n.id)}
                tabIndex={isReadOnly || n.is_read ? -1 : 0}
                className={`flex items-start gap-3 px-4 py-3 ${isReadOnly ? "" : "cursor-pointer"} ${n.is_read ? "" : "bg-[#EAF0F7]"}`}
              >
                <div className="mt-0.5">{notificationIcon(n.category)}</div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-3">
                    <span className={n.is_read ? "font-medium" : "font-semibold"}>{n.title}</span>
                    <span className="shrink-0 text-xs text-[var(--muted)] tabular-nums">{formatNotifTime(n.created_at, lang)}</span>
                  </div>
                  <p className="mt-0.5 text-[13px] text-[#142030]/65">{n.message}</p>
                  {n.tx_hash && (
                    <div className="mono mt-1 text-[var(--muted)]" title={n.tx_hash}>
                      {t("common.tx")}: {shortAddr(n.tx_hash)}
                    </div>
                  )}
                  {n.link && (
                    <div className="mt-1">
                      <Link
                        href={n.link}
                        onClick={(e) => {
                          e.stopPropagation();
                          if (!isReadOnly && !n.is_read) void markOne(n.id);
                        }}
                        className="ds-link text-xs"
                      >
                        {t("notifPage.openRelated")}
                      </Link>
                    </div>
                  )}
                </div>
                {!n.is_read && <span className="mt-2 h-2 w-2 shrink-0 rounded-full bg-[#2C5584]" />}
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
