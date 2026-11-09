"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, type LabUser } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export default function LoginPage() {
  const [accounts, setAccounts] = useState<LabUser[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const { user, login } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (user) router.replace("/dashboard");
  }, [user, router]);

  useEffect(() => {
    api
      .accounts()
      .then(setAccounts)
      .catch((e: Error) => setError(e.message));
  }, []);

  async function pick(username: string) {
    setBusy(true);
    setError("");
    try {
      await login(username);
      router.push("/dashboard");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Login failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-3xl flex-col justify-center gap-8 px-6 py-12">
      <header className="space-y-3">
        <p className="text-sm uppercase tracking-[0.2em] text-[var(--muted)]">Anvil lab · no MetaMask</p>
        <h1
          className="text-4xl font-semibold tracking-tight sm:text-5xl"
          style={{ fontFamily: "var(--font-fraunces), serif" }}
        >
          ttcs-RWA
        </h1>
        <p className="max-w-xl text-[var(--muted)]">
          Chọn tài khoản lab đã seed (Anvil mnemonic). Session login + server-side signing — không dùng
          Connect Wallet.
        </p>
      </header>

      {error && (
        <p className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">{error}</p>
      )}

      <div className="grid gap-3">
        {accounts.map((a, i) => (
          <button
            key={a.id}
            disabled={busy}
            onClick={() => pick(a.username)}
            className="panel flex items-center justify-between gap-4 px-5 py-4 text-left transition hover:-translate-y-0.5"
          >
            <div>
              <div className="font-semibold">{a.display_name}</div>
              <div className="text-sm text-[var(--muted)]">
                @{a.username} · {a.role_label}
              </div>
              <div className="mt-1 font-mono text-xs text-[var(--muted)]">{a.address}</div>
            </div>
            <span className="btn">Đăng nhập</span>
          </button>
        ))}
      </div>
    </main>
  );
}
