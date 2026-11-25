"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { KeyRound, UserPlus } from "lucide-react";
import { AuthBrandPanel } from "@/components/AuthBrandPanel";
import { api, type LabUser, type PublicConfig } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ROLE_LABEL, friendlyError, shortAddr } from "@/lib/format";
import { LanguageSwitcher } from "@/components/ui/LanguageSwitcher";

export default function LoginPage() {
  const [accounts, setAccounts] = useState<LabUser[]>([]);
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [needPassword, setNeedPassword] = useState<string | null>(null);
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
    api.config().then(setConfig).catch(() => setConfig(null));
  }, []);

  async function pick(a: LabUser) {
    if (a.self_registered) {
      setNeedPassword(a.username);
      return;
    }
    setBusy(a.username);
    setError("");
    try {
      await login(a.username);
    } catch (e) {
      setError(friendlyError(e));
      setBusy("");
    }
  }

  async function onPassword(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    const username = String(fd.get("username") || "").trim();
    setBusy(username);
    setError("");
    try {
      await login(username, String(fd.get("password") || ""));
    } catch (err) {
      setError(friendlyError(err));
      setBusy("");
    }
  }

  const lab = accounts.filter((a) => !a.self_registered);
  const registered = accounts.filter((a) => a.self_registered);

  return (
    <main className="grid min-h-screen bg-slate-50 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
      <AuthBrandPanel config={config} />
      <section className="flex flex-col px-5 py-8 sm:px-10">
        <div className="flex justify-end">
          <LanguageSwitcher />
        </div>
        <div className="mx-auto w-full max-w-md flex-1 py-8">
          <h1 className="text-xl font-semibold tracking-tight text-slate-900">Đăng nhập</h1>
          <p className="mt-1 text-[13px] text-slate-500">
            Chọn một tài khoản lab (khóa ví được backend giữ hộ) hoặc đăng nhập bằng mật khẩu nếu bạn đã tự đăng ký.
          </p>

          {error && (
            <p className="mt-4 rounded-lg bg-[var(--danger-soft)] px-3 py-2 text-[13px] text-[var(--danger)]">{error}</p>
          )}

          <div className="mt-5 text-[11px] font-semibold tracking-wider text-slate-500 uppercase">Tài khoản lab</div>
          <div className="card mt-2 divide-y divide-[var(--line)]">
            {lab.map((a) => (
              <button
                key={a.id}
                disabled={!!busy}
                onClick={() => void pick(a)}
                className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left transition hover:bg-slate-50 disabled:opacity-60"
              >
                <div className="flex items-center gap-3">
                  <span className="grid h-9 w-9 place-items-center rounded-full bg-blue-50 text-[13px] font-semibold text-blue-700">
                    {a.display_name.slice(0, 1)}
                  </span>
                  <div>
                    <div className="font-medium text-slate-900">{a.display_name}</div>
                    <div className="mono text-[var(--muted)]">{shortAddr(a.address)}</div>
                  </div>
                </div>
                <span className="badge badge-info">{busy === a.username ? "…" : ROLE_LABEL[a.role_label] ?? a.role_label}</span>
              </button>
            ))}
          </div>

          <div className="mt-6 text-[11px] font-semibold tracking-wider text-slate-500 uppercase">Đăng nhập bằng mật khẩu</div>
          <form className="card mt-2 grid gap-3 p-4" onSubmit={onPassword}>
            <label className="block">
              <span className="label">Tên đăng nhập</span>
              <select
                className="input"
                name="username"
                value={needPassword ?? ""}
                onChange={(e) => setNeedPassword(e.target.value)}
                required
              >
                <option value="" disabled>
                  {registered.length ? "Chọn tài khoản đã đăng ký" : "Chưa có tài khoản tự đăng ký"}
                </option>
                {registered.map((a) => (
                  <option key={a.id} value={a.username}>
                    {a.display_name} ({a.username})
                  </option>
                ))}
              </select>
            </label>
            <label className="block">
              <span className="label">Mật khẩu</span>
              <div className="relative">
                <KeyRound className="pointer-events-none absolute top-1/2 left-2.5 h-4 w-4 -translate-y-1/2 text-slate-400" strokeWidth={1.75} />
                <input className="input pl-8" name="password" type="password" required autoComplete="current-password" />
              </div>
            </label>
            <button className="btn" type="submit" disabled={!!busy || !needPassword}>
              {busy && busy === needPassword ? "Đang đăng nhập…" : "Đăng nhập"}
            </button>
          </form>

          <Link
            href="/register"
            className="mt-6 flex items-center justify-center gap-2 rounded-lg border border-dashed border-slate-300 px-4 py-3 text-[13px] font-medium text-blue-700 hover:bg-white"
          >
            <UserPlus className="h-4 w-4" strokeWidth={1.75} />
            Chưa có tài khoản? Đăng ký nhà đầu tư
          </Link>
        </div>
      </section>
    </main>
  );
}
