"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight } from "lucide-react";
import { AuthFrame } from "@/components/AuthBrandPanel";
import { api, type LabUser, type PublicConfig } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ROLE_LABEL, friendlyError, shortAddr } from "@/lib/format";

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
    api.config().then(setConfig).catch(() => setConfig(null));
    api
      .accounts()
      .then(setAccounts)
      .catch(() => {
        // Outside LAB_MODE, GET /auth/accounts intentionally returns 404.
        setAccounts([]);
      });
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
    if (!username) return;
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
  const labMode = config ? config.lab_mode : accounts.length > 0;
  const showSelect = labMode && registered.length > 0;

  return (
    <AuthFrame
      config={config}
      nav={
        <Link href="/" className="ds-btn ds-btn-quiet ds-btn-sm">
          Trang giới thiệu
        </Link>
      }
    >
      <h1>Đăng nhập</h1>
      <p className="ds-muted" style={{ marginTop: 6 }}>
        {labMode
          ? "Tài khoản lab vào thẳng bằng một lần bấm; tài khoản nhà đầu tư tự đăng ký dùng mật khẩu."
          : "Đăng nhập bằng tên tài khoản và mật khẩu đã đăng ký."}
      </p>

      {error && (
        <p className="ds-err-box" role="alert" style={{ marginTop: 16 }}>
          {error}
        </p>
      )}

      {(labMode && (lab.length > 0 || config == null)) && (
        <section className="ds-panel" style={{ marginTop: 24 }} aria-labelledby="lab-accounts">
          <div className="ds-panel-head" style={{ flexDirection: "column", alignItems: "flex-start", gap: 4 }}>
            <h2 id="lab-accounts">Tài khoản lab</h2>
            <span className="ds-faint">Lab: đăng nhập bằng mật khẩu; giao dịch được ký bằng ví trên trình duyệt</span>
          </div>
          <ul className="ds-acct-list">
            {lab.map((a) => (
              <li key={a.id}>
                <button type="button" disabled={!!busy} onClick={() => void pick(a)} className="ds-acct">
                  <span className="ds-avatar" aria-hidden="true">
                    {a.display_name.slice(0, 1)}
                  </span>
                  <span className="ds-acct-who">
                    <strong>{a.display_name}</strong>
                    <span className="ds-hash ds-faint">{shortAddr(a.address)}</span>
                  </span>
                  <span className="ds-tag ds-tone-neutral">{busy === a.username ? "Đang vào…" : (ROLE_LABEL[a.role_label] ?? a.role_label)}</span>
                  <ArrowRight className="ds-acct-go" aria-hidden="true" strokeWidth={1.5} />
                </button>
              </li>
            ))}
            {lab.length === 0 && !error && <li className="ds-empty">Đang tải tài khoản…</li>}
          </ul>
        </section>
      )}

      <form className="ds-panel" style={{ marginTop: 16 }} onSubmit={onPassword} aria-labelledby="pw-login">
        <div className="ds-panel-head">
          <h2 id="pw-login">Đăng nhập bằng mật khẩu</h2>
        </div>
        <div className="ds-panel-body ds-stack">
          <div className="ds-field">
            <label htmlFor="username">Tài khoản</label>
            {showSelect ? (
              <select id="username" className="ds-input" name="username" value={needPassword ?? ""} onChange={(e) => setNeedPassword(e.target.value)} required>
                <option value="" disabled>
                  Chọn tài khoản đã đăng ký
                </option>
                {registered.map((a) => (
                  <option key={a.id} value={a.username}>
                    {a.display_name} ({a.username})
                  </option>
                ))}
              </select>
            ) : (
              <input
                id="username"
                className="ds-input"
                name="username"
                type="text"
                autoComplete="username"
                placeholder="Tên đăng nhập…"
                value={needPassword ?? ""}
                onChange={(e) => setNeedPassword(e.target.value)}
                required
              />
            )}
          </div>
          <div className="ds-field">
            <label htmlFor="password">Mật khẩu</label>
            <input id="password" className="ds-input" name="password" type="password" required autoComplete="current-password" />
          </div>
          <button className="ds-btn ds-btn-primary ds-block" type="submit" disabled={!!busy || !(needPassword ?? "").trim()}>
            {busy && busy === needPassword ? "Đang đăng nhập…" : "Đăng nhập"}
          </button>
        </div>
      </form>

      <p className="ds-muted" style={{ marginTop: 20 }}>
        Chưa có tài khoản?{" "}
        <Link href="/register" className="ds-link">
          Đăng ký nhà đầu tư
        </Link>
      </p>
    </AuthFrame>
  );
}
