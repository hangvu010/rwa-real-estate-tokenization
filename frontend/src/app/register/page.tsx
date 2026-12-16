"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Lock, Wallet } from "lucide-react";
import { AuthFrame } from "@/components/AuthBrandPanel";
import { useLanguage } from "@/context/LanguageContext";
import { api, type PublicConfig } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { friendlyError } from "@/lib/format";
import { connectWallet, injectedProvider, personalSign, walletLinkMessage } from "@/lib/wallet";

/**
 * Investor self-registration.
 */
export default function RegisterPage() {
  const { user, adopt } = useAuth();
  const { t } = useLanguage();
  const router = useRouter();
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [slots, setSlots] = useState<{ total: number; free: number } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [ownWallet, setOwnWallet] = useState(false);
  const [hasProvider, setHasProvider] = useState(false);

  useEffect(() => {
    if (user) router.replace("/dashboard");
  }, [user, router]);

  useEffect(() => {
    api.config().then(setConfig).catch(() => setConfig(null));
    api.registerSlots().then(setSlots).catch(() => setSlots(null));
    setHasProvider(injectedProvider() != null);
  }, []);

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    const password = String(fd.get("password") || "");
    if (password !== String(fd.get("password2") || "")) {
      setError(t("register.passwordMismatch"));
      return;
    }
    setBusy(true);
    setError("");
    try {
      const username = String(fd.get("username") || "").trim().toLowerCase();
      let wallet: { wallet_address?: string; wallet_signature?: string } = {};
      if (ownWallet) {
        const address = await connectWallet();
        wallet = { wallet_address: address, wallet_signature: await personalSign(address, walletLinkMessage(username, address)) };
      }
      const res = await api.register({
        ...wallet,
        username,
        password,
        display_name: String(fd.get("display_name") || "").trim(),
        email: String(fd.get("email") || "").trim(),
        full_name: String(fd.get("full_name") || "").trim(),
        cccd: String(fd.get("cccd") || "").trim(),
        note: String(fd.get("note") || ""),
      });
      adopt(res.access_token, res.user);
      router.replace("/dashboard");
    } catch (err) {
      setError(friendlyError(err));
      setBusy(false);
    }
  }

  const full = !ownWallet && slots != null && slots.free === 0;

  return (
    <AuthFrame
      config={config}
      nav={
        <Link href="/login" className="ds-btn ds-btn-quiet ds-btn-sm">
          {t("register.haveAccount")}
        </Link>
      }
    >
      <h1>{t("register.title")}</h1>
      <p className="ds-muted" style={{ marginTop: 6 }}>
        {slots ? t("register.subSlots", { free: slots.free, total: slots.total }) : t("register.sub")}
      </p>

      {error && (
        <p className="ds-err-box" role="alert" style={{ marginTop: 16 }}>
          {error}
        </p>
      )}
      {full && (
        <p className="ds-note warn" style={{ marginTop: 16 }}>
          {t("register.slotsFull")}
        </p>
      )}

      <form className="ds-panel" style={{ marginTop: 24 }} onSubmit={onSubmit}>
        <div className="ds-panel-head">
          <h2>{t("register.secAccount")}</h2>
        </div>
        <div className="ds-panel-body ds-grid2">
          <div className="ds-field">
            <label htmlFor="username">{t("register.username")}</label>
            <input
              id="username"
              className="ds-input"
              name="username"
              required
              pattern="[a-z0-9][a-z0-9._\-]{2,39}"
              title={t("register.usernameTitle")}
              placeholder="nguyenvana…"
              autoComplete="username"
              spellCheck={false}
            />
          </div>
          <div className="ds-field">
            <label htmlFor="display_name">{t("register.displayName")}</label>
            <input
              id="display_name"
              className="ds-input"
              name="display_name"
              required
              placeholder={t("register.displayNamePh")}
              autoComplete="nickname"
            />
          </div>
          <div className="ds-field" style={{ gridColumn: "1 / -1" }}>
            <label htmlFor="email">{t("register.email")}</label>
            <input
              id="email"
              className="ds-input"
              name="email"
              type="email"
              required
              placeholder={t("register.emailPh")}
              autoComplete="email"
              spellCheck={false}
            />
            <span className="ds-hint">{t("register.emailHint")}</span>
          </div>
          <div className="ds-field">
            <label htmlFor="password">{t("register.password")}</label>
            <input id="password" className="ds-input" name="password" type="password" minLength={8} required autoComplete="new-password" />
            <span className="ds-hint">{t("register.passwordHint")}</span>
          </div>
          <div className="ds-field">
            <label htmlFor="password2">{t("register.password2")}</label>
            <input id="password2" className="ds-input" name="password2" type="password" minLength={8} required autoComplete="new-password" />
          </div>
        </div>
        <div className="ds-panel-head" style={{ borderTop: "1px solid var(--ds-line)" }}>
          <h2>{t("register.secKyc")}</h2>
          <span className="ds-faint">
            <Lock className="inline h-3.5 w-3.5" aria-hidden="true" strokeWidth={1.5} /> {t("register.kycEncrypted")}
          </span>
        </div>
        <div className="ds-panel-body ds-grid2">
          <div className="ds-field">
            <label htmlFor="full_name">{t("register.fullName")}</label>
            <input id="full_name" className="ds-input" name="full_name" required autoComplete="name" />
          </div>
          <div className="ds-field">
            <label htmlFor="cccd">{t("register.cccd")}</label>
            <input id="cccd" className="ds-input num" name="cccd" required inputMode="numeric" pattern="\d{12}" maxLength={12} autoComplete="off" />
            <span className="ds-hint">{t("register.cccdHint")}</span>
          </div>
          <div className="ds-field" style={{ gridColumn: "1 / -1" }}>
            <label htmlFor="note">{t("register.note")}</label>
            <input id="note" className="ds-input" name="note" placeholder={t("register.notePh")} autoComplete="off" />
          </div>
          <fieldset className="ds-field" style={{ gridColumn: "1 / -1", border: 0, padding: 0, margin: 0 }}>
            <legend className="ds-legend">{t("register.walletLegend")}</legend>
            <div className="ds-grid2">
              <label className={`ds-choice${!ownWallet ? " is-on" : ""}`}>
                <input type="radio" name="wallet_mode" checked={!ownWallet} onChange={() => setOwnWallet(false)} />
                <span>
                  <strong>{t("register.demoWalletTitle")}</strong>
                  <small>{t("register.demoWalletHint")}</small>
                </span>
              </label>
              <label className={`ds-choice${ownWallet ? " is-on" : ""}${hasProvider ? "" : " is-off"}`}>
                <input type="radio" name="wallet_mode" checked={ownWallet} disabled={!hasProvider} onChange={() => setOwnWallet(true)} />
                <span>
                  <strong>
                    <Wallet className="inline h-3.5 w-3.5" aria-hidden="true" strokeWidth={1.5} /> {t("register.ownWalletTitle")}
                  </strong>
                  <small>{hasProvider ? t("register.ownWalletReady") : t("register.ownWalletMissing")}</small>
                </span>
              </label>
            </div>
          </fieldset>
        </div>
        <div className="ds-wizard-foot" style={{ padding: "16px 20px", borderTop: "1px solid var(--ds-line)" }}>
          <span className="ds-faint">{t("register.footNote")}</span>
          <button className="ds-btn ds-btn-primary" type="submit" disabled={busy || full}>
            {busy ? t("register.submitting") : t("register.submit")}
          </button>
        </div>
      </form>
    </AuthFrame>
  );
}
