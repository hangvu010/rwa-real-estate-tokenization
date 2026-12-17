"use client";

import Link from "next/link";
import { LanguageSwitcher } from "@/components/ui/LanguageSwitcher";
import { useLanguage } from "@/context/LanguageContext";
import { useAuth } from "@/lib/auth";
import { APP_NAME } from "@/lib/brand";

export function PublicHeader() {
  const { user } = useAuth();
  const { t } = useLanguage();

  return (
    <header className="ds-auth-top ds-land-top">
      <Link href="/" className="ds-auth-brand">
        <span className="ds-brand-mark" aria-hidden="true">
          Đ
        </span>
        <span>
          <strong>{APP_NAME}</strong>
          <small>{t("trading.brand.tagline")}</small>
        </span>
      </Link>
      <nav aria-label={t("public.nav.label")} className="ds-land-nav">
        <Link href="/assets">{t("publicAssets.title")}</Link>
        <Link href="/#quy-trinh">{t("public.nav.process")}</Link>
        <Link href="/#bao-ve">{t("public.nav.protection")}</Link>
      </nav>
      <div className="ds-row">
        <LanguageSwitcher />
        {user ? (
          <Link href="/dashboard" className="ds-btn ds-btn-primary">
            {t("public.nav.dashboard")}
          </Link>
        ) : (
          <>
            <Link href="/login" className="ds-btn ds-btn-quiet">
              {t("public.nav.login")}
            </Link>
            <Link href="/register" className="ds-btn ds-btn-primary">
              {t("public.nav.register")}
            </Link>
          </>
        )}
      </div>
    </header>
  );
}
