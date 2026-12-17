"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight } from "lucide-react";
import { AuthFrame } from "@/components/AuthBrandPanel";
import { useLanguage } from "@/context/LanguageContext";
import { api, type LabUser, type PublicConfig } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { friendlyError, roleLabel, shortAddr } from "@/lib/format";

export default function LoginPage() {
  const { lang, t } = useLanguage();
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
    const timer = setTimeout(() => {
      if (window.location.pathname.startsWith("/login")) window.location.assign("/dashboard");
    }, 2500);
    return () => clearTimeout(timer);
  }, [user, router]);

  useEffect(() => {
    api.config().then(setConfig).catch(() => setConfig(null));
    api
      .accounts()
      .then(setAccounts)
      .catch(() => {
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

  const demoAccounts = accounts.filter((a) => !a.self_registered);
  const registered = accounts.filter((a) => a.self_registered);
  const labMode = config ? config.lab_mode : accounts.length > 0;
  const showSelect = labMode && registered.length > 0;

  return (
    <AuthFrame
      config={config}
      nav={
        <Link href="/" className="ds-btn ds-btn-quiet ds-btn-sm">
          {t("nav.landingPage")}
        </Link>
      }
    >
      <h1>{t("login.title")}</h1>
      <p className="ds-muted" style={{ marginTop: 6 }}>
        {labMode ? t("login.subDemo") : t("login.subProd")}
      </p>

      {error && (
        <p className="ds-err-box" role="alert" style={{ marginTop: 16 }}>
          {error}
        </p>
      )}

      {labMode && (demoAccounts.length > 0 || config == null) && (
        <section className="ds-panel" style={{ marginTop: 24 }} aria-labelledby="demo-accounts">
          <div className="ds-panel-head" style={{ flexDirection: "column", alignItems: "flex-start", gap: 4 }}>
            <h2 id="demo-accounts">{t("login.demoAccountsTitle")}</h2>
            <span className="ds-faint">{t("login.demoAccountsHint")}</span>
          </div>
          <ul className="ds-acct-list">
            {demoAccounts.map((a) => (
              <li key={a.id}>
                <button type="button" disabled={!!busy} onClick={() => void pick(a)} className="ds-acct">
                  <span className="ds-avatar" aria-hidden="true">
                    {a.display_name.slice(0, 1)}
                  </span>
                  <span className="ds-acct-who">
                    <strong>{a.display_name}</strong>
                    <span className="ds-hash ds-faint">{shortAddr(a.address)}</span>
                  </span>
                  <span className="ds-tag ds-tone-neutral">
                    {busy === a.username ? t("login.entering") : roleLabel(a.role_label, lang)}
                  </span>
                  <ArrowRight className="ds-acct-go" aria-hidden="true" strokeWidth={1.5} />
                </button>
              </li>
            ))}
            {demoAccounts.length === 0 && !error && <li className="ds-empty">{t("login.loadingAccounts")}</li>}
          </ul>
        </section>
      )}

      <form className="ds-panel" style={{ marginTop: 16 }} onSubmit={onPassword} aria-labelledby="pw-login">
        <div className="ds-panel-head">
          <h2 id="pw-login">{t("login.passwordTitle")}</h2>
        </div>
        <div className="ds-panel-body ds-stack">
          <div className="ds-field">
            <label htmlFor="username">{t("login.usernameLabel")}</label>
            {showSelect ? (
              <select
                id="username"
                className="ds-input"
                name="username"
                value={needPassword ?? ""}
                onChange={(e) => setNeedPassword(e.target.value)}
                required
              >
                <option value="" disabled>
                  {t("login.selectRegistered")}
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
                placeholder={t("login.usernamePlaceholder")}
                value={needPassword ?? ""}
                onChange={(e) => setNeedPassword(e.target.value)}
                required
              />
            )}
          </div>
          <div className="ds-field">
            <label htmlFor="password">{t("login.passwordLabel")}</label>
            <input id="password" className="ds-input" name="password" type="password" required autoComplete="current-password" />
          </div>
          <button className="ds-btn ds-btn-primary ds-block" type="submit" disabled={!!busy || !(needPassword ?? "").trim()}>
            {busy && busy === needPassword ? t("login.signingIn") : t("login.submit")}
          </button>
        </div>
      </form>

      <p className="ds-muted" style={{ marginTop: 20 }}>
        {t("login.noAccount")}{" "}
        <Link href="/register" className="ds-link">
          {t("login.registerCta")}
        </Link>
      </p>
    </AuthFrame>
  );
}
