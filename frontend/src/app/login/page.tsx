"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight, KeyRound, UserPlus } from "lucide-react";
import { AuthBrandPanel } from "@/components/AuthBrandPanel";
import { api, type LabUser, type PublicConfig } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ROLE_LABEL, friendlyError, shortAddr } from "@/lib/format";
import { LanguageSwitcher } from "@/components/ui/LanguageSwitcher";
import { StatusBadge, type BadgeVariant } from "@/components/ui/StatusBadge";

const ROLE_BADGE_VARIANT: Record<string, BadgeVariant> = {
  admin: "purple",
  issuer: "warning",
  compliance: "info",
  investor: "success",
};

export default function LoginPage() {
  const [accounts, setAccounts] = useState<LabUser[]>([]);
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [needPassword, setNeedPassword] = useState<string | null>(null);
  const { user, login } = useAuth();
  const router = useRouter();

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
    <main className="grid min-h-screen bg-[#EEF1F4] text-[#142030] lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
      <AuthBrandPanel config={config} />
      <section className="flex flex-col px-5 py-7 sm:px-10">
        <div className="flex items-center justify-between gap-3">
          <Link href="/" className="font-mono text-xs font-medium text-[#142030]/60 transition-colors hover:text-[#142030]">
            ← Về trang chủ
          </Link>
          <LanguageSwitcher />
        </div>

        <div className="mx-auto w-full max-w-lg flex-1 py-8">
          <div className="mb-1 text-[11px] font-semibold text-[#2C5584]">
            Cổng xác thực vai trò
          </div>
          <h1 className="text-2xl font-bold tracking-tight text-[#142030]">
            Đăng nhập{" "}
            <span className="font-cormorant font-semibold text-[#2C5584]">tài khoản</span>
          </h1>
          <p className="mt-1.5 text-[13px] leading-relaxed text-[#142030]/65">
            Chọn nhanh tài khoản trải nghiệm lab (khóa ví được backend giữ hộ) hoặc đăng nhập bằng mật khẩu nếu bạn đã tự đăng ký.
          </p>

          {error && (
            <p className="mt-4 rounded-xl border border-[#AD2417]/20 bg-[#FBE7E4] px-3.5 py-2.5 text-[13px] text-[#AD2417]">
              {error}
            </p>
          )}

          <div className="mt-6 text-[10.5px] font-semibold text-[#142030]/55">
            Tài khoản lab trải nghiệm nhanh
          </div>
          <div className="card mt-2 divide-y divide-[#142030]/10 overflow-hidden">
            {lab.map((a) => (
              <button
                key={a.id}
                disabled={!!busy}
                onClick={() => void pick(a)}
                className="group flex w-full items-center justify-between gap-3 px-4 py-3.5 text-left transition-colors hover:bg-[#EEF1F4]/70 disabled:opacity-60 cursor-pointer"
              >
                <div className="flex items-center gap-3 min-w-0">
                  <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-[#142030] text-[13px] font-bold text-[#8FD3C1] transition-transform group-hover:scale-105">
                    {a.display_name.slice(0, 1)}
                  </span>
                  <div className="min-w-0">
                    <div className="truncate font-semibold text-[#142030]">{a.display_name}</div>
                    <div className="mono text-[#142030]/55">{shortAddr(a.address)}</div>
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <StatusBadge variant={ROLE_BADGE_VARIANT[a.role_label] ?? "neutral"} dot>
                    {busy === a.username ? "…" : ROLE_LABEL[a.role_label] ?? a.role_label}
                  </StatusBadge>
                  <ArrowRight className="h-3.5 w-3.5 text-[#142030]/35 transition-transform group-hover:translate-x-0.5 group-hover:text-[#2C5584]" />
                </div>
              </button>
            ))}
          </div>

          <div className="mt-6 text-[10.5px] font-semibold text-[#142030]/55">
            Đăng nhập bằng mật khẩu
          </div>
          <form className="card mt-2 grid gap-3.5 p-5" onSubmit={onPassword}>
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
                <KeyRound className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-[#142030]/40" strokeWidth={1.75} />
                <input className="input pl-9" name="password" type="password" required autoComplete="current-password" />
              </div>
            </label>
            <button className="btn" type="submit" disabled={!!busy || !needPassword}>
              {busy && busy === needPassword ? "Đang đăng nhập…" : "Đăng nhập"}
            </button>
          </form>

          <Link
            href="/register"
            className="mt-5 flex items-center justify-center gap-2 rounded-2xl border border-dashed border-[#2C5584]/50 bg-white/60 px-4 py-3.5 text-[13px] font-semibold text-[#142030] transition-colors hover:border-[#142030]/40 hover:bg-white"
          >
            <UserPlus className="h-4 w-4 text-[#2C5584]" strokeWidth={1.75} />
            Chưa có tài khoản? Đăng ký nhà đầu tư
          </Link>
        </div>
      </section>
    </main>
  );
}
