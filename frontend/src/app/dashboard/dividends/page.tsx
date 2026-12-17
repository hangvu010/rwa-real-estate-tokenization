"use client";

import { FormEvent, useState } from "react";
import { Coins } from "lucide-react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field, PageHeader, Stat, Who } from "@/components/ui";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { useLanguage, type TranslateParams } from "@/context/LanguageContext";
import { api, downloadAuthed, type DividendPlan, type Distribution, type PeriodReportItem } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { USDC_DECIMALS, friendlyError, pct, isoTime, shortAddr, toRaw, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { useHoldings } from "@/lib/useHoldings";
import { signTypedData } from "@/lib/wallet";

type TranslateFn = (key: string, paramsOrFallback?: string | TranslateParams, fallback?: string) => string;

function statusTone(s: string) {
  return s === "done" || s === "paid" || s === "claimed" || s === "approved" || s === "distributed"
    ? "ok"
    : s === "partial" || s === "claimable" || s === "closed" || s === "pending_signatures" || s === "published"
      ? "warn"
      : s === "failed"
        ? "bad"
        : "plain";
}

const STATUS_I18N_KEY: Record<string, string> = {
  done: "div.status.done",
  failed: "div.status.failed",
  paid: "div.status.paid",
  pending: "div.status.pending",
  open: "div.status.open",
  closed: "div.status.closed",
  claimable: "div.status.claimable",
  claimed: "div.status.claimed",
  published: "div.status.published",
  pending_signatures: "div.status.pending_signatures",
  approved: "div.status.approved",
  distributed: "div.status.distributed",
  draft: "div.status.draft",
  partial: "div.status.partial",
  reclaimed: "div.status.reclaimed",
};

function statusLabel(status: string, t: TranslateFn) {
  const key = STATUS_I18N_KEY[status];
  return key ? t(key, status) : status;
}

function deadlineText(ts: number | null | undefined, lang: "vi" | "en") {
  const locale = lang === "en" ? "en-US" : "vi-VN";
  return ts ? new Date(ts * 1000).toLocaleString(locale) : "—";
}

function PeriodReportDownload({
  reportId,
  period,
  hash,
  t,
  onError,
}: {
  reportId: number;
  period: string;
  hash: string;
  t: TranslateFn;
  onError: (msg: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  return (
    <button
      type="button"
      className="ds-link text-left"
      disabled={busy}
      title={hash}
      onClick={async () => {
        setBusy(true);
        try {
          await downloadAuthed(`/operations/period-reports/${reportId}/file`, `period-report-${period}.docx`);
        } catch (err) {
          onError(friendlyError(err));
        } finally {
          setBusy(false);
        }
      }}
    >
      {busy ? t("div.downloadingReport") : t("trading.div.reportDownloadLabel", { period })}
    </button>
  );
}

function History({ onOpen, canReclaim = false }: { onOpen: (d: Distribution) => void; canReclaim?: boolean }) {
  const { notify, fail, refreshUsdc } = useShell();
  const { t } = useLanguage();
  const list = useData(() => api.distributions(), fail);
  const { busy, run } = useBusy();
  const reclaim = (d: Distribution) =>
    run(`reclaim-${d.id}`, async () => {
      try {
        const res = await api.reclaimDividend(d.id);
        notify(t("trading.div.reclaimOk", { amount: usdc(res.reclaimed_amount ?? "0") }), "ok");
        await list.reload();
        await refreshUsdc();
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });
  return (
    <Card title={t("trading.div.historyTitle")} flush>
      {!list.data ? (
        <Empty>{t("div.loading")}</Empty>
      ) : list.data.length === 0 ? (
        <Empty>{t("trading.div.historyEmpty")}</Empty>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>{t("div.period")}</th>
              <th>{t("div.asset")}</th>
              <th className="text-right">{t("trading.div.colTotalPayout")}</th>
              <th className="text-right">{t("trading.div.colRecipients")}</th>
              <th>{t("trading.div.colRecord")}</th>
              <th>{t("div.status")}</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {list.data.map((d) => (
              <tr key={d.id}>
                <td>
                  <div className="font-medium">{d.period_label}</div>
                  <div className="text-xs text-[var(--muted)]">{isoTime(d.created_at)}</div>
                </td>
                <td className="mono">{d.symbol}</td>
                <td className="text-right tabular-nums">{usdc(d.distributed_amount)}</td>
                <td className="text-right tabular-nums">{d.recipients_count}</td>
                <td className="mono">#{d.snapshot_block}</td>
                <td>
                  <Badge tone={statusTone(d.status)}>{statusLabel(d.status, t)}</Badge>
                  {d.mode === "merkle" && d.onchain_id != null && (
                    <div className="mt-1 text-xs text-[var(--muted)]">
                      {t("trading.div.verifiedSummary", { claimed: usdc(d.claimed_amount ?? "0") })}
                      {d.tax_bps ? t("trading.div.taxSuffix", { tax: pct(d.tax_bps) }) : ""}
                    </div>
                  )}
                </td>
                <td className="space-x-2 text-right whitespace-nowrap">
                  {canReclaim && d.mode === "merkle" && d.status === "closed" && (
                    <button className="btn btn-sm" disabled={!!busy} onClick={() => void reclaim(d)}>
                      {busy === `reclaim-${d.id}` ? t("trading.div.reclaiming") : t("trading.div.reclaimBtn")}
                    </button>
                  )}
                  <button className="btn btn-ghost btn-sm" onClick={() => onOpen(d)}>
                    {t("trading.div.detailBtn")}
                  </button>
                  <ExportCsvButton
                    path={`/export/dividends/${d.id}.csv`}
                    filename={`dividend-${d.id}.csv`}
                    label="CSV"
                    onError={(m) => notify(m, "err")}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}

function DistributionDetail({ id, onClose }: { id: number; onClose: () => void }) {
  const { fail } = useShell();
  const { t, lang } = useLanguage();
  const d = useData(() => api.distribution(id), fail).data;
  return (
    <Card
      title={d ? t("trading.div.detailTitle", { id: d.id, period: d.period_label }) : t("div.loading")}
      actions={
        <button className="btn btn-ghost btn-sm" onClick={onClose}>
          {t("trading.div.closeBtn")}
        </button>
      }
      flush
    >
      {!d ? (
        <Empty>{t("div.loading")}</Empty>
      ) : (
        <>
          {d.mode === "merkle" && d.onchain_id != null && (
            <div className="space-y-1 border-b border-[var(--line)] px-4 py-3 text-xs text-[var(--muted)]">
              <div>
                {t("trading.div.detailSummary", {
                  deadline: deadlineText(d.deadline, lang),
                  claimed: usdc(d.claimed_amount ?? "0"),
                  total: usdc(d.distributed_amount),
                })}
                {d.reclaimed_amount != null &&
                  t("trading.div.reclaimedSuffix", { amount: usdc(d.reclaimed_amount) })}
                {d.tax_bps ? t("trading.div.taxSuffix", { tax: pct(d.tax_bps) }) : ""}
              </div>
              <details>
                <summary className="cursor-pointer">{t("trading.techDetails")}</summary>
                <div className="mt-1 space-y-0.5 mono break-all">
                  <div>{t("trading.div.techDistId", { id: d.onchain_id })}</div>
                  <div>{t("trading.div.techSnapshot", { block: d.snapshot_block })}</div>
                  {d.merkle_root && <div>{t("trading.div.techRoot", { root: d.merkle_root })}</div>}
                </div>
              </details>
            </div>
          )}
          {d.period_report && (
            <div className="space-y-1 border-b border-[var(--line)] px-4 py-2 text-xs text-[var(--muted)]">
              <div>{t("trading.div.periodReportLine", { period: d.period_report.period })}</div>
              {d.period_report.report_sha256 && (
                <details>
                  <summary className="cursor-pointer">{t("trading.techDetails")}</summary>
                  <div className="mt-0.5 mono break-all">
                    {t("trading.div.techReportHash", { hash: d.period_report.report_sha256 })}
                  </div>
                </details>
              )}
            </div>
          )}
          <table className="table">
            <thead>
              <tr>
                <th>{t("trading.div.colInvestor")}</th>
                <th className="text-right">{t("trading.div.colRecordBalance")}</th>
                <th className="text-right">{t("trading.div.colShare")}</th>
                <th className="text-right">{t("div.gross")}</th>
                <th className="text-right">{t("div.tax")}</th>
                <th className="text-right">{t("div.net")}</th>
                <th>{t("trading.div.colSettlement")}</th>
              </tr>
            </thead>
            <tbody>
              {(d.payouts ?? []).map((p) => (
                <tr key={p.id}>
                  <td>
                    <Who name={p.display_name ?? "—"} address={p.address} />
                  </td>
                  <td className="text-right tabular-nums">{tokens(p.balance)}</td>
                  <td className="text-right tabular-nums">{pct(p.share_bps)}</td>
                  <td className="text-right tabular-nums">{usdc(p.gross_raw ?? p.amount)}</td>
                  <td className="text-right tabular-nums">{usdc(p.tax_raw ?? "0")}</td>
                  <td className="text-right font-medium tabular-nums">{usdc(p.net_raw ?? p.amount)}</td>
                  <td>
                    {p.tx_hash ? (
                      <span className="mono" title={p.tx_hash}>
                        {shortAddr(p.tx_hash)}
                      </span>
                    ) : p.status === "claimable" ? (
                      <span title={p.error ?? undefined}>
                        <Badge tone="warn">{statusLabel("claimable", t)}</Badge>
                      </span>
                    ) : (
                      <Badge tone="bad">{p.error || statusLabel(p.status, t)}</Badge>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {d.excluded.length > 0 && (
            <div className="border-t border-[var(--line)] px-4 py-3 text-xs text-[var(--muted)]">
              {t("trading.div.excludedPrefix")}{" "}
              {d.excluded.map((x) => `${x.display_name ?? shortAddr(x.address)} (${x.reason})`).join("; ")}
            </div>
          )}
        </>
      )}
    </Card>
  );
}

async function signPeriodReport(reportId: number, signerAddress: string): Promise<PeriodReportItem> {
  const prep = await api.periodReportTypedData(reportId);
  const signature = await signTypedData(signerAddress, prep.typed_data);
  return api.signPeriodReport(reportId, signature);
}

function PeriodReportsPanel({
  assetId,
  canCreate,
  canSignIssuer,
  canSignAuditor,
  canDistribute,
  onDistributed,
}: {
  assetId: number | null;
  canCreate?: boolean;
  canSignIssuer?: boolean;
  canSignAuditor?: boolean;
  canDistribute?: boolean;
  onDistributed?: () => void;
}) {
  const { user } = useAuth();
  const { notify, fail, refreshUsdc } = useShell();
  const { t } = useLanguage();
  const { busy, run } = useBusy();
  const [period, setPeriod] = useState("");
  const [taxBps, setTaxBps] = useState("0");
  const [days, setDays] = useState("30");
  const reports = useData(
    () => (assetId == null ? Promise.resolve([] as PeriodReportItem[]) : api.listPeriodReports(assetId)),
    fail,
    assetId ?? 0,
  );

  const create = (e: FormEvent) => {
    e.preventDefault();
    if (assetId == null) return;
    void run("create-report", async () => {
      try {
        await api.createPeriodReport(assetId, period.trim());
        notify(t("div.createReport"), "ok");
        setPeriod("");
        await reports.reload();
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });
  };

  const sign = (r: PeriodReportItem) =>
    run(`sign-${r.id}`, async () => {
      try {
        if (!user?.address) throw new Error(t("trading.div.noWalletErr"));
        await signPeriodReport(r.id, user.address);
        notify(t("div.signReport"), "ok");
        await reports.reload();
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });

  const distribute = (r: PeriodReportItem) =>
    run(`dist-${r.id}`, async () => {
      try {
        if (assetId == null) return;
        const res = await api.createMerkleDividend({
          asset_id: assetId,
          total_amount: r.distributable_raw,
          period_label: r.period,
          period_report_id: r.id,
          tax_bps: Number(taxBps) || 0,
          claim_days: Number(days) || 30,
        });
        notify(
          res.status === "published"
            ? `${t("div.zeroPublished")}: ${res.zero_reason ?? res.notes}`
            : t("trading.div.fundedCountOk", {
                amount: usdc(res.distributed_amount),
                count: res.recipients_count,
              }),
          "ok",
        );
        await reports.reload();
        await refreshUsdc();
        onDistributed?.();
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });

  if (assetId == null) {
    return (
      <Card title={t("div.periodReports")}>
        <Empty>{t("div.selectAsset")}</Empty>
      </Card>
    );
  }

  return (
    <Card title={t("div.periodReports")}>
      <p className="mb-3 text-sm text-[var(--muted)]">{t("div.periodReports.sub")}</p>
      {canCreate && (
        <form className="mb-4 grid gap-3 sm:grid-cols-2" onSubmit={create}>
          <Field label={`${t("div.period")} (YYYY-MM)`}>
            <input
              className="input"
              required
              placeholder="2026-03"
              value={period}
              onChange={(e) => setPeriod(e.target.value)}
            />
          </Field>
          <button className="btn self-end" type="submit" disabled={busy === "create-report"}>
            {busy === "create-report" ? "…" : t("div.createReport")}
          </button>
        </form>
      )}
      {canDistribute && (
        <div className="mb-4 grid gap-3 sm:grid-cols-2">
          <Field label={t("div.taxBps")}>
            <input className="input" inputMode="numeric" value={taxBps} onChange={(e) => setTaxBps(e.target.value)} />
            <p className="mt-1 text-xs text-[var(--muted)]">{t("div.taxBps.hint")}</p>
          </Field>
          <Field label={t("div.claimDays")}>
            <input className="input" inputMode="numeric" value={days} onChange={(e) => setDays(e.target.value)} />
          </Field>
        </div>
      )}
      {!reports.data ? (
        <Empty>{t("div.loading")}</Empty>
      ) : reports.data.length === 0 ? (
        <Empty>{t("div.noPeriodReports")}</Empty>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>{t("div.period")}</th>
              <th className="text-right">{t("div.ledgerIn")}</th>
              <th className="text-right">{t("div.ledgerOut")}</th>
              <th className="text-right">{t("nav.distribute")}</th>
              <th>{t("trading.div.colDigitalSig")}</th>
              <th>{t("div.status")}</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {reports.data.map((r) => {
              const needIssuer = canSignIssuer && !r.issuer_signature && r.status === "pending_signatures";
              const needAuditor = canSignAuditor && !r.auditor_signature && r.status === "pending_signatures";
              const canDist = canDistribute && r.status === "approved";
              return (
                <tr key={r.id}>
                  <td className="font-medium">{r.period}</td>
                  <td className="text-right tabular-nums">{usdc(r.income_raw)}</td>
                  <td className="text-right tabular-nums">{usdc(r.expense_raw)}</td>
                  <td className="text-right tabular-nums">{usdc(r.distributable_raw)}</td>
                  <td className="text-xs text-[var(--muted)]">
                    <div>{r.issuer_signature ? t("div.issuerSigned") : t("trading.div.issuerPending")}</div>
                    <div>{r.auditor_signature ? t("div.auditorSigned") : t("trading.div.auditorPending")}</div>
                  </td>
                  <td>
                    <Badge tone={statusTone(r.status)}>{statusLabel(r.status, t)}</Badge>
                    {r.zero_reason && (
                      <div className="mt-1 text-xs text-[var(--muted)]">
                        {t("div.zeroReason")}: {r.zero_reason}
                      </div>
                    )}
                  </td>
                  <td className="space-x-2 text-right whitespace-nowrap">
                    {(needIssuer || needAuditor) && (
                      <button className="btn btn-sm" disabled={!!busy} onClick={() => void sign(r)}>
                        {busy === `sign-${r.id}` ? "…" : t("div.signReport")}
                      </button>
                    )}
                    {canDist && (
                      <button className="btn btn-sm" disabled={!!busy} onClick={() => void distribute(r)}>
                        {busy === `dist-${r.id}` ? "…" : t("div.distributeFromReport")}
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </Card>
  );
}

function IssuerDividends() {
  const { user } = useAuth();
  const { notify, fail, refreshUsdc, usdcRaw } = useShell();
  const { t, lang } = useLanguage();
  const holdings = useHoldings(fail);
  const { busy, run } = useBusy();
  const [plan, setPlan] = useState<DividendPlan | null>(null);
  const [form, setForm] = useState({ asset_id: "", amount: "", period: "", notes: "", mode: "merkle", days: "30" });
  const merkle = form.mode === "merkle";
  const [openId, setOpenId] = useState<number | null>(null);
  const [historyKey, setHistoryKey] = useState(0);
  const mine = (holdings.data ?? []).filter((a) => a.issuer_id == null || a.issuer_id === user?.id);
  const assetId = form.asset_id ? Number(form.asset_id) : null;

  const preview = (e: FormEvent) => {
    e.preventDefault();
    void run("preview", async () => {
      try {
        const raw = toRaw(form.amount, USDC_DECIMALS);
        setPlan(
          merkle
            ? await api.merklePreview(Number(form.asset_id), raw)
            : await api.dividendPreview(Number(form.asset_id), raw),
        );
      } catch (err) {
        setPlan(null);
        fail(err);
      }
    });
  };

  const distribute = () =>
    run("distribute", async () => {
      try {
        const body = {
          asset_id: Number(form.asset_id),
          total_amount: toRaw(form.amount, USDC_DECIMALS),
          period_label: form.period.trim() || t("trading.div.defaultPeriod"),
          notes: form.notes,
        };
        if (merkle) {
          const res = await api.createMerkleDividend({ ...body, claim_days: Number(form.days) || 30 });
          notify(
            t("trading.div.fundedVerifiedOk", {
              amount: usdc(res.distributed_amount),
              count: res.recipients_count,
              deadline: deadlineText(res.deadline, lang),
            }),
            "ok",
          );
          setPlan(null);
          setOpenId(res.id);
          setHistoryKey((k) => k + 1);
          await refreshUsdc();
          return;
        }
        const res = await api.distributeDividend(body);
        notify(
          res.status === "done"
            ? t("trading.div.directDoneOk", {
                amount: usdc(res.distributed_amount),
                count: res.recipients_count,
              })
            : t("trading.div.directStatusErr", { status: statusLabel(res.status, t) }),
          res.status === "done" ? "ok" : "err",
        );
        setPlan(null);
        setOpenId(res.id);
        setHistoryKey((k) => k + 1);
        await refreshUsdc();
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });

  return (
    <>
      <PageHeader title={t("div.issuerHeaderTitle")} subtitle={t("div.issuerHeaderSub")} />
      <div className="mb-5">
        <PeriodReportsPanel
          assetId={assetId}
          canCreate
          canSignIssuer
          canDistribute
          onDistributed={() => setHistoryKey((k) => k + 1)}
        />
      </div>
      <div className="grid items-start gap-5 lg:grid-cols-3">
        <Card
          title={
            <span className="inline-flex items-center gap-2">
              <Coins className="h-4 w-4 text-[var(--ds-jade)]" strokeWidth={1.75} /> {t("div.newLegacyTitle")}
            </span>
          }
        >
          <form className="grid gap-3" onSubmit={preview}>
            <Field label={t("div.asset")}>
              <select
                className="input"
                required
                value={form.asset_id}
                onChange={(e) => {
                  setForm({ ...form, asset_id: e.target.value });
                  setPlan(null);
                }}
              >
                <option value="" disabled>
                  {t("div.pickAsset")}
                </option>
                {mine.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.symbol} · {a.title}
                  </option>
                ))}
              </select>
            </Field>
            <Field label={`${t("div.totalPayoutWallet")} ${usdcRaw == null ? "…" : usdc(usdcRaw)}`}>
              <input
                className="input"
                required
                inputMode="decimal"
                placeholder="10000"
                value={form.amount}
                onChange={(e) => {
                  setForm({ ...form, amount: e.target.value });
                  setPlan(null);
                }}
              />
            </Field>
            <Field label={t("div.method")}>
              <select
                className="input"
                value={form.mode}
                onChange={(e) => {
                  setForm({ ...form, mode: e.target.value });
                  setPlan(null);
                }}
              >
                <option value="merkle">{t("div.methodMerkle")}</option>
                <option value="push">{t("div.methodPush")}</option>
              </select>
            </Field>
            {merkle && (
              <Field label={t("div.claimWindowDays")}>
                <input
                  className="input"
                  inputMode="numeric"
                  value={form.days}
                  onChange={(e) => setForm({ ...form, days: e.target.value })}
                />
              </Field>
            )}
            <Field label={t("div.period")}>
              <input
                className="input"
                placeholder={t("div.periodPlaceholder")}
                value={form.period}
                onChange={(e) => setForm({ ...form, period: e.target.value })}
              />
            </Field>
            <Field label={t("div.notes")}>
              <input className="input" value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
            </Field>
            <button className="btn btn-ghost" type="submit" disabled={busy === "preview"}>
              {busy === "preview" ? t("div.previewing") : t("div.previewBtn")}
            </button>
            <button
              className="btn"
              type="button"
              disabled={!plan || plan.payouts.length === 0 || !!busy}
              onClick={() => void distribute()}
            >
              {busy === "distribute"
                ? merkle
                  ? t("div.fundingMerkle")
                  : t("div.sendingUsdc")
                : merkle
                  ? t("div.createMerkleLegacy")
                  : t("div.confirmDistribute")}
            </button>
          </form>
        </Card>

        <div className="space-y-5 lg:col-span-2">
          {plan && (
            <Card title={t("trading.div.previewTitle", { symbol: plan.symbol })} flush>
              <div className="grid gap-3 p-4 sm:grid-cols-3">
                <Stat
                  label={t("trading.div.eligibleSupply")}
                  value={tokens(plan.eligible_supply)}
                  hint={t("trading.div.totalSupplyHint", { total: tokens(plan.total_supply) })}
                />
                <Stat
                  label={t("trading.div.willDistribute")}
                  value={usdc(plan.distributed_amount)}
                  hint={t("trading.div.roundingDustHint", { dust: usdc(plan.dust) })}
                />
                <Stat
                  label={t("trading.div.colRecipients")}
                  value={plan.payouts.length}
                  hint={t("trading.div.excludedCountHint", { count: plan.excluded.length })}
                />
              </div>
              {plan.mode === "merkle" && (
                <div className="space-y-1 border-t border-[var(--line)] px-4 py-2 text-xs text-[var(--muted)]">
                  <div>
                    {t("trading.div.previewVerifiedNote", { leaves: plan.leaves ?? plan.payouts.length })}{" "}
                    {plan.snapshot_check === "events+eth_call"
                      ? t("trading.div.previewCheckBoth")
                      : t("trading.div.previewCheckEvents")}
                  </div>
                  <details>
                    <summary className="cursor-pointer">{t("trading.techDetails")}</summary>
                    <div className="mt-1 space-y-0.5 mono break-all">
                      <div>{t("trading.div.techSnapshot", { block: plan.snapshot_block })}</div>
                      {plan.merkle_root && <div>{t("trading.div.techRoot", { root: plan.merkle_root })}</div>}
                    </div>
                  </details>
                </div>
              )}
              {plan.payouts.length === 0 ? (
                <Empty>{t("trading.div.noEligibleInvestors")}</Empty>
              ) : (
                <table className="table">
                  <thead>
                    <tr>
                      <th>{t("trading.div.colInvestor")}</th>
                      <th className="text-right">{t("trading.div.colBalance")}</th>
                      <th className="text-right">{t("trading.div.colShare")}</th>
                      <th className="text-right">{t("trading.div.colReceive")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {plan.payouts.map((p) => (
                      <tr key={p.address}>
                        <td>
                          <Who name={p.display_name ?? "—"} address={p.address} />
                        </td>
                        <td className="text-right tabular-nums">{tokens(p.balance)}</td>
                        <td className="text-right tabular-nums">{pct(p.share_bps)}</td>
                        <td className="text-right font-medium tabular-nums">
                          {usdc(p.amount)}
                          {p.claim_blocked && (
                            <div className="text-xs font-normal text-[var(--muted)]">{p.claim_blocked}</div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {plan.excluded.length > 0 && (
                <ul className="space-y-1 border-t border-[var(--line)] px-4 py-3 text-xs text-[var(--muted)]">
                  {plan.excluded.map((x) => (
                    <li key={x.address}>
                      <span className="mono">{shortAddr(x.address)}</span>{" "}
                      {x.display_name ? `(${x.display_name})` : ""} · {tokens(x.balance)} · {x.reason}
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          )}
          {openId != null && <DistributionDetail key={openId} id={openId} onClose={() => setOpenId(null)} />}
          <History key={historyKey} canReclaim onOpen={(d) => setOpenId(d.id)} />
        </div>
      </div>
    </>
  );
}

function InvestorDividends() {
  const { notify, fail, refreshUsdc } = useShell();
  const { t, lang } = useLanguage();
  const data = useData(api.myDividends, fail);
  const mine = data.data;
  const { busy, run } = useBusy();
  const claim = (distId: number) =>
    run(`claim-${distId}`, async () => {
      try {
        const res = await api.claimDividend(distId);
        notify(t("trading.div.claimedOk", { amount: usdc(res.amount) }), "ok");
        await data.reload();
        await refreshUsdc();
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });
  return (
    <>
      <PageHeader
        title={t("div.incomeTitle")}
        subtitle={t("div.incomeSub")}
        actions={
          <ExportCsvButton
            path="/export/my-dividends.csv"
            filename="my-dividends.csv"
            label={t("trading.exportCsv")}
            onError={(m) => notify(m, "err")}
          />
        }
      />
      <div className="mb-5 grid gap-3 sm:grid-cols-3">
        <Stat label={t("div.totalReceived")} value={mine ? usdc(mine.total_received) : "…"} />
        <Stat label={t("div.pendingClaim")} value={mine ? usdc(mine.total_claimable ?? "0") : "…"} />
        <Stat label={t("div.payoutCount")} value={mine ? mine.items.length : "…"} />
      </div>
      <Card title={t("div.incomeTitle")} flush>
        {!mine ? (
          <Empty>{t("div.loading")}</Empty>
        ) : mine.items.length === 0 ? (
          <Empty>{t("div.emptyIncome")}</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>{t("div.period")}</th>
                <th>{t("div.asset")}</th>
                <th className="text-right">{t("div.gross")}</th>
                <th className="text-right">{t("div.tax")}</th>
                <th className="text-right">{t("div.net")}</th>
                <th>{t("div.report")}</th>
                <th>{t("div.status")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {mine.items.map((p) => (
                <tr key={p.id}>
                  <td>
                    <div className="font-medium">{p.period_label}</div>
                    <div className="text-xs text-[var(--muted)]">{isoTime(p.created_at)}</div>
                  </td>
                  <td className="mono">{p.symbol}</td>
                  <td className="text-right tabular-nums">{usdc(p.gross_raw ?? p.amount)}</td>
                  <td className="text-right tabular-nums">{usdc(p.tax_raw ?? "0")}</td>
                  <td className="text-right font-medium tabular-nums">{usdc(p.net_raw ?? p.amount)}</td>
                  <td className="text-xs text-[var(--muted)]">
                    {p.period_report?.id != null ? (
                      <PeriodReportDownload
                        reportId={p.period_report.id}
                        period={p.period_report.period}
                        hash={p.period_report.report_sha256}
                        t={t}
                        onError={(msg) => notify(msg, "err")}
                      />
                    ) : (
                      "—"
                    )}
                  </td>
                  <td>
                    <Badge tone={statusTone(p.status)}>{statusLabel(p.status, t)}</Badge>
                    {p.status === "claimable" && (
                      <div className="mt-1 text-xs text-[var(--muted)]">
                        {p.claim_note ?? `${t("div.deadlinePrefix")} ${deadlineText(p.deadline, lang)}`}
                      </div>
                    )}
                    {p.zero_reason && (
                      <div className="mt-1 text-xs text-[var(--muted)]">
                        {t("div.zeroReason")}: {p.zero_reason}
                      </div>
                    )}
                  </td>
                  <td className="text-right whitespace-nowrap">
                    {p.status === "claimable" && p.dist_status === "open" && (
                      <button className="btn btn-sm" disabled={!!busy} onClick={() => void claim(p.distribution_id)}>
                        {busy === `claim-${p.distribution_id}` ? t("div.claiming") : t("div.claim")}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </>
  );
}

function OversightDividends() {
  const { role, fail } = useShell();
  const { t } = useLanguage();
  const holdings = useHoldings(fail);
  const [openId, setOpenId] = useState<number | null>(null);
  const [assetId, setAssetId] = useState<number | null>(null);
  const assets = holdings.data ?? [];
  const isAuditor = role === "auditor";

  return (
    <>
      <PageHeader
        title={isAuditor ? t("div.auditorPageTitle") : t("div.oversightPageTitle")}
        subtitle={isAuditor ? t("roles.auditor.dividendsSubtitle") : t("div.oversightSub")}
      />
      {isAuditor && (
        <div className="mb-5 space-y-3">
          <Field label={t("div.asset")}>
            <select
              className="input max-w-md"
              value={assetId ?? ""}
              onChange={(e) => setAssetId(e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">{t("div.pickAsset")}</option>
              {assets.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.symbol} · {a.title}
                </option>
              ))}
            </select>
          </Field>
          <PeriodReportsPanel assetId={assetId} canSignAuditor />
        </div>
      )}
      <div className="space-y-5">
        {openId != null && <DistributionDetail key={openId} id={openId} onClose={() => setOpenId(null)} />}
        <History onOpen={(d) => setOpenId(d.id)} />
      </div>
    </>
  );
}

function DividendsPage() {
  const { role } = useShell();
  if (role === "issuer") return <IssuerDividends />;
  if (role === "investor") return <InvestorDividends />;
  return <OversightDividends />;
}

export default function Page() {
  return (
    <AppShell allow={["admin", "compliance", "issuer", "investor", "auditor"]}>
      <DividendsPage />
    </AppShell>
  );
}
