"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, type LabUser } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ROLE_LABEL, friendlyError, shortAddr } from "@/lib/format";

export default function LoginPage() {
  const [accounts, setAccounts] = useState<LabUser[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const { user, login } = useAuth();
  const router = useRouter();

  // Once logged in, go to the dashboard. In `next dev` the first visit to
  // /dashboard compiles the page and the hot-reload that follows can drop the
  // client-side navigation, leaving the user on /login. Fall back to a full
  // page load if we are still here shortly after.
  useEffect(() => {
    if (!user) return;
    router.replace("/dashboard");
    const t = setTimeout(() => {
      if (window.location.pathname.startsWith("/login")) window.location.assign("/dashboard");
    }, 2500);
    return () => clearTimeout(t);
  }, [user, router]);

  useEffect(() => {
    api
      .accounts()
      .then(setAccounts)
      .catch((e: unknown) => setError(friendlyError(e)));
  }, []);

  async function pick(username: string) {
    setBusy(username);
    setError("");
    try {
      await login(username);
    } catch (e) {
      setError(friendlyError(e));
      setBusy("");
    }
  }

  return (
    <main className="grid min-h-screen place-items-center px-5 py-10">
      <div className="w-full max-w-md">
        <div className="mb-6 flex items-center gap-3">
          <span className="grid h-10 w-10 place-items-center rounded-lg bg-[var(--accent)] text-base font-bold text-white">
            R
          </span>
          <div>
            <h1 className="text-lg font-semibold leading-tight">RWA Bất động sản</h1>
            <p className="text-xs text-[var(--muted)]">Chọn tài khoản để đăng nhập</p>
          </div>
        </div>

        {error && (
          <p className="mb-3 rounded-lg bg-[var(--danger-soft)] px-3 py-2 text-[13px] text-[var(--danger)]">{error}</p>
        )}

        <div className="card divide-y divide-[var(--line)]">
          {accounts.map((a) => (
            <button
              key={a.id}
              disabled={!!busy}
              onClick={() => pick(a.username)}
              className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left transition hover:bg-[#f7f8f6] disabled:opacity-60"
            >
              <div className="flex items-center gap-3">
                <span className="grid h-9 w-9 place-items-center rounded-full bg-[#eef0ed] text-[13px] font-semibold text-[var(--muted)]">
                  {a.display_name.slice(0, 1)}
                </span>
                <div>
                  <div className="font-medium">{a.display_name}</div>
                  <div className="mono text-[var(--muted)]">{shortAddr(a.address)}</div>
                </div>
              </div>
              <span className="badge">{busy === a.username ? "…" : ROLE_LABEL[a.role_label] ?? a.role_label}</span>
            </button>
          ))}
        </div>
      </div>
    </main>
  );
}
