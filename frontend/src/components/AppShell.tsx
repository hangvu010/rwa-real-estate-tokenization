"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import {
  ArrowLeftRight,
  BadgeDollarSign,
  Bell,
  Building2,
  Coins,
  FileText,
  Gavel,
  LayoutDashboard,
  ListChecks,
  LogOut,
  PanelLeftClose,
  PanelLeftOpen,
  RefreshCcw,
  Scale,
  ShieldAlert,
  ShieldCheck,
  Snowflake,
  Store,
  UserCircle,
  Users,
  Wallet,
  type LucideIcon,
} from "lucide-react";
import { api, type PublicConfig } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ROLE_LABEL, friendlyError, shortAddr, toRaw, usdc, USDC_DECIMALS } from "@/lib/format";
import { useLanguage } from "@/context/LanguageContext";
import { LanguageSwitcher } from "@/components/ui/LanguageSwitcher";
import { NotificationBell, pingNotifications } from "@/components/ui/NotificationBell";
import { SyncHealthBadge } from "@/components/ui/SyncHealthBadge";

type Role = "admin" | "compliance" | "issuer" | "investor";

type NavItem = { href: string; label: string; icon: LucideIcon };
type NavGroup = { title: string; items: NavItem[] };

/** Sidebar per role. The roles stay separated: only compliance sees freeze / forced transfer. */
const NAV: Record<Role, NavGroup[]> = {
  admin: [
    {
      title: "Quản trị nền tảng",
      items: [
        { href: "/dashboard", label: "Tổng quan", icon: LayoutDashboard },
        { href: "/dashboard/roles", label: "Vai trò", icon: Users },
      ],
    },
    {
      title: "Giám sát",
      items: [
        { href: "/dashboard/sync", label: "Đồng bộ Chain–DB", icon: RefreshCcw },
        { href: "/dashboard/audit", label: "Nhật ký kiểm toán", icon: FileText },
        { href: "/dashboard/dividends", label: "Cổ tức", icon: Coins },
      ],
    },
  ],
  compliance: [
    {
      title: "Tuân thủ",
      items: [
        { href: "/dashboard", label: "KYC & whitelist", icon: ShieldCheck },
        { href: "/dashboard/rules", label: "Luật tuân thủ", icon: Scale },
        { href: "/dashboard/freeze", label: "Đóng băng", icon: Snowflake },
        { href: "/dashboard/forced", label: "Chuyển cưỡng chế", icon: Gavel },
      ],
    },
    {
      title: "Giám sát",
      items: [
        { href: "/dashboard/sync", label: "Đồng bộ Chain–DB", icon: RefreshCcw },
        { href: "/dashboard/audit", label: "Nhật ký kiểm toán", icon: FileText },
        { href: "/dashboard/dividends", label: "Cổ tức", icon: Coins },
      ],
    },
  ],
  issuer: [
    {
      title: "Phát hành",
      items: [
        { href: "/dashboard", label: "Tài sản", icon: Building2 },
        { href: "/dashboard/mint", label: "Mint", icon: BadgeDollarSign },
        { href: "/dashboard/sale", label: "Bán sơ cấp", icon: Store },
        { href: "/dashboard/transfer", label: "Chuyển token", icon: ArrowLeftRight },
        { href: "/dashboard/dividends", label: "Cổ tức", icon: Coins },
      ],
    },
    {
      title: "Giám sát",
      items: [{ href: "/dashboard/sync", label: "Đồng bộ Chain–DB", icon: RefreshCcw }],
    },
  ],
  investor: [
    {
      title: "Đầu tư",
      items: [
        { href: "/dashboard", label: "Danh mục", icon: Wallet },
        { href: "/dashboard/sale", label: "Sơ cấp", icon: Store },
        { href: "/dashboard/market", label: "Thị trường", icon: ListChecks },
        { href: "/dashboard/transfer", label: "Chuyển token", icon: ArrowLeftRight },
        { href: "/dashboard/dividends", label: "Cổ tức", icon: Coins },
      ],
    },
  ],
};

const COMMON: NavItem[] = [
  { href: "/dashboard/notifications", label: "Thông báo", icon: Bell },
  { href: "/dashboard/profile", label: "Hồ sơ", icon: UserCircle },
];

const ROLE_PILL: Record<Role, string> = {
  admin: "DEFAULT_ADMIN_ROLE",
  compliance: "COMPLIANCE_ROLE",
  issuer: "ISSUER_ROLE",
  investor: "INVESTOR",
};

const HOLDS_FUNDS: Role[] = ["issuer", "investor"];

type Toast = { text: string; kind: "ok" | "err" } | null;

type ShellCtx = {
  role: Role;
  notify: (text: string, kind?: "ok" | "err") => void;
  fail: (err: unknown) => void;
  usdcRaw: string | null;
  refreshUsdc: () => Promise<void>;
  config: PublicConfig | null;
};

const Ctx = createContext<ShellCtx | null>(null);

export function useShell() {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useShell outside AppShell");
  return ctx;
}

function isActive(path: string, href: string) {
  return href === "/dashboard" ? path === "/dashboard" : path.startsWith(href);
}

function currentLabel(role: Role, path: string): string {
  if (path.startsWith("/dashboard/assets/")) return "Chi tiết tài sản";
  for (const g of NAV[role]) for (const item of g.items) if (isActive(path, item.href)) return item.label;
  for (const item of COMMON) if (isActive(path, item.href)) return item.label;
  return "Tổng quan";
}

export function AppShell({ allow, children }: { allow?: Role[]; children: ReactNode }) {
  const { user, loading, logout } = useAuth();
  const { t } = useLanguage();
  const router = useRouter();
  const path = usePathname();
  const [toast, setToast] = useState<Toast>(null);
  const [usdcRaw, setUsdcRaw] = useState<string | null>(null);
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [collapsed, setCollapsed] = useState(false);
  const [fauceting, setFauceting] = useState(false);
  const role = (user?.role_label ?? "investor") as Role;
  const holdsFunds = HOLDS_FUNDS.includes(role);
  const allowed = !allow || allow.includes(role);

  const refreshUsdc = useCallback(async () => {
    if (!holdsFunds) return;
    const bal = await api.usdcMe();
    setUsdcRaw(bal.balance);
  }, [holdsFunds]);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
    else if (!loading && user && !allowed) router.replace("/dashboard");
  }, [loading, user, allowed, router]);

  useEffect(() => {
    if (user && holdsFunds) void refreshUsdc().catch(() => setUsdcRaw(null));
  }, [user, holdsFunds, refreshUsdc]);

  useEffect(() => {
    // Chain id / RPC / network come from the backend, never hardcoded in the UI.
    void api.config().then(setConfig).catch(() => setConfig(null));
    setCollapsed(localStorage.getItem("rwa_sidebar_collapsed") === "1");
  }, []);

  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(null), toast.kind === "err" ? 6000 : 3000);
    return () => clearTimeout(timer);
  }, [toast]);

  const notify = useCallback((text: string, kind: "ok" | "err" = "ok") => {
    setToast({ text, kind });
    if (kind === "ok") pingNotifications();
  }, []);
  const fail = useCallback((err: unknown) => setToast({ text: friendlyError(err), kind: "err" }), []);

  const toggleCollapsed = () => {
    setCollapsed((prev) => {
      localStorage.setItem("rwa_sidebar_collapsed", prev ? "0" : "1");
      return !prev;
    });
  };

  const faucet = async () => {
    setFauceting(true);
    try {
      await api.faucet(toRaw("10000", USDC_DECIMALS));
      await refreshUsdc();
      setToast({ text: "Đã nhận 10.000 mUSDC từ faucet", kind: "ok" });
    } catch (err) {
      fail(err);
    } finally {
      setFauceting(false);
    }
  };

  if (loading || !user || !allowed) return <main className="min-h-screen bg-slate-50" />;

  const navItemClass = (active: boolean) =>
    `flex items-center gap-3 border-l-2 px-4 py-2 transition-colors ${
      active
        ? "border-blue-500 bg-blue-600/15 font-medium text-blue-300"
        : "border-transparent text-slate-400 hover:bg-slate-800/50 hover:text-slate-100"
    }`;

  const networkLabel = config
    ? `${config.network_name}${config.chain_id != null ? ` · chainId ${config.chain_id}` : ""}`
    : "…";

  return (
    <Ctx.Provider value={{ role, notify, fail, usdcRaw, refreshUsdc, config }}>
      <div className="flex min-h-screen bg-slate-50 text-slate-900">
        {/* Dark sidebar (teammate portal look) */}
        <aside
          className={`${
            collapsed ? "w-[68px]" : "w-[260px]"
          } shrink-0 border-r border-slate-800 bg-slate-900 text-slate-400 transition-all duration-200 select-none`}
        >
          <div className="sticky top-0 flex h-screen flex-col">
          <div className="flex items-center justify-between gap-2 border-b border-slate-800 bg-slate-950/40 px-3.5 py-3.5">
            <Link href="/dashboard" className="flex items-center gap-2.5 overflow-hidden">
              <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-blue-600 text-xs font-bold text-white shadow-xs">
                RWA
              </div>
              {!collapsed && (
                <div className="truncate leading-tight">
                  <span className="block truncate text-sm font-semibold tracking-tight text-white">RWA Bất động sản</span>
                  <span className="block truncate font-mono text-[11px] text-slate-400" data-no-i18n="true">
                    {ROLE_PILL[role]}
                  </span>
                </div>
              )}
            </Link>
            <button
              onClick={toggleCollapsed}
              title={collapsed ? "Mở rộng sidebar" : "Thu gọn sidebar"}
              className="shrink-0 rounded-lg p-1.5 text-slate-400 transition-colors hover:bg-slate-800 hover:text-white"
            >
              {collapsed ? (
                <PanelLeftOpen className="h-4 w-4" strokeWidth={1.75} />
              ) : (
                <PanelLeftClose className="h-4 w-4" strokeWidth={1.75} />
              )}
            </button>
          </div>

          <nav className="flex-1 space-y-3 overflow-y-auto py-3 text-[13px]">
            {NAV[role].map((group) => (
              <div key={group.title} className="space-y-0.5">
                {!collapsed && (
                  <div className="px-4 pb-1 text-[10px] font-semibold tracking-wider text-slate-500 uppercase">
                    {group.title}
                  </div>
                )}
                {group.items.map((item) => (
                  <Link
                    key={item.href}
                    href={item.href}
                    title={item.label}
                    className={navItemClass(isActive(path, item.href))}
                  >
                    <item.icon className="h-4 w-4 shrink-0" strokeWidth={1.75} />
                    {!collapsed && <span className="truncate">{item.label}</span>}
                  </Link>
                ))}
              </div>
            ))}
            <div className="mt-2 space-y-0.5 border-t border-slate-800 pt-2">
              {COMMON.map((item) => (
                <Link key={item.href} href={item.href} title={item.label} className={navItemClass(isActive(path, item.href))}>
                  <item.icon className="h-4 w-4 shrink-0" strokeWidth={1.75} />
                  {!collapsed && <span className="truncate">{item.label}</span>}
                </Link>
              ))}
              <button
                type="button"
                title="Đăng xuất"
                onClick={async () => {
                  await logout();
                  router.push("/login");
                }}
                className={`w-full ${navItemClass(false)}`}
              >
                <LogOut className="h-4 w-4 shrink-0" strokeWidth={1.75} />
                {!collapsed && <span>Đăng xuất</span>}
              </button>
            </div>
          </nav>

          <div className="space-y-2 border-t border-slate-800 bg-slate-950/50 p-3 text-[11px] text-slate-400">
            <SyncHealthBadge compact={collapsed} role={role} />
            <div
              className="flex items-center gap-2 px-1 font-medium text-emerald-400"
              title={config ? `RPC ${config.rpc_url}` : undefined}
              data-no-i18n="true"
            >
              <span className={`h-2 w-2 shrink-0 rounded-full ${config ? "animate-pulse bg-emerald-400" : "bg-slate-500"}`} />
              {!collapsed && <span className="truncate">{networkLabel}</span>}
            </div>
          </div>
          </div>
        </aside>

        <div className="flex min-w-0 flex-1 flex-col">
          <header className="sticky top-0 z-30 flex flex-wrap items-center justify-between gap-3 border-b border-slate-200/80 bg-white/95 px-6 py-2.5 backdrop-blur lg:flex-nowrap">
            <div className="flex min-w-0 items-center gap-1.5 overflow-hidden text-[11px] font-semibold tracking-wider uppercase">
              <span className="hidden whitespace-nowrap text-slate-500 md:inline">Bảng điều khiển</span>
              <span className="hidden font-normal text-slate-300 md:inline">/</span>
              <span className="hidden whitespace-nowrap text-slate-500 md:inline">{ROLE_LABEL[role]}</span>
              <span className="hidden font-normal text-slate-300 md:inline">/</span>
              <span className="truncate whitespace-nowrap text-slate-900">{currentLabel(role, path)}</span>
            </div>

            <div className="ml-auto flex shrink-0 items-center gap-2">
              {holdsFunds && (
                <div className="inline-flex items-center gap-2 rounded-lg border border-slate-200/80 bg-slate-50 px-2.5 py-1 text-xs tabular-nums">
                  <span className="font-medium text-slate-500">mUSDC:</span>
                  <span className="font-semibold text-slate-900">{usdcRaw == null ? "…" : usdc(usdcRaw, false)}</span>
                  <button
                    onClick={faucet}
                    disabled={fauceting}
                    title="Nhận 10.000 MockUSDC thử nghiệm"
                    className="rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700 ring-1 ring-emerald-600/20 transition-colors ring-inset hover:bg-emerald-100 disabled:opacity-50"
                  >
                    +Faucet
                  </button>
                </div>
              )}
              <LanguageSwitcher />
              <NotificationBell />
              <Link
                href="/dashboard/profile"
                className="flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-2.5 py-1 shadow-xs hover:bg-slate-50"
              >
                <span className="grid h-6 w-6 place-items-center rounded-full bg-blue-600 text-[10px] font-bold text-white">
                  {user.display_name.slice(0, 1).toUpperCase()}
                </span>
                <span className="hidden text-right leading-tight sm:block">
                  <span className="block text-[12px] font-semibold text-slate-900">{user.display_name}</span>
                  <span className="block text-[10px] text-slate-500">
                    {ROLE_LABEL[role]} · <span className="mono">{shortAddr(user.address)}</span>
                  </span>
                </span>
              </Link>
            </div>
          </header>

          <main className="mx-auto w-full max-w-[1400px] flex-1 px-6 py-6">{children}</main>

          <footer className="flex items-center justify-center gap-2 border-t border-slate-200/80 bg-white px-6 py-3 text-center text-[11px] text-slate-400">
            <ShieldAlert className="h-3.5 w-3.5" strokeWidth={1.75} />
            <span>{t("footer.disclaimerBody")}</span>
            {config && (
              <span className="mono" data-no-i18n="true">
                {config.network_name} · {config.rpc_url}
              </span>
            )}
          </footer>
        </div>

        {toast && (
          <div
            role="status"
            className={`fixed right-5 bottom-5 z-50 max-w-sm rounded-lg px-4 py-3 text-[13px] font-medium shadow-lg ${
              toast.kind === "ok" ? "bg-slate-900 text-white" : "bg-rose-600 text-white"
            }`}
          >
            {toast.text}
          </div>
        )}
      </div>
    </Ctx.Provider>
  );
}
