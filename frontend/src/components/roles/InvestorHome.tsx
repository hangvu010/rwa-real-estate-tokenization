"use client";

import Link from "next/link";
import { type ReactNode } from "react";
import { useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader, Stat } from "@/components/ui";
import { useLanguage } from "@/context/LanguageContext";
import { api } from "@/lib/api";
import { USDC_DECIMALS, subtypeLabel, toRaw, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { useHoldings } from "@/lib/useHoldings";

export function InvestorHome() {
  const { notify, fail, usdcRaw, refreshUsdc, config } = useShell();
  const { lang, t } = useLanguage();
  const labMode = config?.lab_mode === true;
  const holdings = useHoldings(fail);
  const kyc = useData(api.kycStatus, fail);
  const flags = useData(api.myFlags, fail);
  const { busy, run } = useBusy();

  const owned = (holdings.data ?? []).filter((h) => BigInt(h.balance) > BigInt(0));

  const faucet = () => {
    if (!labMode) return;
    return run("faucet", async () => {
      try {
        await api.faucet(toRaw("10000", USDC_DECIMALS));
        await refreshUsdc();
        notify(t("invHome.faucetOk"));
      } catch (e) {
        fail(e);
      }
    });
  };

  const k = kyc.data;
  const kycBadge = !k ? (
    <Badge>…</Badge>
  ) : k.verified ? (
    <Badge tone="ok">{t("invHome.kyc.verified")}</Badge>
  ) : k.kyc_status === "pending" ? (
    <Badge tone="warn">{t("invHome.kyc.pending")}</Badge>
  ) : k.removed ? (
    <Badge tone="bad">{t("invHome.kyc.removed")}</Badge>
  ) : k.kyc_status === "rejected" ? (
    <Badge tone="bad">{t("invHome.kyc.rejected")}</Badge>
  ) : (
    <Badge>{t("invHome.kyc.none")}</Badge>
  );

  return (
    <>
      <PageHeader
        title={t("invHome.title")}
        actions={
          labMode ? (
            <button className="btn" disabled={busy === "faucet"} onClick={() => void faucet()}>
              {busy === "faucet" ? "…" : t("invHome.faucetBtn")}
            </button>
          ) : undefined
        }
      />
      {k?.removed && <Banner>{t("invHome.banner.removed")}</Banner>}
      {(flags.data ?? [])
        .filter((f) => f.frozen)
        .map((f) => (
          <Banner key={`fz-${f.asset_id}`}>
            {t("invHome.banner.frozen", { title: f.title, symbol: f.symbol })}
          </Banner>
        ))}
      {(flags.data ?? [])
        .filter((f) => f.paused)
        .map((f) => (
          <Banner key={`ps-${f.asset_id}`} tone="warn">
            {t("invHome.banner.paused", { title: f.title, symbol: f.symbol })}
          </Banner>
        ))}
      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-3">
        <Stat label={t("invHome.kpi.usdc")} value={usdcRaw == null ? "…" : usdc(usdcRaw, false, lang)} />
        <Stat label={t("invHome.kpi.holdings")} value={holdings.data ? owned.length : "…"} />
        <Stat label={t("invHome.kpi.kyc")} value={kycBadge} />
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-3">
        <Card title={t("invHome.holdingsTitle")} className={k && !k.verified ? "lg:col-span-2" : "lg:col-span-3"} flush>
          {!holdings.data ? (
            <Empty>{t("common.loading")}</Empty>
          ) : owned.length === 0 ? (
            <Empty>
              {t("invHome.holdingsEmpty")}{" "}
              <Link className="font-medium text-[var(--accent)]" href="/dashboard/offerings">
                {t("invHome.browseOfferings")}
              </Link>
            </Empty>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>{t("invHome.col.asset")}</th>
                  <th>{t("invHome.col.type")}</th>
                  <th className="text-right">{t("invHome.col.qty")}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {owned.map((h) => (
                  <tr key={h.id}>
                    <td>
                      <div className="font-medium">{h.title}</div>
                      <div className="text-xs text-[var(--muted)]">{h.location}</div>
                    </td>
                    <td>{subtypeLabel(h.subtype, lang)}</td>
                    <td className="text-right tabular-nums">{tokens(h.balance, h.symbol, lang)}</td>
                    <td className="text-right">
                      <Link className="btn btn-ghost btn-sm" href={`/dashboard/assets/${h.id}`}>
                        {t("invHome.viewDossier")}
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>

        {k && !k.verified && k.kyc_status === "pending" && (
          <Card title={t("invHome.kycCardTitle")}>
            <div className="ds-stack" style={{ gap: 12 }}>
              <p className="text-[13px] text-[var(--muted)]">{t("invHome.kycPendingBody")}</p>
              <Link href="/dashboard/kyc" className="ds-btn ds-btn-secondary ds-block">
                {t("invHome.kycPendingBtn")}
              </Link>
            </div>
          </Card>
        )}

        {k && !k.verified && k.kyc_status !== "pending" && (
          <Card title={t("invHome.kycCardTitle")}>
            <div className="ds-stack" style={{ gap: 12 }}>
              <p className="text-[13px] text-[var(--muted)]">{t("invHome.kycStartBody")}</p>
              <Link href="/dashboard/kyc" className="ds-btn ds-btn-primary ds-block">
                {t("invHome.kycStartBtn")}
              </Link>
            </div>
          </Card>
        )}
      </div>
    </>
  );
}

function Banner({ tone = "bad", children }: { tone?: "bad" | "warn"; children: ReactNode }) {
  return (
    <div
      role="alert"
      className={`mb-3 rounded-lg border px-4 py-3 text-[13px] font-medium ${
        tone === "bad"
          ? "border-[var(--danger)] bg-[#FBE7E4] text-[var(--danger)]"
          : "border-[#8A5300] bg-[#F9EED9] text-[#8A5300]"
      }`}
    >
      {children}
    </div>
  );
}
