"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useState,
  type ReactNode,
} from "react";
import {
  ArrowLeftRight,
  BadgeDollarSign,
  Bell,
  Building2,
  Coins,
  FileText,
  Gavel,
  Home,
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
      title: "Quản trị hệ thống",
      items: [
        { href: "/dashboard", label: "Tổng quan", icon: LayoutDashboard },
        { href: "/dashboard/roles", label: "Phân quyền tài khoản", icon: Users },
      ],
    },
    {
      title: "Giám sát",
      items: [
        { href: "/dashboard/sync", label: "Đồng bộ dữ liệu", icon: RefreshCcw },
        { href: "/dashboard/audit", label: "Lịch sử hoạt động", icon: FileText },
        { href: "/dashboard/dividends", label: "Cổ tức", icon: Coins },
      ],
    },
  ],
  compliance: [
    {
      title: "Tuân thủ",
      items: [
        { href: "/dashboard", label: "Xác minh danh tính", icon: ShieldCheck },
        { href: "/dashboard/rules", label: "Quy định đầu tư", icon: Scale },
        { href: "/dashboard/freeze", label: "Tạm khóa tài khoản", icon: Snowflake },
        { href: "/dashboard/forced", label: "Thu hồi & chuyển bắt buộc", icon: Gavel },
        { href: "/dashboard/aml", label: "Giám sát giao dịch bất thường", icon: ShieldAlert },
      ],
    },
    {
      title: "Giám sát",
      items: [
        { href: "/dashboard/sync", label: "Đồng bộ dữ liệu", icon: RefreshCcw },
        { href: "/dashboard/audit", label: "Lịch sử hoạt động", icon: FileText },
        { href: "/dashboard/dividends", label: "Cổ tức", icon: Coins },
      ],
    },
  ],
  issuer: [
    {
      title: "Phát hành tài sản",
      items: [
        { href: "/dashboard", label: "Dự án bất động sản", icon: Building2 },
        { href: "/dashboard/mint", label: "Phát hành thêm cổ phần", icon: BadgeDollarSign },
        { href: "/dashboard/sale", label: "Mở bán lần đầu", icon: Store },
        { href: "/dashboard/transfer", label: "Chuyển nhượng cổ phần", icon: ArrowLeftRight },
        { href: "/dashboard/dividends", label: "Cổ tức", icon: Coins },
      ],
    },
    {
      title: "Giám sát",
      items: [{ href: "/dashboard/sync", label: "Đồng bộ dữ liệu", icon: RefreshCcw }],
    },
  ],
  investor: [
    {
      title: "Đầu tư",
      items: [
        { href: "/dashboard", label: "Danh mục sở hữu", icon: Wallet },
        { href: "/dashboard/sale", label: "Mở bán lần đầu", icon: Store },
        { href: "/dashboard/market", label: "Sàn chuyển nhượng", icon: ListChecks },
        { href: "/dashboard/transfer", label: "Chuyển nhượng cổ phần", icon: ArrowLeftRight },
        { href: "/dashboard/dividends", label: "Cổ tức", icon: Coins },
      ],
    },
  ],
};

const COMMON: NavItem[] = [
  { href: "/dashboard/notifications", label: "Thông báo", icon: Bell },
  { href: "/dashboard/profile", label: "Hồ sơ cá nhân", icon: UserCircle },
];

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

const useIsomorphicLayoutEffect = typeof window !== "undefined" ? useLayoutEffect : useEffect;

// Persist across AppShell remounts during client-side navigation so the sidebar
// never flashes expanded -> collapsed or resets balance/config text on route change.
let cachedCollapsed: boolean | null = null;
let cachedConfig: PublicConfig | null = null;
let cachedUsdcRaw: string | null = null;
let cachedUsdcOwner: string | null = null;

export function AppShell({ allow, children }: { allow?: Role[]; children: ReactNode }) {
  const { user, loading, logout } = useAuth();
  const { t } = useLanguage();
  const router = useRouter();
  const path = usePathname();
  const [toast, setToast] = useState<Toast>(null);
  const [usdcRaw, setUsdcRaw] = useState<string | null>(() =>
    user && cachedUsdcOwner === user.address ? cachedUsdcRaw : null
  );
  const [config, setConfig] = useState<PublicConfig | null>(() => cachedConfig);
  const [collapsed, setCollapsed] = useState<boolean>(() => cachedCollapsed ?? false);
  const [animateSidebar, setAnimateSidebar] = useState(false);
  const [fauceting, setFauceting] = useState(false);
  const role = (user?.role_label ?? "investor") as Role;
  const holdsFunds = HOLDS_FUNDS.includes(role);
  const allowed = !allow || allow.includes(role);

  const refreshUsdc = useCallback(async () => {
    if (!holdsFunds) return;
    const bal = await api.usdcMe();
    cachedUsdcRaw = bal.balance;
    cachedUsdcOwner = user?.address ?? null;
    setUsdcRaw(bal.balance);
  }, [holdsFunds, user?.address]);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
    else if (!loading && user && !allowed) router.replace("/dashboard");
  }, [loading, user, allowed, router]);

  useEffect(() => {
    if (user && holdsFunds) void refreshUsdc().catch(() => setUsdcRaw(null));
  }, [user, holdsFunds, refreshUsdc]);

  useIsomorphicLayoutEffect(() => {
    const stored = localStorage.getItem("rwa_sidebar_collapsed") === "1";
    cachedCollapsed = stored;
    setCollapsed(stored);
  }, []);

  useEffect(() => {
    // Chain id / RPC / network come from the backend, never hardcoded in the UI.
    void api
      .config()
      .then((c) => {
        cachedConfig = c;
        setConfig(c);
      })
      .catch(() => setConfig(null));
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
    setAnimateSidebar(true);
    setCollapsed((prev) => {
      const next = !prev;
      cachedCollapsed = next;
      localStorage.setItem("rwa_sidebar_collapsed", next ? "1" : "0");
      return next;
    });
  };

  const faucet = async () => {
    setFauceting(true);
    try {
      await api.faucet(toRaw("10000", USDC_DECIMALS));
      await refreshUsdc();
      setToast({ text: "Đã nhận thêm 10.000 USD thử nghiệm vào tài khoản", kind: "ok" });
    } catch (err) {
      fail(err);
    } finally {
      setFauceting(false);
    }
  };

  if (loading || !user || !allowed) return <main className="min-h-screen bg-[#F4F1EA]" />;

  const navItemClass = (active: boolean) =>
    `mx-2.5 flex items-center gap-3 rounded-xl px-3 py-2 transition-colors ${
      active
        ? "bg-[#F4F1EA]/12 font-semibold text-[#F4F1EA] ring-1 ring-[#D7BC8D]/25"
        : "text-[#F4F1EA]/65 hover:bg-[#F4F1EA]/[0.07] hover:text-[#F4F1EA]"
    }`;

  const networkLabel = config ? "Hệ thống đang hoạt động" : "Đang kiểm tra kết nối…";

  return (
    <Ctx.Provider value={{ role, notify, fail, usdcRaw, refreshUsdc, config }}>
      <div className="flex min-h-screen bg-[#F4F1EA] text-[#141413]">
        {/* Estate Dark Green Sidebar */}
        <aside
          className={`${
            collapsed ? "w-[72px]" : "w-[264px]"
          } shrink-0 border-r border-[#F4F1EA]/10 bg-[#1B2A24] text-[#F4F1EA]/70 ${
            animateSidebar ? "transition-[width] duration-200" : ""
          } select-none`}
        >
          <div className="sticky top-0 flex h-screen flex-col">
            <div className="flex items-center justify-between gap-2 border-b border-[#F4F1EA]/10 bg-[#14201B]/60 px-3.5 py-3.5">
              <Link href="/dashboard" className="flex items-center gap-2.5 overflow-hidden">
                <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#F4F1EA] font-cormorant text-base font-bold italic text-[#1B2A24] shadow-xs">
                  B
                </div>
                {!collapsed && (
                  <div className="truncate leading-tight">
                    <span className="block truncate text-sm font-bold tracking-tight text-[#F4F1EA]">
                      Cổng Đầu Tư BĐS
                    </span>
                    <span className="block truncate text-[11px] text-[#D7BC8D]/90">
                      {ROLE_LABEL[role]}
                    </span>
                  </div>
                )}
              </Link>
              <button
                onClick={toggleCollapsed}
                title={collapsed ? "Mở rộng thanh điều hướng" : "Thu gọn thanh điều hướng"}
                className="shrink-0 rounded-lg p-1.5 text-[#F4F1EA]/55 transition-colors hover:bg-[#F4F1EA]/10 hover:text-[#F4F1EA] cursor-pointer"
              >
                {collapsed ? (
                  <PanelLeftOpen className="h-4 w-4" strokeWidth={1.75} />
                ) : (
                  <PanelLeftClose className="h-4 w-4" strokeWidth={1.75} />
                )}
              </button>
            </div>

            <nav className="flex-1 space-y-3.5 overflow-y-auto py-3.5 text-[13px]">
              {NAV[role].map((group) => (
                <div key={group.title} className="space-y-0.5">
                  {!collapsed && (
                    <div className="px-4 pb-1 font-mono text-[10px] font-semibold tracking-[0.16em] text-[#F4F1EA]/40 uppercase">
                      {group.title}
                    </div>
                  )}
                  {group.items.map((item) => {
                    const active = isActive(path, item.href);
                    return (
                      <Link
                        key={item.href}
                        href={item.href}
                        title={item.label}
                        className={navItemClass(active)}
                      >
                        <item.icon
                          className={`h-4 w-4 shrink-0 ${active ? "text-[#D7BC8D]" : ""}`}
                          strokeWidth={1.75}
                        />
                        {!collapsed && <span className="truncate">{item.label}</span>}
                      </Link>
                    );
                  })}
                </div>
              ))}
              <div className="mt-2 space-y-0.5 border-t border-[#F4F1EA]/10 pt-2.5">
                {COMMON.map((item) => {
                  const active = isActive(path, item.href);
                  return (
                    <Link key={item.href} href={item.href} title={item.label} className={navItemClass(active)}>
                      <item.icon
                        className={`h-4 w-4 shrink-0 ${active ? "text-[#D7BC8D]" : ""}`}
                        strokeWidth={1.75}
                      />
                      {!collapsed && <span className="truncate">{item.label}</span>}
                    </Link>
                  );
                })}
                <Link href="/" title="Trang giới thiệu" className={navItemClass(false)}>
                  <Home className="h-4 w-4 shrink-0" strokeWidth={1.75} />
                  {!collapsed && <span className="truncate">Trang giới thiệu</span>}
                </Link>
                <button
                  type="button"
                  title="Đăng xuất"
                  onClick={async () => {
                    await logout();
                    router.push("/login");
                  }}
                  className={`w-[calc(100%-1.25rem)] cursor-pointer ${navItemClass(false)}`}
                >
                  <LogOut className="h-4 w-4 shrink-0" strokeWidth={1.75} />
                  {!collapsed && <span>Đăng xuất</span>}
                </button>
              </div>
            </nav>

            <div className="space-y-2 border-t border-[#F4F1EA]/10 bg-[#14201B]/60 p-3 text-[11px] text-[#F4F1EA]/65">
              <SyncHealthBadge compact={collapsed} role={role} />
              <div className="flex items-center gap-2 px-1 font-medium text-emerald-300">
                <span className={`h-2 w-2 shrink-0 rounded-full ${config ? "animate-pulse bg-emerald-400" : "bg-[#F4F1EA]/30"}`} />
                {!collapsed && <span className="truncate">{networkLabel}</span>}
              </div>
            </div>
          </div>
        </aside>

        <div className="flex min-w-0 flex-1 flex-col">
          <header className="sticky top-0 z-30 flex flex-wrap items-center justify-between gap-3 border-b border-[#1B2A24]/10 bg-[#F4F1EA]/90 px-6 py-2.5 backdrop-blur-md lg:flex-nowrap">
            <div className="flex min-w-0 items-center gap-1.5 overflow-hidden font-mono text-[11px] font-semibold tracking-[0.12em] uppercase">
              <span className="hidden whitespace-nowrap text-[#141413]/45 md:inline">Bảng điều khiển</span>
              <span className="hidden font-normal text-[#B8844A]/70 md:inline">/</span>
              <span className="hidden whitespace-nowrap text-[#141413]/45 md:inline">{ROLE_LABEL[role]}</span>
              <span className="hidden font-normal text-[#B8844A]/70 md:inline">/</span>
              <span className="truncate whitespace-nowrap text-[#141413]">{currentLabel(role, path)}</span>
            </div>

            <div className="ml-auto flex shrink-0 items-center gap-2.5">
              {holdsFunds && (
                <div className="inline-flex items-center gap-2 rounded-xl border border-[#1B2A24]/12 bg-white px-3 py-1.5 text-xs tabular-nums shadow-xs">
                  <span className="font-medium text-[#141413]/55">Số dư:</span>
                  <span className="font-mono font-semibold text-[#141413]">
                    {usdcRaw == null ? "…" : usdc(usdcRaw)}
                  </span>
                  <button
                    onClick={faucet}
                    disabled={fauceting}
                    title="Nhận 10.000 USD thử nghiệm"
                    className="rounded-full bg-[#1B2A24]/8 px-2.5 py-0.5 text-[11px] font-semibold text-[#1B2A24] transition-colors hover:bg-[#1B2A24] hover:text-[#F4F1EA] disabled:opacity-50 cursor-pointer"
                  >
                    + Nhận tiền thử nghiệm
                  </button>
                </div>
              )}
              <LanguageSwitcher />
              <NotificationBell />
              <Link
                href="/dashboard/profile"
                className="flex items-center gap-2 rounded-xl border border-[#1B2A24]/12 bg-white px-2.5 py-1 shadow-xs transition-colors hover:border-[#B8844A]/50 hover:bg-[#FAF8F4]"
              >
                <span className="grid h-7 w-7 place-items-center rounded-full bg-[#1B2A24] text-[10.5px] font-bold text-[#D7BC8D]">
                  {user.display_name.slice(0, 1).toUpperCase()}
                </span>
                <span className="hidden text-right leading-tight sm:block">
                  <span className="block text-[12px] font-semibold text-[#141413]">{user.display_name}</span>
                  <span className="block text-[10px] text-[#141413]/55">
                    {ROLE_LABEL[role]} · <span className="mono">{shortAddr(user.address)}</span>
                  </span>
                </span>
              </Link>
            </div>
          </header>

          <main className="mx-auto w-full max-w-[1420px] flex-1 px-6 py-7 lg:px-8">{children}</main>

          <footer className="flex flex-wrap items-center justify-center gap-2 border-t border-[#1B2A24]/10 bg-[#EAE5DA]/50 px-6 py-3 text-center text-[11px] text-[#141413]/55">
            <ShieldAlert className="h-3.5 w-3.5 text-[#B8844A]" strokeWidth={1.75} />
            <span data-no-i18n="true">{t("footer.disclaimerBody")}</span>
          </footer>
        </div>

        {toast && (
          <div
            role="status"
            className={`fixed right-5 bottom-5 z-50 max-w-sm rounded-xl px-4 py-3 text-[13px] font-medium shadow-xl ${
              toast.kind === "ok"
                ? "border border-[#B8844A]/35 bg-[#1B2A24] text-[#F4F1EA]"
                : "bg-[#A63A3A] text-white"
            }`}
          >
            {toast.text}
          </div>
        )}
      </div>
    </Ctx.Provider>
  );
}
