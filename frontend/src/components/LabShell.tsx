"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { USDC_DECIMALS, fromRaw, toRaw } from "@/lib/format";

const LINKS = [
  { href: "/dashboard", label: "Tổng quan" },
  { href: "/dashboard/sale", label: "Sơ cấp" },
  { href: "/dashboard/market", label: "Thị trường" },
];

export function LabShell({ children }: { children: ReactNode }) {
  const { user, loading, logout } = useAuth();
  const router = useRouter();
  const path = usePathname();
  const [usdc, setUsdc] = useState("");
  const [note, setNote] = useState("");

  const reloadUsdc = useCallback(async () => {
    const bal = await api.usdcMe();
    setUsdc(fromRaw(bal.balance, USDC_DECIMALS, "mUSDC"));
  }, []);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  useEffect(() => {
    if (user) void reloadUsdc().catch((e: Error) => setNote(e.message));
  }, [user, reloadUsdc]);

  if (loading || !user) {
    return (
      <main className="grid min-h-screen place-items-center">
        <p className="text-[var(--muted)]">Đang tải…</p>
      </main>
    );
  }

  async function onFaucet() {
    setNote("");
    try {
      const res = await api.faucet(toRaw("10000", USDC_DECIMALS));
      setUsdc(fromRaw(res.balance, USDC_DECIMALS, "mUSDC"));
      setNote(`Đã mint 10.000 mUSDC · tx ${res.tx_hash}`);
    } catch (err) {
      setNote(err instanceof Error ? err.message : "Faucet failed");
    }
  }

  return (
    <main className="mx-auto max-w-5xl space-y-8 px-6 py-10">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-sm uppercase tracking-[0.18em] text-[var(--muted)]">ttcs-RWA lab · tuần 2</p>
          <h1 className="text-3xl font-semibold" style={{ fontFamily: "var(--font-fraunces), serif" }}>
            {user.display_name}
          </h1>
          <p className="text-sm text-[var(--muted)]">
            {user.role_label} · <span className="font-mono">{user.address}</span>
          </p>
          <p className="mt-1 text-sm">
            mUSDC: <span className="font-mono">{usdc || "…"}</span>
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button className="btn" onClick={() => void onFaucet()}>
            Nhận 10.000 mUSDC
          </button>
          <button
            className="btn btn-ghost"
            onClick={() => {
              logout();
              router.push("/login");
            }}
          >
            Đăng xuất
          </button>
        </div>
      </header>

      <nav className="flex flex-wrap gap-2">
        {LINKS.map((link) => {
          const active = path === link.href;
          return (
            <Link
              key={link.href}
              href={link.href}
              className={active ? "btn" : "btn btn-ghost"}
            >
              {link.label}
            </Link>
          );
        })}
      </nav>

      {note && (
        <p className="panel break-all px-4 py-3 text-sm text-[var(--accent)]" style={{ background: "var(--accent-soft)" }}>
          {note}
        </p>
      )}

      {children}
    </main>
  );
}
