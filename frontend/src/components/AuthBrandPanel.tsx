"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import type { PublicConfig } from "@/lib/api";
import { APP_NAME } from "@/lib/brand";
import { useLanguage } from "@/context/LanguageContext";
import { LanguageSwitcher } from "@/components/ui/LanguageSwitcher";

const STEP_KEYS = [
  { n: "01", tKey: "auth.step1.title", dKey: "auth.step1.desc" },
  { n: "02", tKey: "auth.step2.title", dKey: "auth.step2.desc" },
  { n: "03", tKey: "auth.step3.title", dKey: "auth.step3.desc" },
  { n: "04", tKey: "auth.step4.title", dKey: "auth.step4.desc" },
];

export function AuthFrame({ config, nav, children }: { config: PublicConfig | null; nav: ReactNode; children: ReactNode }) {
  const { t } = useLanguage();

  return (
    <div className="ds-auth">
      <header className="ds-auth-top">
        <Link href="/" className="ds-auth-brand" aria-label={t("brand.homeAria", { app: APP_NAME })}>
          <span className="ds-brand-mark" aria-hidden="true">
            Đ
          </span>
          <span>
            <strong>{APP_NAME}</strong>
            <small>{t("brand.tagline")}</small>
          </span>
        </Link>
        <div className="ds-row">
          {nav}
          <LanguageSwitcher />
        </div>
      </header>
      <div className="ds-auth-grid">
        <main id="main" className="ds-auth-main">
          {children}
        </main>
        <aside className="ds-auth-side" aria-label={t("auth.sideAria")}>
          <h2>{t("auth.sideHeading")}</h2>
          <ol className="ds-ledger-steps">
            {STEP_KEYS.map((s) => (
              <li key={s.n}>
                <span className="num">{s.n}</span>
                <div>
                  <strong>{t(s.tKey)}</strong>
                  <p>{t(s.dKey)}</p>
                </div>
              </li>
            ))}
          </ol>
          <p className="ds-auth-net" title={config ? config.network_name || config.chain : undefined}>
            <span className={`ds-net-dot${config ? " is-up" : ""}`} aria-hidden="true" />
            {config ? t("common.demoEnv") : t("common.connectingDemo")}
          </p>
        </aside>
      </div>
    </div>
  );
}
