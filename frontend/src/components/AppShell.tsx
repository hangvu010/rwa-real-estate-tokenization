"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ROLE_LABEL, friendlyError, shortAddr, usdc } from "@/lib/format";

type Role = "admin" | "compliance" | "issuer" | "investor";

const NAV: Record<Role, { href: string; label: string }[]> = {
  admin: [
    { href: "/dashboard", label: "Tổng quan" },
    { href: "/dashboard/roles", label: "Vai trò" },
  ],
  compliance: [
    { href: "/dashboard", label: "KYC & whitelist" },
    { href: "/dashboard/rules", label: "Luật tuân thủ" },
    { href: "/dashboard/freeze", label: "Đóng băng" },
    { href: "/dashboard/forced", label: "Chuyển cưỡng chế" },
  ],
  issuer: [
    { href: "/dashboard", label: "Tài sản" },
    { href: "/dashboard/mint", label: "Mint" },
    { href: "/dashboard/sale", label: "Bán sơ cấp" },
    { href: "/dashboard/transfer", label: "Chuyển token" },
  ],
  investor: [
    { href: "/dashboard", label: "Danh mục" },
    { href: "/dashboard/sale", label: "Sơ cấp" },
    { href: "/dashboard/market", label: "Thị trường" },
    { href: "/dashboard/transfer", label: "Chuyển token" },
  ],
};

const HOLDS_FUNDS: Role[] = ["issuer", "investor"];

type Toast = { text: string; kind: "ok" | "err" } | null;

type ShellCtx = {
  role: Role;
  notify: (text: string, kind?: "ok" | "err") => void;
  fail: (err: unknown) => void;
  usdcRaw: string | null;
  refreshUsdc: () => Promise<void>;
};

const Ctx = createContext<ShellCtx | null>(null);

export function useShell() {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useShell outside AppShell");
  return ctx;
}

export function AppShell({ allow, children }: { allow?: Role[]; children: ReactNode }) {
  const { user, loading, logout } = useAuth();
  const router = useRouter();
  const path = usePathname();
  const [toast, setToast] = useState<Toast>(null);
  const [usdcRaw, setUsdcRaw] = useState<string | null>(null);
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
    if (!toast) return;
    const t = setTimeout(() => setToast(null), toast.kind === "err" ? 6000 : 3000);
    return () => clearTimeout(t);
  }, [toast]);

  const notify = useCallback((text: string, kind: "ok" | "err" = "ok") => setToast({ text, kind }), []);
  const fail = useCallback((err: unknown) => setToast({ text: friendlyError(err), kind: "err" }), []);

  if (loading || !user || !allowed) return <main className="min-h-screen" />;

  return (
    <Ctx.Provider value={{ role, notify, fail, usdcRaw, refreshUsdc }}>
      <div className="min-h-screen">
        <header className="sticky top-0 z-20 border-b border-[var(--line)] bg-white/90 backdrop-blur">
          <div className="mx-auto flex h-14 max-w-6xl items-center gap-6 px-5">
            <Link href="/dashboard" className="flex items-center gap-2 font-semibold">
              <span className="grid h-7 w-7 place-items-center rounded-md bg-[var(--accent)] text-xs font-bold text-white">
                R
              </span>
              <span className="hidden sm:inline">RWA BĐS</span>
            </Link>
            <nav className="flex flex-1 items-center gap-1 overflow-x-auto">
              {NAV[role].map((item) => {
                const active = item.href === "/dashboard" ? path === "/dashboard" : path.startsWith(item.href);
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    className={`rounded-md px-3 py-1.5 text-[13px] font-medium whitespace-nowrap ${
                      active ? "bg-[var(--accent-soft)] text-[var(--accent)]" : "text-[var(--muted)] hover:text-[var(--ink)]"
                    }`}
                  >
                    {item.label}
                  </Link>
                );
              })}
            </nav>
            <div className="flex items-center gap-3">
              {holdsFunds && (
                <span className="hidden rounded-md bg-[#f1f3f0] px-2.5 py-1 text-xs font-semibold tabular-nums md:inline">
                  {usdcRaw == null ? "…" : usdc(usdcRaw)}
                </span>
              )}
              <div className="text-right leading-tight">
                <div className="text-[13px] font-semibold">{user.display_name}</div>
                <div className="text-[11px] text-[var(--muted)]">
                  {ROLE_LABEL[role]} · <span className="mono">{shortAddr(user.address)}</span>
                </div>
              </div>
              <button
                className="btn btn-ghost btn-sm"
                onClick={async () => {
                  await logout();
                  router.push("/login");
                }}
              >
                Thoát
              </button>
            </div>
          </div>
        </header>
        <main className="mx-auto max-w-6xl px-5 py-6">{children}</main>
        {toast && (
          <div
            role="status"
            className={`fixed right-5 bottom-5 z-30 max-w-sm rounded-lg px-4 py-3 text-[13px] font-medium shadow-lg ${
              toast.kind === "ok" ? "bg-[var(--ink)] text-white" : "bg-[var(--danger)] text-white"
            }`}
          >
            {toast.text}
          </div>
        )}
      </div>
    </Ctx.Provider>
  );
}
