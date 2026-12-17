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
import { friendlyError, roleLabel, shortAddr, toRaw, usdc, USDC_DECIMALS } from "@/lib/format";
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

type NavItem = { href: string; labelKey: string; icon: LucideIcon };
type NavGroup = { titleKey: string; items: NavItem[] };

/** Sidebar per role. Roles stay separated: only compliance sees freeze / recovery transfer. */
const NAV: Record<Role, NavGroup[]> = {
  admin: [
    {
      titleKey: "nav.group.platformAdmin",
      items: [
        { href: "/dashboard", labelKey: "nav.overview", icon: LayoutDashboard },
        { href: "/dashboard/roles", labelKey: "nav.roles", icon: Users },
        { href: "/dashboard/review", labelKey: "nav.listingReview", icon: ClipboardCheck },
        { href: "/dashboard/offerings", labelKey: "nav.offerings", icon: Landmark },
      ],
    },
    {
      titleKey: "nav.group.oversight",
      items: [
        { href: "/dashboard/sync", labelKey: "nav.sync", icon: RefreshCcw },
        { href: "/dashboard/audit", labelKey: "nav.auditLog", icon: FileText },
        { href: "/dashboard/auditor", labelKey: "nav.auditor", icon: SearchCheck },
        { href: "/dashboard/network", labelKey: "nav.network", icon: Network },
        { href: "/dashboard/dividends", labelKey: "nav.dividends", icon: Coins },
        { href: "/dashboard/operations", labelKey: "nav.operations", icon: Wrench },
        { href: "/dashboard/corporate-actions", labelKey: "nav.corporateActions", icon: Banknote },
        { href: "/dashboard/disclosures", labelKey: "nav.disclosures", icon: Megaphone },
        { href: "/dashboard/tickets", labelKey: "nav.tickets", icon: MessageSquareWarning },
        { href: "/dashboard/governance", labelKey: "nav.governanceAdmin", icon: Vote },
        { href: "/dashboard/valuation", labelKey: "nav.valuation", icon: Calculator },
      ],
    },
  ],
  compliance: [
    {
      titleKey: "nav.group.compliance",
      items: [
        { href: "/dashboard", labelKey: "nav.kycVerified", icon: ShieldCheck },
        { href: "/dashboard/review", labelKey: "nav.dossiersKycReview", icon: ClipboardCheck },
        { href: "/dashboard/offerings", labelKey: "nav.offerings", icon: Landmark },
        { href: "/dashboard/rules", labelKey: "nav.rules", icon: Scale },
        { href: "/dashboard/freeze", labelKey: "nav.freeze", icon: Snowflake },
        { href: "/dashboard/forced", labelKey: "nav.forced", icon: Gavel },
        { href: "/dashboard/aml", labelKey: "nav.aml", icon: ShieldAlert },
        { href: "/dashboard/tickets", labelKey: "nav.tickets", icon: MessageSquareWarning },
      ],
    },
    {
      titleKey: "nav.group.oversight",
      items: [
        { href: "/dashboard/sync", labelKey: "nav.sync", icon: RefreshCcw },
        { href: "/dashboard/audit", labelKey: "nav.auditLog", icon: FileText },
        { href: "/dashboard/network", labelKey: "nav.network", icon: Network },
        { href: "/dashboard/dividends", labelKey: "nav.dividends", icon: Coins },
        { href: "/dashboard/governance", labelKey: "nav.governance", icon: Vote },
        { href: "/dashboard/valuation", labelKey: "nav.valuation", icon: Calculator },
      ],
    },
  ],
  issuer: [
    {
      titleKey: "nav.group.issuance",
      items: [
        { href: "/dashboard", labelKey: "nav.assets", icon: Building2 },
        { href: "/dashboard/offerings", labelKey: "nav.offerings", icon: Landmark },
        { href: "/dashboard/sale", labelKey: "nav.legacySale", icon: Store },
        { href: "/dashboard/transfer", labelKey: "nav.transfer", icon: ArrowLeftRight },
        { href: "/dashboard/dividends", labelKey: "nav.distribute", icon: Coins },
        { href: "/dashboard/operations", labelKey: "nav.operations", icon: Wrench },
        { href: "/dashboard/corporate-actions", labelKey: "nav.corporateActions", icon: Banknote },
        { href: "/dashboard/disclosures", labelKey: "nav.disclosures", icon: Megaphone },
        { href: "/dashboard/governance", labelKey: "nav.governance", icon: Vote },
        { href: "/dashboard/valuation", labelKey: "nav.valuation", icon: Calculator },
      ],
    },
    {
      titleKey: "nav.group.oversight",
      items: [
        { href: "/dashboard/sync", labelKey: "nav.sync", icon: RefreshCcw },
        { href: "/dashboard/network", labelKey: "nav.network", icon: Network },
      ],
    },
  ],
  investor: [
    {
      titleKey: "nav.group.investing",
      items: [
        { href: "/dashboard", labelKey: "nav.portfolio", icon: Wallet },
        { href: "/dashboard/kyc", labelKey: "nav.kycWallets", icon: ShieldCheck },
        { href: "/dashboard/offerings", labelKey: "nav.offerings", icon: Landmark },
        { href: "/dashboard/sale", labelKey: "nav.legacySale", icon: Store },
        { href: "/dashboard/trading", labelKey: "nav.trading", icon: ListChecks },
        { href: "/dashboard/transfer", labelKey: "nav.transfer", icon: ArrowLeftRight },
        { href: "/dashboard/dividends", labelKey: "nav.income", icon: Coins },
        { href: "/dashboard/corporate-actions", labelKey: "nav.corporateActions", icon: Banknote },
        { href: "/dashboard/tickets", labelKey: "nav.tickets", icon: MessageSquareWarning },
        { href: "/dashboard/governance", labelKey: "nav.governance", icon: Vote },
        { href: "/dashboard/valuation", labelKey: "nav.valuation", icon: Calculator },
        { href: "/dashboard/network", labelKey: "nav.network", icon: Network },
      ],
    },
  ],
  appraiser: [
    {
      titleKey: "nav.group.appraisal",
      items: [
        { href: "/dashboard", labelKey: "nav.appraiserQueue", icon: ClipboardCheck },
        { href: "/dashboard/valuation", labelKey: "nav.valuation", icon: Calculator },
        { href: "/dashboard/dossiers", labelKey: "nav.assetDossiers", icon: Building2 },
      ],
    },
    {
      titleKey: "nav.group.system",
      items: [{ href: "/dashboard/network", labelKey: "nav.network", icon: Network }],
    },
  ],
  property_manager: [
    {
      titleKey: "nav.group.operations",
      items: [
        { href: "/dashboard", labelKey: "nav.opsOverview", icon: Building2 },
        { href: "/dashboard/operations", labelKey: "nav.operations", icon: Wrench },
        { href: "/dashboard/offerings", labelKey: "nav.offerings", icon: Landmark },
      ],
    },
    {
      titleKey: "nav.group.system",
      items: [{ href: "/dashboard/network", labelKey: "nav.network", icon: Network }],
    },
  ],
  auditor: [
    {
      titleKey: "nav.group.auditReadOnly",
      items: [
        { href: "/dashboard", labelKey: "nav.auditOverview", icon: LayoutDashboard },
        { href: "/dashboard/auditor", labelKey: "nav.auditor", icon: SearchCheck },
        { href: "/dashboard/audit", labelKey: "nav.auditLog", icon: FileText },
        { href: "/dashboard/sync", labelKey: "nav.sync", icon: RefreshCcw },
        { href: "/dashboard/dossiers", labelKey: "nav.issuanceDossiers", icon: ClipboardCheck },
        { href: "/dashboard/offerings", labelKey: "nav.offerings", icon: Landmark },
        { href: "/dashboard/operations", labelKey: "nav.operations", icon: Wrench },
        { href: "/dashboard/dividends", labelKey: "nav.periodReports", icon: Coins },
        { href: "/dashboard/tickets", labelKey: "nav.tickets", icon: MessageSquareWarning },
        { href: "/dashboard/valuation", labelKey: "nav.valuation", icon: Calculator },
        { href: "/dashboard/network", labelKey: "nav.network", icon: Network },
      ],
    },
  ],
};

const COMMON: NavItem[] = [
  { href: "/dashboard/notifications", labelKey: "nav.notifications", icon: Bell },
  { href: "/dashboard/profile", labelKey: "nav.profile", icon: UserCircle },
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
  if (href === "/dashboard") return path === "/dashboard" || (role === "issuer" && path.startsWith("/dashboard/dossiers"));
  if (href === "/dashboard/trading") return path.startsWith("/dashboard/trading") || path.startsWith("/dashboard/market");
  return path.startsWith(href);
}

function currentLabelKey(role: Role, path: string): string {
  if (path.startsWith("/dashboard/assets/")) return "nav.crumb.assetDetail";
  if (/^\/dashboard\/offerings\/\d+/.test(path)) return "nav.crumb.offeringDetail";
  if (/^\/dashboard\/dossiers\/new/.test(path)) return "nav.crumb.newDossier";
  if (/^\/dashboard\/dossiers\/\d+/.test(path)) return "nav.crumb.dossier";
  if (path.startsWith("/dashboard/dossiers")) return "nav.issuanceDossiers";
  if (path.startsWith("/dashboard/kyc")) return "nav.kycWallets";
  if (path.startsWith("/dashboard/trading") || path.startsWith("/dashboard/market")) return "nav.trading";
  for (const g of NAV[role] ?? NAV.investor) {
    for (const item of g.items) if (isActive(path, item.href, role)) return item.labelKey;
  }
  for (const item of COMMON) if (isActive(path, item.href, role)) return item.labelKey;
  return "nav.overview";
}

export function AppShell({ allow, children }: { allow?: Role[]; children: ReactNode }) {
  const { user, loading, logout } = useAuth();
  const { lang, t } = useLanguage();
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
      setToast({ text: t("shell.faucetOk"), kind: "ok" });
    } catch (err) {
      fail(err);
    } finally {
      setFauceting(false);
    }
  };

  if (loading || !user || !allowed) return <main className="min-h-screen bg-[var(--ds-paper)]" />;

  const navItemClass = (active: boolean) => `ds-nav-item${active ? " is-active" : ""}`;

  const networkLabel = config ? t("common.demoEnv") : t("common.connecting");
  const networkTooltip = config
    ? `${config.network_name}${config.chain_id != null ? ` · ID ${config.chain_id}` : ""}`
    : undefined;
  const p2pOn = config?.p2p_transfer_enabled === true;
  const displayRole = roleLabel(role, lang);

  return (
    <Ctx.Provider value={{ role, notify, fail, usdcRaw, refreshUsdc, config }}>
      <div className="flex min-h-screen bg-[var(--ds-paper)] text-[var(--ds-ink)]">
        <a href="#main" className="ds-skip">
          {t("common.skipMenu")}
        </a>
        <aside className={`ds-side${collapsed ? " is-collapsed" : ""}`} aria-label={t("nav.aria.mainMenu")}>
          <div className="sticky top-0 flex h-screen flex-col">
            <div className="ds-side-head">
              <Link
                href="/dashboard"
                className="ds-brand-link"
                aria-label={t("brand.dashboardAria", { app: APP_NAME })}
              >
                <span className="ds-brand-mark" aria-hidden="true">
                  Đ
                </span>
                {!collapsed && (
                  <span className="min-w-0">
                    <span className="ds-brand-name">{APP_NAME}</span>
                    <span className="ds-brand-role">{displayRole}</span>
                  </span>
                )}
              </Link>
              <button
                type="button"
                onClick={toggleCollapsed}
                aria-label={collapsed ? t("nav.expandMenu") : t("nav.collapseMenu")}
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

            <nav className="flex-1 space-y-4 overflow-y-auto py-4" aria-label={t("nav.aria.features")}>
              {(NAV[role] ?? NAV.investor).map((group) => {
                const items = group.items.filter((item) => p2pOn || item.href !== "/dashboard/transfer");
                if (items.length === 0) return null;
                return (
                  <div key={group.titleKey} className="space-y-0.5">
                    {!collapsed && <div className="ds-nav-title">{t(group.titleKey)}</div>}
                    {items.map((item) => {
                      const active = isActive(path, item.href, role);
                      const label = t(item.labelKey);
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
                  const label = t(item.labelKey);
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
                <Link href="/" title={collapsed ? t("nav.landingPage") : undefined} className={navItemClass(false)}>
                  <Home className="h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                  {!collapsed ? (
                    <span className="truncate">{t("nav.landingPage")}</span>
                  ) : (
                    <span className="sr-only">{t("nav.landingPage")}</span>
                  )}
                </Link>
                <button
                  type="button"
                  title={collapsed ? t("nav.logout") : undefined}
                  onClick={async () => {
                    await logout();
                    router.push("/login");
                  }}
                  className={`${navItemClass(false)} w-[calc(100%-1rem)]`}
                >
                  <LogOut className="h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                  {!collapsed ? <span>{t("nav.logout")}</span> : <span className="sr-only">{t("nav.logout")}</span>}
                </button>
              </div>
            </nav>

            <div className="ds-side-foot">
              <SyncHealthBadge compact={collapsed} role={role} />
              <div className="ds-net" title={networkTooltip}>
                <span className={`ds-net-dot${config ? " is-up" : ""}`} aria-hidden="true" />
                {!collapsed && <span className="truncate">{networkLabel}</span>}
              </div>
            </div>
          </div>
        </aside>

        <div className="flex min-w-0 flex-1 flex-col">
          <header className="ds-top">
            <nav aria-label={t("nav.aria.breadcrumb")} className="ds-top-crumbs">
              <span className="hidden md:inline">{displayRole}</span>
              <span className="hidden md:inline" aria-hidden="true">
                /
              </span>
              <span className="ds-top-here">{t(currentLabelKey(role, path))}</span>
            </nav>

            <div className="ml-auto flex shrink-0 items-center gap-2.5">
              {holdsFunds && (
                <div className="ds-chip">
                  <span className="ds-faint">mUSDC</span>
                  <span className="num font-semibold">{usdcRaw == null ? "…" : usdc(usdcRaw, false, lang)}</span>
                  {labMode && (
                    <button
                      type="button"
                      onClick={faucet}
                      disabled={fauceting}
                      title={t("shell.faucetTitle")}
                      className="ds-chip-btn"
                    >
                      {t("shell.faucetBtn")}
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
                    {displayRole}, <span className="mono">{shortAddr(user.address)}</span>
                  </span>
                </span>
              </Link>
            </div>
          </header>

          <main id="main" className="mx-auto w-full max-w-[1420px] flex-1 px-6 py-7 lg:px-8">
            {children}
          </main>

          <footer className="ds-foot">
            <ShieldAlert className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
            <span>{t("footer.disclaimerBody")}</span>
          </footer>
        </div>

        <div
          role="status"
          aria-live="polite"
          className={toast ? `ds-toast ${toast.kind === "ok" ? "is-ok" : "is-err"}` : "sr-only"}
        >
          {toast?.text}
        </div>
      </div>
    </Ctx.Provider>
  );
}
