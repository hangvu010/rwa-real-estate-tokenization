"use client";

import Link from "next/link";
import { useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { MotionsList } from "@/components/governance/MotionsList";
import { MultisigPanel } from "@/components/governance/Multisig";
import { NewProposal, ProposalList } from "@/components/governance/Proposals";
import { Badge, Card, Empty, PageHeader, Stat } from "@/components/ui";
import { useLanguage } from "@/context/LanguageContext";
import { api, governanceApi, type GovAsset, type GovOverview } from "@/lib/api";
import { USDC_DECIMALS, duration, friendlyError, toRaw, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

type Ready = Extract<GovOverview, { available: true }>;

function AssetsCard({ assets: loaded, role, onChanged }: { assets: GovAsset[] | null; role: string; onChanged: () => void }) {
  const assets = loaded ?? [];
  const { notify, refreshUsdc, usdcRaw } = useShell();
  const { t } = useLanguage();
  const { busy, run } = useBusy();
  const [fund, setFund] = useState<Record<number, string>>({});
  const [showOff, setShowOff] = useState(false);
  const on = assets.filter((a) => a.enabled);
  const off = assets.filter((a) => !a.enabled);
  const shown = showOff || on.length === 0 ? [...on, ...off] : on;
  const canEnable = role === "issuer" || role === "admin";
  const enable = (a: GovAsset) =>
    run(`enable-${a.asset_id}`, async () => {
      try {
        await governanceApi.enable(a.asset_id);
        notify(t("gov.assets.enabledOk", { symbol: a.symbol }), "ok");
        onChanged();
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });
  const deposit = (a: GovAsset) =>
    run(`fund-${a.asset_id}`, async () => {
      try {
        await governanceApi.fundTreasury(a.asset_id, toRaw(fund[a.asset_id] ?? "", USDC_DECIMALS));
        notify(t("gov.assets.fundedOk", { symbol: a.symbol }), "ok");
        setFund({ ...fund, [a.asset_id]: "" });
        await refreshUsdc();
        onChanged();
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });
  return (
    <Card title={t("gov.assets.title")} flush>
      {loaded == null ? (
        <Empty>{t("ops.common.loading")}</Empty>
      ) : assets.length === 0 ? (
        <Empty>{t("gov.assets.empty")}</Empty>
      ) : (
        <ul className="divide-y divide-[var(--line)]">
          {shown.map((a) => (
            <li key={a.asset_id} className="space-y-2 px-5 py-3.5">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="truncate text-sm font-semibold text-[var(--ink)]">
                    <span className="mono mr-1.5 text-xs text-[var(--muted)]">{a.symbol}</span>
                    {a.title}
                  </div>
                  {a.enabled ? (
                    <div className="mt-0.5 text-xs text-[var(--muted)] tabular-nums">
                      {t("gov.assets.treasuryLine", {
                        amount: usdc(a.treasury_musdc),
                        status: a.property_status ? t(`gov.prop.status.${a.property_status}`, a.property_status_label || a.property_status) : (a.property_status_label ?? ""),
                      })}
                      {a.manager_name ? t("gov.assets.managerSuffix", { name: a.manager_name }) : ""}
                    </div>
                  ) : (
                    <div className="mt-0.5 text-xs text-[var(--muted)]">
                      {a.supports_votes ? t("gov.assets.notEnabled") : t("gov.assets.legacyNoVotes")}
                    </div>
                  )}
                </div>
                {a.enabled ? (
                  <Badge tone="ok">{t("gov.assets.badgeOn")}</Badge>
                ) : canEnable && a.supports_votes ? (
                  <button className="btn btn-sm shrink-0" disabled={!!busy} onClick={() => void enable(a)}>
                    {busy === `enable-${a.asset_id}` ? t("gov.assets.enabling") : t("gov.assets.enableBtn")}
                  </button>
                ) : null}
              </div>
              {a.enabled && (
                <div className="text-xs text-[var(--muted)] tabular-nums">
                  {t("gov.assets.votesLine", {
                    votable: tokens(a.votable_supply, a.symbol),
                    total: tokens(a.total_supply, a.symbol),
                  })}
                  {a.my_votes && a.my_votes !== "0"
                    ? t("gov.assets.myVotesSuffix", { votes: tokens(a.my_votes, a.symbol) })
                    : ""}
                </div>
              )}
              {a.enabled && role === "issuer" && (
                <form
                  className="flex gap-2"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void deposit(a);
                  }}
                >
                  <input
                    className="input h-8 py-1 text-sm"
                    inputMode="decimal"
                    required
                    aria-label={t("gov.assets.fundAria", { symbol: a.symbol })}
                    placeholder={t("gov.assets.fundPh", { balance: usdcRaw == null ? "…" : usdc(usdcRaw) })}
                    value={fund[a.asset_id] ?? ""}
                    onChange={(e) => setFund({ ...fund, [a.asset_id]: e.target.value })}
                  />
                  <button className="btn btn-ghost btn-sm shrink-0" disabled={!!busy} type="submit">
                    {busy === `fund-${a.asset_id}` ? t("gov.assets.funding") : t("gov.assets.fundBtn")}
                  </button>
                </form>
              )}
            </li>
          ))}
          {on.length > 0 && off.length > 0 && (
            <li className="px-5 py-3">
              <button className="btn btn-ghost btn-sm" aria-expanded={showOff} onClick={() => setShowOff(!showOff)}>
                {showOff ? t("gov.assets.hideOff") : t("gov.assets.showOff", { count: off.length })}
              </button>
            </li>
          )}
        </ul>
      )}
    </Card>
  );
}

function Rules({ ov }: { ov: Ready }) {
  const { t } = useLanguage();
  const c = ov.config;
  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      <Stat
        label={t("gov.rules.period")}
        value={t("gov.rules.blocksValue", { blocks: c.voting_period_blocks })}
        hint={t("gov.rules.periodHint", { blocks: c.voting_delay_blocks })}
      />
      <Stat label={t("gov.rules.quorum")} value={`${c.quorum_percent}%`} hint={t("gov.rules.quorumHint")} />
      <Stat
        label={t("gov.rules.timelock")}
        value={duration(c.timelock_delay_seconds)}
        hint={t("gov.rules.timelockHint")}
      />
      <Stat
        label={t("gov.rules.currentBlock")}
        value={`#${ov.current_block}`}
        hint={ov.lab_time_travel ? t("gov.rules.demoFastForward") : t("gov.rules.liveBlockTime")}
      />
    </div>
  );
}

function GovernancePage() {
  const { role, fail, notify } = useShell();
  const { t } = useLanguage();
  const [tab, setTab] = useState<"proposals" | "multisig">(role === "admin" ? "multisig" : "proposals");
  const [key, setKey] = useState(0);
  const ov = useData(() => governanceApi.overview(), fail);
  const assets = useData(() => governanceApi.assets(), fail);
  const accounts = useData(() => api.accounts().catch(() => []), fail);
  const proposals = useData(() => governanceApi.proposals(), fail);
  const changed = () => {
    setKey((k) => k + 1);
    void ov.reload();
    void assets.reload();
    void proposals.reload();
  };
  const ready = ov.data && ov.data.available ? ov.data : null;
  const advance = ready?.lab_time_travel
    ? async (blocks: number, seconds = 0) => {
        try {
          const r = await governanceApi.advance(blocks, seconds);
          notify(t("gov.demoAdvanced", { block: r.current_block }), "ok");
          changed();
        } catch (err) {
          notify(friendlyError(err), "err");
        }
      }
    : undefined;
  const seesMultisig = role === "admin" || role === "compliance" || role === "issuer";
  const canVote = role === "investor" || role === "issuer";

  if (!ov.data)
    return (
      <>
        <PageHeader title={t("gov.title")} />
        <Card>
          <Empty>{t("ops.common.loading")}</Empty>
        </Card>
      </>
    );
  if (!ready)
    return (
      <>
        <PageHeader title={t("gov.title")} />
        <Card>
          <p className="text-sm text-[var(--muted)]">{t("gov.unavailable")}</p>
        </Card>
      </>
    );

  return (
    <>
      <PageHeader
        title={t("gov.title")}
        subtitle={t("gov.subtitle")}
        actions={
          seesMultisig ? (
            <div
              className="inline-flex rounded-lg border border-[var(--line)] bg-[var(--panel)] p-0.5"
              role="tablist"
              aria-label={t("gov.tabs.aria")}
            >
              {(
                [
                  ["proposals", t("gov.tabs.proposals")],
                  ["multisig", t("gov.tabs.multisig")],
                ] as const
              ).map(([k, label]) => (
                <button
                  key={k}
                  role="tab"
                  aria-selected={tab === k}
                  className={`rounded-md px-3 py-1.5 text-sm font-medium ${tab === k ? "bg-[var(--estate)] text-white" : "text-[var(--ink)] hover:bg-[var(--surface-muted)]"}`}
                  onClick={() => setTab(k)}
                >
                  {label}
                </button>
              ))}
            </div>
          ) : undefined
        }
      />
      {tab === "multisig" && seesMultisig ? (
        <MultisigPanel
          ov={ready}
          assets={assets.data ?? []}
          accounts={accounts.data ?? []}
          proposals={proposals.data ?? []}
          canSubmit={role === "admin"}
          onAdvance={advance}
          onChanged={changed}
        />
      ) : (
        <div className="space-y-5">
          <Rules ov={ready} />
          {canVote && (
            <div className="flex flex-wrap items-center gap-3">
              <Link className="ds-btn ds-btn-primary" href="/dashboard/governance/new">
                {t("gov.motion.createCta")}
              </Link>
              <span className="text-xs text-[var(--muted)]">{t("gov.motion.createHint")}</span>
            </div>
          )}
          <MotionsList refreshKey={key} />
          <div className="grid items-start gap-5 lg:grid-cols-3">
            <div className="lg:col-span-2">
              <ProposalList
                canVote={canVote}
                isAdmin={role === "admin"}
                onAdvance={advance}
                refreshKey={key}
                onChanged={changed}
              />
            </div>
            <div className="space-y-5">
              <AssetsCard assets={assets.data} role={role} onChanged={changed} />
              {canVote && assets.data && (
                <NewProposal
                  assets={assets.data ?? []}
                  accounts={accounts.data ?? []}
                  threshold={ready.config.proposal_threshold}
                  onCreated={changed}
                />
              )}
            </div>
          </div>
        </div>
      )}
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["admin", "compliance", "issuer", "investor"]}>
      <GovernancePage />
    </AppShell>
  );
}
