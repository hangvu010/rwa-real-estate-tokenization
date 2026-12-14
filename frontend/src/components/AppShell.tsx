"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import {
  ArrowLeftRight,
  Bell,
  Building2,
  Calculator,
  ClipboardCheck,
  Coins,
  FileText,
  Gavel,
  Home,
  Landmark,
  LayoutDashboard,
  ListChecks,
  LogOut,
  Network,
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
  Vote,
  Wallet,
  Wrench,
  Banknote,
  Megaphone,
  MessageSquareWarning,
  SearchCheck,
  type LucideIcon,
} from "lucide-react";
import { api, type PublicConfig } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ROLE_LABEL, friendlyError, shortAddr, toRaw, usdc, USDC_DECIMALS } from "@/lib/format";
import { useLanguage } from "@/context/LanguageContext";
import { LanguageSwitcher } from "@/components/ui/LanguageSwitcher";
import { NotificationBell, pingNotifications } from "@/components/ui/NotificationBell";
import { SyncHealthBadge } from "@/components/ui/SyncHealthBadge";
import { WalletChip } from "@/components/ui/WalletChip";
import { APP_NAME } from "@/lib/brand";

export type Role =
  | "admin"
  | "compliance"
  | "issuer"
  | "investor"
  | "appraiser"
  | "property_manager"
  | "auditor";

type NavItem = { href: string; label: string; icon: LucideIcon; labelKey?: string };
type NavGroup = { title: string; items: NavItem[] };

/** Sidebar per role. The roles stay separated: only compliance sees freeze / forced transfer. */
const NAV: Record<Role, NavGroup[]> = {
  admin: [
    {
      title: "Quản trị nền tảng",
      items: [
        { href: "/dashboard", label: "Tổng quan", icon: LayoutDashboard },
        { href: "/dashboard/roles", label: "Vai trò", icon: Users },
        { href: "/dashboard/review", label: "Duyệt niêm yết", icon: ClipboardCheck },
        { href: "/dashboard/offerings", label: "Đợt chào bán", icon: Landmark },
      ],
    },
    {
      title: "Giám sát",
      items: [
        { href: "/dashboard/sync", label: "Đồng bộ Chain–DB", icon: RefreshCcw },
        { href: "/dashboard/audit", label: "Nhật ký kiểm toán", icon: FileText },
        { href: "/dashboard/auditor", labelKey: "nav.auditor", label: "Kiểm toán", icon: SearchCheck },
        { href: "/dashboard/network", label: "Mạng", icon: Network },
        { href: "/dashboard/dividends", label: "Cổ tức", icon: Coins },
        { href: "/dashboard/operations", label: "Vận hành tài sản", icon: Wrench },
        { href: "/dashboard/corporate-actions", labelKey: "nav.corporateActions", label: "Mua lại / thanh lý", icon: Banknote },
        { href: "/dashboard/disclosures", labelKey: "nav.disclosures", label: "Công bố thông tin", icon: Megaphone },
        { href: "/dashboard/tickets", labelKey: "nav.tickets", label: "Khiếu nại", icon: MessageSquareWarning },
        { href: "/dashboard/governance", label: "Multisig & biểu quyết", icon: Vote },
        { href: "/dashboard/valuation", label: "Định giá", icon: Calculator },
      ],
    },
  ],
  compliance: [
    {
      title: "Tuân thủ",
      items: [
        { href: "/dashboard", label: "KYC & whitelist", icon: ShieldCheck },
        { href: "/dashboard/review", label: "Duyệt hồ sơ & KYC", icon: ClipboardCheck },
        { href: "/dashboard/offerings", label: "Đợt chào bán", icon: Landmark },
        { href: "/dashboard/rules", label: "Luật tuân thủ", icon: Scale },
        { href: "/dashboard/freeze", label: "Đóng băng", icon: Snowflake },
        { href: "/dashboard/forced", label: "Chuyển cưỡng chế", icon: Gavel },
        { href: "/dashboard/aml", label: "Cảnh báo AML", icon: ShieldAlert },
        { href: "/dashboard/tickets", labelKey: "nav.tickets", label: "Khiếu nại", icon: MessageSquareWarning },
      ],
    },
    {
      title: "Giám sát",
      items: [
        { href: "/dashboard/sync", label: "Đồng bộ Chain–DB", icon: RefreshCcw },
        { href: "/dashboard/audit", label: "Nhật ký kiểm toán", icon: FileText },
        { href: "/dashboard/network", label: "Mạng", icon: Network },
        { href: "/dashboard/dividends", label: "Cổ tức", icon: Coins },
        { href: "/dashboard/governance", label: "Biểu quyết", icon: Vote },
        { href: "/dashboard/valuation", label: "Định giá", icon: Calculator },
      ],
    },
  ],
  issuer: [
    {
      title: "Phát hành",
      items: [
        { href: "/dashboard", label: "Tài sản", icon: Building2 },
        { href: "/dashboard/offerings", label: "Đợt chào bán", icon: Landmark },
        { href: "/dashboard/sale", label: "Bán sơ cấp (tài sản cũ)", icon: Store },
        { href: "/dashboard/transfer", label: "Chuyển token", icon: ArrowLeftRight },
        { href: "/dashboard/dividends", label: "Phân phối", icon: Coins },
        { href: "/dashboard/operations", label: "Vận hành tài sản", icon: Wrench },
        { href: "/dashboard/corporate-actions", labelKey: "nav.corporateActions", label: "Mua lại / thanh lý", icon: Banknote },
        { href: "/dashboard/disclosures", labelKey: "nav.disclosures", label: "Công bố thông tin", icon: Megaphone },
        { href: "/dashboard/governance", label: "Biểu quyết", icon: Vote },
        { href: "/dashboard/valuation", label: "Định giá", icon: Calculator },
      ],
    },
    {
      title: "Giám sát",
      items: [
        { href: "/dashboard/sync", label: "Đồng bộ Chain–DB", icon: RefreshCcw },
        { href: "/dashboard/network", label: "Mạng", icon: Network },
      ],
    },
  ],
  investor: [
    {
      title: "Đầu tư",
      items: [
        { href: "/dashboard", label: "Danh mục", icon: Wallet },
        { href: "/dashboard/kyc", label: "KYC & ví liên kết", icon: ShieldCheck },
        { href: "/dashboard/offerings", label: "Đợt chào bán", icon: Landmark },
        { href: "/dashboard/sale", label: "Sơ cấp (tài sản cũ)", icon: Store },
        { href: "/dashboard/trading", label: "Giao dịch", icon: ListChecks },
        { href: "/dashboard/transfer", label: "Chuyển token", icon: ArrowLeftRight },
        { href: "/dashboard/dividends", label: "Thu nhập", icon: Coins },
        { href: "/dashboard/corporate-actions", labelKey: "nav.corporateActions", label: "Mua lại / thanh lý", icon: Banknote },
        { href: "/dashboard/tickets", labelKey: "nav.tickets", label: "Khiếu nại", icon: MessageSquareWarning },
        { href: "/dashboard/governance", label: "Biểu quyết", icon: Vote },
        { href: "/dashboard/valuation", label: "Định giá", icon: Calculator },
        { href: "/dashboard/network", label: "Mạng", icon: Network },
      ],
    },
  ],
  appraiser: [
    {
      title: "Thẩm định",
      items: [
        { href: "/dashboard", label: "Hồ sơ cần định giá", icon: ClipboardCheck },
        { href: "/dashboard/valuation", label: "Định giá", icon: Calculator },
        { href: "/dashboard/dossiers", label: "Hồ sơ tài sản", icon: Building2 },
      ],
    },
    {
      title: "Hệ thống",
      items: [{ href: "/dashboard/network", label: "Mạng", icon: Network }],
    },
  ],
  property_manager: [
    {
      title: "Vận hành (P2)",
      items: [
        { href: "/dashboard", label: "Tổng quan vận hành", icon: Building2 },
        { href: "/dashboard/operations", label: "Vận hành tài sản", icon: Wrench },
        { href: "/dashboard/offerings", label: "Đợt chào bán", icon: Landmark },
      ],
    },
    {
      title: "Hệ thống",
      items: [{ href: "/dashboard/network", label: "Mạng", icon: Network }],
    },
  ],
  auditor: [
    {
      title: "Kiểm toán (chỉ đọc)",
      items: [
        { href: "/dashboard", label: "Tổng quan kiểm toán", icon: LayoutDashboard },
        { href: "/dashboard/auditor", labelKey: "nav.auditor", label: "Kiểm toán", icon: SearchCheck },
        { href: "/dashboard/audit", label: "Nhật ký kiểm toán", icon: FileText },
        { href: "/dashboard/sync", label: "Đồng bộ Chain–DB", icon: RefreshCcw },
        { href: "/dashboard/dossiers", label: "Hồ sơ phát hành", icon: ClipboardCheck },
        { href: "/dashboard/offerings", label: "Đợt chào bán", icon: Landmark },
        { href: "/dashboard/operations", label: "Vận hành tài sản", icon: Wrench },
        { href: "/dashboard/dividends", label: "Báo cáo kỳ", icon: Coins },
        { href: "/dashboard/tickets", labelKey: "nav.tickets", label: "Khiếu nại", icon: MessageSquareWarning },
        { href: "/dashboard/valuation", label: "Định giá", icon: Calculator },
        { href: "/dashboard/network", label: "Mạng", icon: Network },
      ],
    },
  ],
};

const COMMON: NavItem[] = [
  { href: "/dashboard/notifications", label: "Thông báo", icon: Bell },
  { href: "/dashboard/profile", label: "Hồ sơ", icon: UserCircle },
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

function isActive(path: string, href: string, role?: Role) {
  // An issuer's dossier pages belong to "Tài sản" (/dashboard), the list they open from.
  if (href === "/dashboard") return path === "/dashboard" || (role === "issuer" && path.startsWith("/dashboard/dossiers"));
  if (href === "/dashboard/trading") return path.startsWith("/dashboard/trading") || path.startsWith("/dashboard/market");
  return path.startsWith(href);
}

function currentLabel(role: Role, path: string): string {
  if (path.startsWith("/dashboard/assets/")) return "Chi tiết tài sản";
  if (/^\/dashboard\/offerings\/\d+/.test(path)) return "Chi tiết đợt chào bán";
  if (/^\/dashboard\/dossiers\/new/.test(path)) return "Hồ sơ phát hành mới";
  if (/^\/dashboard\/dossiers\/\d+/.test(path)) return "Hồ sơ phát hành";
  if (path.startsWith("/dashboard/dossiers")) return "Hồ sơ phát hành";
  if (path.startsWith("/dashboard/kyc")) return "KYC & ví liên kết";
  if (path.startsWith("/dashboard/trading") || path.startsWith("/dashboard/market")) return "Giao dịch";
  for (const g of NAV[role] ?? NAV.investor) for (const item of g.items) if (isActive(path, item.href, role)) return item.label;
  for (const item of COMMON) if (isActive(path, item.href, role)) return item.label;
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
  const labMode = config?.lab_mode === true;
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
    if (!labMode) return;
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

  if (loading || !user || !allowed) return <main className="min-h-screen bg-[var(--ds-paper)]" />;

  const navItemClass = (active: boolean) =>
    `ds-nav-item${active ? " is-active" : ""}`;

  const networkLabel = config
    ? `${config.network_name}${config.chain_id != null ? `, chainId ${config.chain_id}` : ""}`
    : "Đang kết nối…";
  const p2pOn = config?.p2p_transfer_enabled === true;

  return (
    <Ctx.Provider value={{ role, notify, fail, usdcRaw, refreshUsdc, config }}>
      <div className="flex min-h-screen bg-[var(--ds-paper)] text-[var(--ds-ink)]">
        <a href="#main" className="ds-skip">Bỏ qua menu</a>
        <aside className={`ds-side${collapsed ? " is-collapsed" : ""}`} aria-label="Menu chính">
          <div className="sticky top-0 flex h-screen flex-col">
            <div className="ds-side-head">
              <Link href="/dashboard" className="ds-brand-link" aria-label={`${APP_NAME}, về tổng quan`}>
                <span className="ds-brand-mark" aria-hidden="true">Đ</span>
                {!collapsed && (
                  <span className="min-w-0">
                    <span className="ds-brand-name">{APP_NAME}</span>
                    <span className="ds-brand-role">{ROLE_LABEL[role]}</span>
                  </span>
                )}
              </Link>
              <button
                type="button"
                onClick={toggleCollapsed}
                aria-label={collapsed ? "Mở rộng menu" : "Thu gọn menu"}
                aria-expanded={!collapsed}
                className="ds-icon-btn"
              >
                {collapsed ? (
                  <PanelLeftOpen className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                ) : (
                  <PanelLeftClose className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                )}
              </button>
            </div>

            <nav className="flex-1 space-y-4 overflow-y-auto py-4" aria-label="Chức năng">
              {(NAV[role] ?? NAV.investor).map((group) => {
                const items = group.items.filter(
                  (item) => p2pOn || item.href !== "/dashboard/transfer",
                );
                if (items.length === 0) return null;
                return (
                <div key={group.title} className="space-y-0.5">
                  {!collapsed && <div className="ds-nav-title">{group.title}</div>}
                  {items.map((item) => {
                    const active = isActive(path, item.href, role);
                    const label = item.labelKey ? t(item.labelKey, item.label) : item.label;
                    return (
                      <Link
                        key={item.href}
                        href={item.href}
                        title={collapsed ? label : undefined}
                        aria-current={active ? "page" : undefined}
                        className={navItemClass(active)}
                      >
                        <item.icon className="h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                        {!collapsed ? <span className="truncate">{label}</span> : <span className="sr-only">{label}</span>}
                      </Link>
                    );
                  })}
                </div>
                );
              })}
              <div className="ds-nav-sep space-y-0.5">
                {COMMON.map((item) => {
                  const active = isActive(path, item.href, role);
                  return (
                    <Link
                      key={item.href}
                      href={item.href}
                      title={collapsed ? item.label : undefined}
                      aria-current={active ? "page" : undefined}
                      className={navItemClass(active)}
                    >
                      <item.icon className="h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                      {!collapsed ? <span className="truncate">{item.label}</span> : <span className="sr-only">{item.label}</span>}
                    </Link>
                  );
                })}
                <Link href="/" title={collapsed ? "Trang giới thiệu" : undefined} className={navItemClass(false)}>
                  <Home className="h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                  {!collapsed ? <span className="truncate">Trang giới thiệu</span> : <span className="sr-only">Trang giới thiệu</span>}
                </Link>
                <button
                  type="button"
                  title={collapsed ? "Đăng xuất" : undefined}
                  onClick={async () => {
                    await logout();
                    router.push("/login");
                  }}
                  className={`${navItemClass(false)} w-[calc(100%-1rem)]`}
                >
                  <LogOut className="h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                  {!collapsed ? <span>Đăng xuất</span> : <span className="sr-only">Đăng xuất</span>}
                </button>
              </div>
            </nav>

            <div className="ds-side-foot">
              <SyncHealthBadge compact={collapsed} role={role} />
              <div className="ds-net" title={config ? `RPC ${config.rpc_url}` : undefined} data-no-i18n="true">
                <span className={`ds-net-dot${config ? " is-up" : ""}`} aria-hidden="true" />
                {!collapsed && <span className="truncate">{networkLabel}</span>}
              </div>
            </div>
          </div>
        </aside>

        <div className="flex min-w-0 flex-1 flex-col">
          <header className="ds-top">
            <nav aria-label="Vị trí" className="ds-top-crumbs">
              <span className="hidden md:inline">{ROLE_LABEL[role]}</span>
              <span className="hidden md:inline" aria-hidden="true">/</span>
              <span className="ds-top-here">{currentLabel(role, path)}</span>
            </nav>

            <div className="ml-auto flex shrink-0 items-center gap-2.5">
              {holdsFunds && (
                <div className="ds-chip">
                  <span className="ds-faint">mUSDC</span>
                  <span className="num font-semibold">{usdcRaw == null ? "…" : usdc(usdcRaw, false)}</span>
                  {labMode && (
                    <button
                      type="button"
                      onClick={faucet}
                      disabled={fauceting}
                      title="Nhận 10.000 MockUSDC thử nghiệm"
                      className="ds-chip-btn"
                    >
                      Nạp thử
                    </button>
                  )}
                </div>
              )}
              {role === "investor" && (
                <WalletChip address={user.address} chainId={config?.chain_id ?? null} rpcUrl={config?.rpc_url} />
              )}
              <LanguageSwitcher />
              <NotificationBell />
              <Link href="/dashboard/profile" className="ds-chip ds-chip-link">
                <span className="ds-avatar" aria-hidden="true">
                  {user.display_name.slice(0, 1).toUpperCase()}
                </span>
                <span className="hidden text-left leading-tight sm:block">
                  <span className="block text-[13px] font-semibold">{user.display_name}</span>
                  <span className="block text-[12px] ds-faint">
                    {ROLE_LABEL[role]}, <span className="mono">{shortAddr(user.address)}</span>
                  </span>
                </span>
              </Link>
            </div>
          </header>

          <main id="main" className="mx-auto w-full max-w-[1420px] flex-1 px-6 py-7 lg:px-8">{children}</main>

          <footer className="ds-foot">
            <ShieldAlert className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
            <span>{t("footer.disclaimerBody")}</span>
            {config && (
              <span className="mono" data-no-i18n="true">
                {config.network_name}, {config.rpc_url}
              </span>
            )}
          </footer>
        </div>

        <div role="status" aria-live="polite" className={toast ? `ds-toast ${toast.kind === "ok" ? "is-ok" : "is-err"}` : "sr-only"}>
          {toast?.text}
        </div>
      </div>
    </Ctx.Provider>
  );
}
