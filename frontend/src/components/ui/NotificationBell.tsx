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
  TrendingUp,
} from "lucide-react";
import { api, type NotificationItem } from "@/lib/api";
import { useLanguage } from "@/context/LanguageContext";

/** Pages call this after an action so the bell refreshes without waiting for the poll. */
export function pingNotifications() {
  if (typeof window !== "undefined") window.dispatchEvent(new Event("rwa:notifications-updated"));
}

export function notificationIcon(cat: string) {
  if (cat === "trade" || cat === "transfer")
    return <ArrowLeftRight className="h-4 w-4 shrink-0 text-emerald-600" strokeWidth={1.75} />;
  if (cat === "kyc" || cat === "compliance")
    return <ShieldCheck className="h-4 w-4 shrink-0 text-blue-600" strokeWidth={1.75} />;
  if (cat === "freeze") return <AlertTriangle className="h-4 w-4 shrink-0 text-rose-600" strokeWidth={1.75} />;
  if (cat === "dividend") return <Coins className="h-4 w-4 shrink-0 text-emerald-600" strokeWidth={1.75} />;
  if (cat === "valuation") return <TrendingUp className="h-4 w-4 shrink-0 text-blue-600" strokeWidth={1.75} />;
  return <Info className="h-4 w-4 shrink-0 text-slate-500" strokeWidth={1.75} />;
}

export function formatNotifTime(iso: string | null | undefined, lang: string) {
  if (!iso) return "";
  const normalized = /[zZ]|[+-]\d{2}:\d{2}$/.test(iso) ? iso : `${iso}Z`;
  const d = new Date(normalized);
  return isNaN(d.getTime()) ? iso : d.toLocaleString(lang === "en" ? "en-US" : "vi-VN");
}

/** Bell with unread count; ported from the teammate portal, wired to our /notifications API. */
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
        className="relative inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-700 shadow-xs transition-colors hover:bg-slate-50"
      >
        <Bell className="h-4 w-4" strokeWidth={1.75} />
        {unread > 0 && (
          <span className="absolute -top-1.5 -right-1.5 flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-rose-600 px-1 text-[10px] font-semibold text-white tabular-nums shadow-xs">
            {unread > 99 ? "99+" : unread}
          </span>
        )}
      </button>

      {open && (
        <div className="absolute right-0 z-50 mt-2 w-80 overflow-hidden rounded-xl border border-slate-200/80 bg-white shadow-lg sm:w-96">
          <div className="flex items-center justify-between border-b border-slate-200/80 bg-slate-50/80 px-4 py-3">
            <div className="text-xs font-semibold text-slate-900 tabular-nums">
              {t("notif.header")} ({unread} {t("notif.unread")})
            </div>
            {unread > 0 && (
              <button
                type="button"
                onClick={markAllRead}
                className="inline-flex items-center gap-1 text-xs font-medium text-blue-600 transition-colors hover:text-blue-700"
              >
                <CheckCheck className="h-3.5 w-3.5" strokeWidth={1.75} />
                <span>{t("notif.markAll")}</span>
              </button>
            )}
          </div>

          <div className="max-h-80 divide-y divide-slate-100 overflow-y-auto">
            {items.length === 0 ? (
              <div className="px-4 py-8 text-center text-xs text-slate-500">{t("notif.empty")}</div>
            ) : (
              items.map((item) => (
                <div
                  key={item.id}
                  onClick={() => !item.is_read && markRead(item.id)}
                  className={`cursor-pointer px-4 py-3 text-xs transition-colors hover:bg-slate-50/80 ${
                    !item.is_read ? "bg-blue-50/40" : "bg-white"
                  }`}
                >
                  <div className="flex items-start gap-2.5">
                    <div className="mt-0.5">{notificationIcon(item.category)}</div>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <p className={`text-slate-900 ${!item.is_read ? "font-semibold" : "font-medium"}`}>{item.title}</p>
                        {!item.is_read && <span className="h-2 w-2 shrink-0 rounded-full bg-blue-600" />}
                      </div>
                      <p className="mt-0.5 leading-relaxed text-slate-500">{item.message}</p>
                      <div className="mt-1.5 flex items-center justify-between gap-2">
                        <span className="text-[11px] text-slate-400 tabular-nums">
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
                            className="inline-flex items-center gap-1 font-mono text-[11px] text-blue-600 hover:text-blue-700"
                          >
                            {copiedId === item.id ? (
                              <Check className="h-3 w-3 text-emerald-600" strokeWidth={1.75} />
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
            className="block border-t border-slate-200/80 px-4 py-2.5 text-center text-xs font-medium text-blue-600 hover:bg-slate-50"
          >
            Xem tất cả thông báo
          </Link>
        </div>
      )}
    </div>
  );
}
