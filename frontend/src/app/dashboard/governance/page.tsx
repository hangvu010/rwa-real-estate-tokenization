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
        notify(`${a.symbol}: đã tạo Governor, Timelock (quỹ) và sổ vận hành`, "ok");
        onChanged();
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });
  const deposit = (a: GovAsset) =>
    run(`fund-${a.asset_id}`, async () => {
      try {
        await governanceApi.fundTreasury(a.asset_id, toRaw(fund[a.asset_id] ?? "", USDC_DECIMALS));
        notify(`Đã nạp vào quỹ ${a.symbol}; chỉ đề xuất được thông qua mới chi được`, "ok");
        setFund({ ...fund, [a.asset_id]: "" });
        await refreshUsdc();
        onChanged();
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });
  return (
    <Card title="Tài sản" flush>
      {loaded == null ? (
        <Empty>Đang tải…</Empty>
      ) : assets.length === 0 ? (
        <Empty>Chưa có tài sản đã token hóa.</Empty>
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
                      Quỹ {usdc(a.treasury_musdc)} · {a.property_status_label}
                      {a.manager_name ? ` · quản lý: ${a.manager_name}` : ""}
                    </div>
                  ) : (
                    <div className="mt-0.5 text-xs text-[var(--muted)]">
                      {a.supports_votes ? "Chưa bật biểu quyết" : "Tạo từ AssetFactory cũ, không có phiếu theo snapshot"}
                    </div>
                  )}
                </div>
                {a.enabled ? (
                  <Badge tone="ok">Đang bật</Badge>
                ) : canEnable && a.supports_votes ? (
                  <button className="btn btn-sm shrink-0" disabled={!!busy} onClick={() => void enable(a)}>
                    {busy === `enable-${a.asset_id}` ? "Đang tạo…" : "Bật biểu quyết"}
                  </button>
                ) : null}
              </div>
              {a.enabled && (
                <div className="text-xs text-[var(--muted)] tabular-nums">
                  Phiếu bầu được {tokens(a.votable_supply, a.symbol)} / phát hành {tokens(a.total_supply, a.symbol)} (token chưa
                  bán của đơn vị phát hành không có phiếu)
                  {a.my_votes && a.my_votes !== "0" ? ` · bạn có ${tokens(a.my_votes, a.symbol)}` : ""}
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
                    aria-label={`Số mUSDC nạp vào quỹ ${a.symbol}`}
                    placeholder={`Nạp quỹ (mUSDC) · ví có ${usdcRaw == null ? "…" : usdc(usdcRaw)}`}
                    value={fund[a.asset_id] ?? ""}
                    onChange={(e) => setFund({ ...fund, [a.asset_id]: e.target.value })}
                  />
                  <button className="btn btn-ghost btn-sm shrink-0" disabled={!!busy} type="submit">
                    {busy === `fund-${a.asset_id}` ? "Đang nạp…" : "Nạp quỹ"}
                  </button>
                </form>
              )}
            </li>
          ))}
          {on.length > 0 && off.length > 0 && (
            <li className="px-5 py-3">
              <button className="btn btn-ghost btn-sm" aria-expanded={showOff} onClick={() => setShowOff(!showOff)}>
                {showOff ? "Ẩn tài sản chưa bật" : `Xem ${off.length} tài sản chưa bật biểu quyết`}
              </button>
            </li>
          )}
        </ul>
      )}
    </Card>
  );
}

function Rules({ ov }: { ov: Ready }) {
  const c = ov.config;
  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      <Stat
        label="Kỳ bỏ phiếu"
        value={`${c.voting_period_blocks} khối`}
        hint={`mở sau ${c.voting_delay_blocks} khối (snapshot)`}
      />
      <Stat label="Ngưỡng hợp lệ" value={`${c.quorum_percent}%`} hint="số phiếu bầu được tại snapshot" />
      <Stat label="Khóa trước khi chạy" value={duration(c.timelock_delay_seconds)} hint="timelock của tài sản" />
      <Stat
        label="Khối hiện tại"
        value={`#${ov.current_block}`}
        hint={ov.lab_time_travel ? "Anvil: tua được" : "Besu: 2 giây mỗi khối"}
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
          notify(`Lab: đã tới khối #${r.current_block}`, "ok");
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
        <PageHeader title="Biểu quyết" />
        <Card>
          <Empty>Đang tải…</Empty>
        </Card>
      </>
    );
  if (!ready)
    return (
      <>
        <PageHeader title="Biểu quyết" />
        <Card>
          <p className="text-sm text-[var(--muted)]">
            Lab này chưa triển khai hợp đồng quản trị. Chạy lại <span className="mono">bash scripts/demo-up.sh</span> để triển
            khai AssetGovernanceFactory, AdminMultisig và AdminTimelock.
          </p>
        </Card>
      </>
    );

  return (
    <>
      <PageHeader
        title="Biểu quyết"
        subtitle="Mỗi token là một phiếu, tính theo số dư tại khối snapshot. Chỉ ví đã KYC và không bị đóng băng được đề xuất hay bỏ phiếu; đề xuất thông qua chạy qua timelock của tài sản."
        actions={
          seesMultisig ? (
            <div
              className="inline-flex rounded-lg border border-[var(--line)] bg-[var(--panel)] p-0.5"
              role="tablist"
              aria-label="Khu vực"
            >
              {(
                [
                  ["proposals", "Đề xuất"],
                  ["multisig", "Multisig"],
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
                {t("gov.motion.createCta", "Tạo đề xuất theo mẫu")}
              </Link>
              <span className="text-xs text-[var(--muted)]">
                {t(
                  "gov.motion.createHint",
                  "Bán tài sản, cải tạo, đổi quản lý, giá thuê, buyback, phát hành thêm",
                )}
              </span>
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
