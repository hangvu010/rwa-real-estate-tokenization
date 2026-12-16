"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, API_URL, type PublicConfig } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { APP_NAME } from "@/lib/brand";
import { useLanguage } from "@/context/LanguageContext";
import { LanguageSwitcher } from "@/components/ui/LanguageSwitcher";

const FLOW_ITEMS = [
  { n: "01", tKey: "land.flow.1.t", whoKey: "land.flow.1.who", dKey: "land.flow.1.d" },
  { n: "02", tKey: "land.flow.2.t", whoKey: "land.flow.2.who", dKey: "land.flow.2.d" },
  { n: "03", tKey: "land.flow.3.t", whoKey: "land.flow.3.who", dKey: "land.flow.3.d" },
  { n: "04", tKey: "land.flow.4.t", whoKey: "land.flow.4.who", dKey: "land.flow.4.d" },
  { n: "05", tKey: "land.flow.5.t", whoKey: "land.flow.5.who", dKey: "land.flow.5.d" },
];

const GUARD_ITEMS = [
  { tKey: "land.guard.1.t", dKey: "land.guard.1.d" },
  { tKey: "land.guard.2.t", dKey: "land.guard.2.d" },
  { tKey: "land.guard.3.t", dKey: "land.guard.3.d" },
  { tKey: "land.guard.4.t", dKey: "land.guard.4.d" },
];

const ROLE_ITEMS = [
  { rKey: "role.name.investor", canKey: "land.roles.investor.can", cannotKey: "land.roles.investor.cannot" },
  { rKey: "role.name.issuer", canKey: "land.roles.issuer.can", cannotKey: "land.roles.issuer.cannot" },
  { rKey: "role.name.compliance", canKey: "land.roles.compliance.can", cannotKey: "land.roles.compliance.cannot" },
  { rKey: "role.name.admin", canKey: "land.roles.admin.can", cannotKey: "land.roles.admin.cannot" },
  { rKey: "role.name.appraiser", canKey: "land.roles.appraiser.can", cannotKey: "land.roles.appraiser.cannot" },
  { rKey: "role.name.property_manager", canKey: "land.roles.pm.can", cannotKey: "land.roles.pm.cannot" },
  { rKey: "role.name.auditor", canKey: "land.roles.auditor.can", cannotKey: "land.roles.auditor.cannot" },
];

export function LandingPage() {
  const { user } = useAuth();
  const { t } = useLanguage();
  const [config, setConfig] = useState<PublicConfig | null>(null);

  useEffect(() => {
    api.config().then(setConfig).catch(() => setConfig(null));
  }, []);

  return (
    <div className="ds-land">
      <a href="#main" className="ds-skip">
        {t("common.skipToContent")}
      </a>
      <header className="ds-auth-top ds-land-top">
        <Link href="/" className="ds-auth-brand">
          <span className="ds-brand-mark" aria-hidden="true">
            Đ
          </span>
          <span>
            <strong>{APP_NAME}</strong>
            <small>{t("brand.tagline")}</small>
          </span>
        </Link>
        <nav aria-label={t("land.navAria")} className="ds-land-nav">
          <Link href="/assets">{t("land.nav.assets")}</Link>
          <a href="#quy-trinh">{t("land.nav.process")}</a>
          <a href="#bao-ve">{t("land.nav.protection")}</a>
          <a href="#vai-tro">{t("land.nav.roles")}</a>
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

      <main id="main">
        <section className="ds-land-hero">
          <div>
            <p className="ds-land-kicker">{t("land.hero.kicker")}</p>
            <h1>{t("land.hero.title")}</h1>
            <p className="ds-land-lead">{t("land.hero.lead", { app: APP_NAME })}</p>
            <div className="ds-row" style={{ marginTop: 28 }}>
              <Link
                href={user ? (user.role_label === "appraiser" ? "/dashboard" : "/dashboard/offerings") : "/register"}
                className="ds-btn ds-btn-primary ds-btn-lg"
              >
                {user
                  ? user.role_label === "appraiser"
                    ? t("public.nav.dashboard")
                    : t("land.hero.ctaOfferings")
                  : t("land.hero.ctaRegister")}
              </Link>
              <Link href="/assets" className="ds-btn ds-btn-secondary ds-btn-lg">
                {t("land.hero.ctaAssets")}
              </Link>
              <a href="#quy-trinh" className="ds-btn ds-btn-quiet ds-btn-lg">
                {t("land.hero.ctaProcess")}
              </a>
            </div>
          </div>

          <figure className="ds-panel ds-land-sample" aria-label={t("land.sample.aria")}>
            <div className="ds-panel-head">
              <span>
                <span className="ds-tag ds-tone-good">{t("land.sample.status")}</span>
              </span>
              <figcaption className="ds-faint">{t("land.sample.caption")}</figcaption>
            </div>
            <div className="ds-panel-body ds-stack">
              <div>
                <strong className="ds-land-sample-title">{t("land.sample.title")}</strong>
                <p className="ds-faint">{t("land.sample.sub")}</p>
              </div>
              <dl className="ds-land-sample-figs">
                <div>
                  <dt>{t("land.sample.price")}</dt>
                  <dd className="num">50 mUSDC</dd>
                </div>
                <div>
                  <dt>{t("land.sample.minTarget")}</dt>
                  <dd className="num">{t("land.sample.minVal")}</dd>
                </div>
                <div>
                  <dt>{t("land.sample.maxTarget")}</dt>
                  <dd className="num">{t("land.sample.maxVal")}</dd>
                </div>
              </dl>
              <div className="ds-cap-bar" aria-hidden="true">
                <div className="ds-cap-fill below" style={{ width: "38%" }} />
                <div className="ds-cap-mark" style={{ left: "50%" }} />
              </div>
              <ul className="ds-check">
                <li>
                  <span className="ds-tag ds-tone-good">{t("land.sample.pass")}</span>
                  <span>{t("land.sample.check1")}</span>
                </li>
                <li>
                  <span className="ds-tag ds-tone-good">{t("land.sample.pass")}</span>
                  <span>{t("land.sample.check2")}</span>
                </li>
              </ul>
            </div>
          </figure>
        </section>

        <section id="quy-trinh" className="ds-land-section" aria-labelledby="flow-h">
          <div className="ds-land-head">
            <h2 id="flow-h">{t("land.flow.title")}</h2>
            <p>{t("land.flow.sub")}</p>
          </div>
          <div className="ds-panel">
            <table className="ds-table ds-land-table">
              <thead>
                <tr>
                  <th style={{ width: 56 }}>{t("land.flow.colStep")}</th>
                  <th style={{ width: 220 }}>{t("land.flow.colTask")}</th>
                  <th style={{ width: 180 }}>{t("land.flow.colWho")}</th>
                  <th>{t("land.flow.colGuarantee")}</th>
                </tr>
              </thead>
              <tbody>
                {FLOW_ITEMS.map((f) => (
                  <tr key={f.n}>
                    <td className="num ds-land-step">{f.n}</td>
                    <td>
                      <strong>{t(f.tKey)}</strong>
                    </td>
                    <td className="ds-muted">{t(f.whoKey)}</td>
                    <td>{t(f.dKey)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section id="bao-ve" className="ds-land-section ds-land-split" aria-labelledby="guard-h">
          <div className="ds-land-head">
            <h2 id="guard-h">{t("land.guard.title")}</h2>
            <p>{t("land.guard.sub")}</p>
          </div>
          <dl className="ds-land-guards">
            {GUARD_ITEMS.map((g) => (
              <div key={g.tKey}>
                <dt>{t(g.tKey)}</dt>
                <dd>{t(g.dKey)}</dd>
              </div>
            ))}
          </dl>
        </section>

        <section id="vai-tro" className="ds-land-section" aria-labelledby="roles-h">
          <div className="ds-land-head">
            <h2 id="roles-h">{t("land.roles.title")}</h2>
            <p>{t("land.roles.sub")}</p>
          </div>
          <div className="ds-panel">
            <table className="ds-table ds-land-table">
              <thead>
                <tr>
                  <th style={{ width: 180 }}>{t("land.roles.colRole")}</th>
                  <th>{t("land.roles.colCan")}</th>
                  <th style={{ width: 300 }}>{t("land.roles.colCannot")}</th>
                </tr>
              </thead>
              <tbody>
                {ROLE_ITEMS.map((r) => (
                  <tr key={r.rKey}>
                    <td>
                      <strong>{t(r.rKey)}</strong>
                    </td>
                    <td>{t(r.canKey)}</td>
                    <td className="ds-muted">{t(r.cannotKey)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="ds-land-cta" aria-labelledby="cta-h">
          <h2 id="cta-h">{t("land.cta.title")}</h2>
          <div className="ds-row">
            <Link href="/login" className="ds-btn ds-btn-primary">
              {t("land.cta.loginDemo")}
            </Link>
            <a href={`${API_URL}/docs`} className="ds-btn ds-btn-secondary" target="_blank" rel="noreferrer">
              {t("land.cta.apiDocs")}
            </a>
          </div>
        </section>
      </main>

      <footer className="ds-land-foot">
        <span>
          {APP_NAME} — {t("brand.tagline")}
        </span>
        <span className="ds-row" title={config ? config.network_name || config.chain : undefined}>
          <span className={`ds-net-dot${config ? " is-up" : ""}`} aria-hidden="true" />
          {config ? t("common.demoEnv") : t("common.connectingDemo")}
        </span>
      </footer>
    </div>
  );
}
