"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowLeftRight,
  Bell,
  Check,
  CheckCheck,
  Coins,
  Copy,
  Info,
  ShieldCheck,
  Trash2,
  TrendingUp,
} from "lucide-react";
import { api, type NotificationItem } from "@/lib/api";
import { formatNotificationText } from "@/lib/format";
import { useLanguage } from "@/context/LanguageContext";

/** Pages call this after an action so the bell refreshes without waiting for the poll. */
export function pingNotifications() {
  if (typeof window !== "undefined") window.dispatchEvent(new Event("rwa:notifications-updated"));
}

export function notificationIcon(cat: string) {
  if (cat === "trade" || cat === "transfer")
    return <ArrowLeftRight className="h-4 w-4 shrink-0 text-[#1E6B52]" strokeWidth={1.75} />;
  if (cat === "kyc" || cat === "compliance")
    return <ShieldCheck className="h-4 w-4 shrink-0 text-[#1B2A24]" strokeWidth={1.75} />;
  if (cat === "freeze" || cat === "aml") return <AlertTriangle className="h-4 w-4 shrink-0 text-[#A63A3A]" strokeWidth={1.75} />;
  if (cat === "dividend") return <Coins className="h-4 w-4 shrink-0 text-[#B8844A]" strokeWidth={1.75} />;
  if (cat === "valuation") return <TrendingUp className="h-4 w-4 shrink-0 text-[#B8844A]" strokeWidth={1.75} />;
  return <Info className="h-4 w-4 shrink-0 text-[#141413]/50" strokeWidth={1.75} />;
}

export function formatNotifTime(iso: string | null | undefined, lang: string) {
  if (!iso) return "";
  const normalized = /[zZ]|[+-]\d{2}:\d{2}$/.test(iso) ? iso : `${iso}Z`;
  const d = new Date(normalized);
  return isNaN(d.getTime()) ? iso : d.toLocaleString(lang === "en" ? "en-US" : "vi-VN");
}

/** Bell with unread count; wired to our /notifications API. */
export function NotificationBell() {
  const { lang, t } = useLanguage();
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [unread, setUnread] = useState(0);
  const [copiedId, setCopiedId] = useState<number | null>(null);
  const ref = useRef<HTMLDivElement>(null);

  const load = useCallback(async () => {
    try {
      const data = await api.notifications(20);
      setItems(data.items);
      setUnread(data.unread_count);
    } catch {
      // backend not ready yet: stay quiet, the next poll retries
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = setInterval(load, 10000);
    const onRefresh = () => void load();
    const onVisibility = () => {
      if (document.visibilityState === "visible") void load();
    };
    window.addEventListener("focus", onRefresh);
    window.addEventListener("rwa:notifications-updated", onRefresh);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      clearInterval(timer);
      window.removeEventListener("focus", onRefresh);
      window.removeEventListener("rwa:notifications-updated", onRefresh);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [load]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open]);

  const markRead = async (id: number) => {
    setItems((prev) => prev.map((n) => (n.id === id ? { ...n, is_read: true } : n)));
    setUnread((u) => Math.max(0, u - 1));
    await api.readNotification(id).catch(() => undefined);
  };

  const markAllRead = async () => {
    setItems((prev) => prev.map((n) => ({ ...n, is_read: true })));
    setUnread(0);
    await api.readAllNotifications().catch(() => undefined);
    pingNotifications();
  };

  const clearAll = async () => {
    setItems([]);
    setUnread(0);
    await api.clearNotifications().catch(() => undefined);
    pingNotifications();
  };

  const copyTx = async (id: number, hash: string) => {
    try {
      await navigator.clipboard.writeText(hash);
      setCopiedId(id);
      setTimeout(() => setCopiedId(null), 1500);
    } catch {
      // clipboard blocked (http origin): ignore
    }
  };

  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        onClick={() => {
          setOpen((v) => !v);
          if (!open) void load();
        }}
        title={t("notif.title")}
        aria-label={t("notif.title")}
        className="relative inline-flex h-9 w-9 items-center justify-center rounded-xl border border-[#1B2A24]/15 bg-white text-[#141413] shadow-xs transition-colors hover:border-[#B8844A]/60 hover:bg-[#FAF8F4] cursor-pointer"
      >
        <Bell className="h-4 w-4" strokeWidth={1.75} />
        {unread > 0 && (
          <span className="absolute -top-1.5 -right-1.5 flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-[#A63A3A] px-1 text-[10px] font-semibold text-[#F4F1EA] tabular-nums shadow-xs">
            {unread > 99 ? "99+" : unread}
          </span>
        )}
      </button>

      {open && (
        <div className="absolute right-0 z-50 mt-2 w-80 overflow-hidden rounded-2xl border border-[#1B2A24]/15 bg-white shadow-[0_20px_50px_-18px_rgba(20,20,19,0.28)] sm:w-96">
          <div
            data-no-i18n="true"
            className="flex flex-wrap items-center justify-between gap-2 border-b border-[#1B2A24]/10 bg-[#F4F1EA]/90 px-4 py-3"
          >
            <div className="text-xs font-semibold text-[#141413] tabular-nums">
              {t("notif.header")} ({unread} {t("notif.unread")})
            </div>
            <div className="flex items-center gap-3">
              {unread > 0 && (
                <button
                  type="button"
                  onClick={markAllRead}
                  className="inline-flex cursor-pointer items-center gap-1 text-xs font-semibold text-[#B8844A] transition-colors hover:text-[#1B2A24]"
                >
                  <CheckCheck className="h-3.5 w-3.5" strokeWidth={1.75} />
                  <span>{t("notif.markAll")}</span>
                </button>
              )}
              {items.length > 0 && (
                <button
                  type="button"
                  onClick={clearAll}
                  className="inline-flex cursor-pointer items-center gap-1 text-xs font-semibold text-[#A63A3A]/85 transition-colors hover:text-[#A63A3A]"
                >
                  <Trash2 className="h-3.5 w-3.5" strokeWidth={1.75} />
                  <span>{t("notif.clearAll")}</span>
                </button>
              )}
            </div>
          </div>

          <div className="max-h-80 divide-y divide-[#1B2A24]/8 overflow-y-auto">
            {items.length === 0 ? (
              <div data-no-i18n="true" className="px-4 py-8 text-center text-xs text-[#141413]/55">
                {t("notif.empty")}
              </div>
            ) : (
              items.map((item) => (
                <div
                  key={item.id}
                  onClick={() => !item.is_read && markRead(item.id)}
                  className={`cursor-pointer px-4 py-3 text-xs transition-colors hover:bg-[#F4F1EA]/70 ${
                    !item.is_read ? "bg-[#F8EFE2]/55" : "bg-white"
                  }`}
                >
                  <div className="flex items-start gap-2.5">
                    <div className="mt-0.5">{notificationIcon(item.category)}</div>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <p
                          data-no-i18n="true"
                          className={`text-[#141413] ${!item.is_read ? "font-semibold" : "font-medium"}`}
                        >
                          {formatNotificationText(item.title, lang)}
                        </p>
                        {!item.is_read && <span className="h-2 w-2 shrink-0 rounded-full bg-[#B8844A]" />}
                      </div>
                      <p data-no-i18n="true" className="mt-0.5 leading-relaxed text-[#141413]/65">
                        {formatNotificationText(item.message, lang)}
                      </p>
                      <div className="mt-1.5 flex items-center justify-between gap-2">
                        <span className="text-[11px] text-[#141413]/45 tabular-nums">
                          {formatNotifTime(item.created_at, lang)}
                        </span>
                        {item.tx_hash && (
                          <button
                            type="button"
                            data-no-i18n="true"
                            onClick={(e) => {
                              e.stopPropagation();
                              void copyTx(item.id, item.tx_hash!);
                            }}
                            title={item.tx_hash}
                            className="inline-flex items-center gap-1 font-mono text-[11px] text-[#B8844A] hover:text-[#1B2A24]"
                          >
                            {copiedId === item.id ? (
                              <Check className="h-3 w-3 text-[#1E6B52]" strokeWidth={1.75} />
                            ) : (
                              <Copy className="h-3 w-3" strokeWidth={1.75} />
                            )}
                            <span>{item.tx_hash.slice(0, 10)}…</span>
                          </button>
                        )}
                      </div>
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>
          <Link
            href="/dashboard/notifications"
            onClick={() => setOpen(false)}
            className="block border-t border-[#1B2A24]/10 bg-[#FAF8F4] px-4 py-2.5 text-center text-xs font-semibold text-[#1B2A24] hover:bg-[#EAE5DA]/60"
          >
            Xem tất cả thông báo
          </Link>
        </div>
      )}
    </div>
  );
}
