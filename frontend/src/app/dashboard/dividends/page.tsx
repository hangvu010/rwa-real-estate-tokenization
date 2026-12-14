"use client";

import { FormEvent, useState } from "react";
import { Coins } from "lucide-react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field, PageHeader, Stat, Who } from "@/components/ui";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { useLanguage } from "@/context/LanguageContext";
import { api, downloadAuthed, type DividendPlan, type Distribution, type PeriodReportItem } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { USDC_DECIMALS, friendlyError, pct, isoTime, shortAddr, toRaw, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { useHoldings } from "@/lib/useHoldings";
import { signTypedData } from "@/lib/wallet";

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

function statusLabel(status: string, t: (key: string, fallback?: string) => string) {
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
  t: (key: string, fallback?: string) => string;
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
      {busy ? t("div.downloadingReport", "Đang tải…") : `${period} · ${shortAddr(hash)}`}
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
        notify(`Đã thu hồi ${usdc(res.reclaimed_amount ?? "0")} chưa ai nhận`, "ok");
        await list.reload();
        await refreshUsdc();
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });
  return (
    <Card title="Lịch sử phân phối" flush>
      {!list.data ? (
        <Empty>Đang tải…</Empty>
      ) : list.data.length === 0 ? (
        <Empty>Chưa có đợt chia cổ tức</Empty>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Kỳ</th>
              <th>Tài sản</th>
              <th className="text-right">Tổng chi</th>
              <th className="text-right">Người nhận</th>
              <th>Snapshot</th>
              <th>Trạng thái</th>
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
                      Merkle · đã nhận {usdc(d.claimed_amount ?? "0")}
                      {d.tax_bps ? ` · thuế ${d.tax_bps} bps` : ""}
                    </div>
                  )}
                </td>
                <td className="space-x-2 text-right whitespace-nowrap">
                  {canReclaim && d.mode === "merkle" && d.status === "closed" && (
                    <button className="btn btn-sm" disabled={!!busy} onClick={() => void reclaim(d)}>
                      {busy === `reclaim-${d.id}` ? "Đang thu hồi…" : "Thu hồi phần dư"}
                    </button>
                  )}
                  <button className="btn btn-ghost btn-sm" onClick={() => onOpen(d)}>
                    Chi tiết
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
    <Card title={d ? `Đợt #${d.id} · ${d.period_label}` : "Đang tải…"} actions={<button className="btn btn-ghost btn-sm" onClick={onClose}>Đóng</button>} flush>
      {!d ? (
        <Empty>Đang tải…</Empty>
      ) : (
        <>
          {d.mode === "merkle" && d.onchain_id != null && (
            <div className="space-y-1 border-b border-[var(--line)] px-4 py-3 text-xs text-[var(--muted)]">
              <div>
                Merkle · đợt on-chain #{d.onchain_id} · hạn nhận {deadlineText(d.deadline, lang)} · đã nhận{" "}
                {usdc(d.claimed_amount ?? "0")} / {usdc(d.distributed_amount)}
                {d.reclaimed_amount != null && ` · đã thu hồi ${usdc(d.reclaimed_amount)}`}
                {d.tax_bps ? ` · thuế ${d.tax_bps} bps` : ""}
              </div>
              <div className="mono break-all" title="Merkle root lưu trên DividendDistributor">
                root {d.merkle_root}
              </div>
            </div>
          )}
          {d.period_report && (
            <div className="border-b border-[var(--line)] px-4 py-2 text-xs text-[var(--muted)]">
              Báo cáo kỳ {d.period_report.period} · sha256 {shortAddr(d.period_report.report_sha256)}
            </div>
          )}
          <table className="table">
            <thead>
              <tr>
                <th>Nhà đầu tư</th>
                <th className="text-right">Số dư snapshot</th>
                <th className="text-right">Tỷ lệ</th>
                <th className="text-right">Gộp</th>
                <th className="text-right">Thuế</th>
                <th className="text-right">Thực nhận</th>
                <th>Tx</th>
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
                      <Badge tone="bad">{p.error || p.status}</Badge>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {d.excluded.length > 0 && (
            <div className="border-t border-[var(--line)] px-4 py-3 text-xs text-[var(--muted)]">
              Loại khỏi đợt chia:{" "}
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
        notify(t("div.createReport", "Tạo báo cáo kỳ"), "ok");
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
        if (!user?.address) throw new Error("Chưa có địa chỉ ví");
        await signPeriodReport(r.id, user.address);
        notify(t("div.signReport", "Ký báo cáo"), "ok");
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
            ? `${t("div.zeroPublished", "Công bố 0 đồng")}: ${res.zero_reason ?? res.notes}`
            : `Đã nạp ${usdc(res.distributed_amount)} · ${res.recipients_count} NĐT`,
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
      <Card title={t("div.periodReports", "Báo cáo kỳ")}>
        <Empty>{t("div.selectAsset", "Chọn tài sản để xem báo cáo kỳ.")}</Empty>
      </Card>
    );
  }

  return (
    <Card title={t("div.periodReports", "Báo cáo kỳ")}>
      <p className="mb-3 text-sm text-[var(--muted)]">{t("div.periodReports.sub", "")}</p>
      {canCreate && (
        <form className="mb-4 grid gap-3 sm:grid-cols-2" onSubmit={create}>
          <Field label={`${t("div.period", "Kỳ")} (YYYY-MM)`}>
            <input
              className="input"
              required
              placeholder="2026-03"
              value={period}
              onChange={(e) => setPeriod(e.target.value)}
            />
          </Field>
          <button className="btn self-end" type="submit" disabled={busy === "create-report"}>
            {busy === "create-report" ? "…" : t("div.createReport", "Tạo báo cáo kỳ")}
          </button>
        </form>
      )}
      {canDistribute && (
        <div className="mb-4 grid gap-3 sm:grid-cols-2">
          <Field label={t("div.taxBps", "Thuế khấu trừ (bps)")}>
            <input className="input" inputMode="numeric" value={taxBps} onChange={(e) => setTaxBps(e.target.value)} />
            <p className="mt-1 text-xs text-[var(--muted)]">{t("div.taxBps.hint", "")}</p>
          </Field>
          <Field label={t("div.claimDays", "Số ngày nhận")}>
            <input className="input" inputMode="numeric" value={days} onChange={(e) => setDays(e.target.value)} />
          </Field>
        </div>
      )}
      {!reports.data ? (
        <Empty>{t("div.loading", "Đang tải…")}</Empty>
      ) : reports.data.length === 0 ? (
        <Empty>{t("div.noPeriodReports", "Chưa có báo cáo kỳ")}</Empty>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>{t("div.period", "Kỳ")}</th>
              <th className="text-right">{t("div.ledgerIn", "Thu")}</th>
              <th className="text-right">{t("div.ledgerOut", "Chi")}</th>
              <th className="text-right">{t("nav.distribute", "Phân phối")}</th>
              <th>EIP-712</th>
              <th>{t("div.status", "Trạng thái")}</th>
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
                    <div>{r.issuer_signature ? t("div.issuerSigned", "Issuer đã ký") : "Issuer —"}</div>
                    <div>{r.auditor_signature ? t("div.auditorSigned", "Kiểm toán đã ký") : "Auditor —"}</div>
                  </td>
                  <td>
                    <Badge tone={statusTone(r.status)}>{statusLabel(r.status, t)}</Badge>
                    {r.zero_reason && (
                      <div className="mt-1 text-xs text-[var(--muted)]">
                        {t("div.zeroReason", "Lý do")}: {r.zero_reason}
                      </div>
                    )}
                  </td>
                  <td className="space-x-2 text-right whitespace-nowrap">
                    {(needIssuer || needAuditor) && (
                      <button className="btn btn-sm" disabled={!!busy} onClick={() => void sign(r)}>
                        {busy === `sign-${r.id}` ? "…" : t("div.signReport", "Ký báo cáo")}
                      </button>
                    )}
                    {canDist && (
                      <button className="btn btn-sm" disabled={!!busy} onClick={() => void distribute(r)}>
                        {busy === `dist-${r.id}` ? "…" : t("div.distributeFromReport", "Tạo phân phối từ báo cáo")}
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
          merkle ? await api.merklePreview(Number(form.asset_id), raw) : await api.dividendPreview(Number(form.asset_id), raw)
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
          period_label: form.period.trim() || "Kỳ cổ tức",
          notes: form.notes,
        };
        if (merkle) {
          const res = await api.createMerkleDividend({ ...body, claim_days: Number(form.days) || 30 });
          notify(
            `Đã nạp ${usdc(res.distributed_amount)} vào DividendDistributor; ${res.recipients_count} nhà đầu tư tự nhận trước ${deadlineText(res.deadline, lang)}`,
            "ok"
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
            ? `Đã chia ${usdc(res.distributed_amount)} cho ${res.recipients_count} nhà đầu tư`
            : `Đợt chia ${res.status}: kiểm tra chi tiết`,
          res.status === "done" ? "ok" : "err"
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
      <PageHeader
        title={t("div.issuerHeaderTitle", "Phân phối cổ tức")}
        subtitle={t(
          "div.issuerHeaderSub",
          "Chia mUSDC theo tỷ lệ số dư token tại block snapshot. Tài sản theo hồ sơ: tạo báo cáo kỳ → ký EIP-712 → phân phối Merkle.",
        )}
      />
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
              <Coins className="h-4 w-4 text-[var(--ds-jade)]" strokeWidth={1.75} />{" "}
              {t("div.newLegacyTitle", "Đợt chia mới (legacy)")}
            </span>
          }
        >
          <form className="grid gap-3" onSubmit={preview}>
            <Field label={t("div.asset", "Tài sản")}>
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
                  {t("div.pickAsset", "Chọn tài sản")}
                </option>
                {mine.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.symbol} · {a.title}
                  </option>
                ))}
              </select>
            </Field>
            <Field label={`${t("div.totalPayoutWallet", "Tổng chi (mUSDC) · ví đang có")} ${usdcRaw == null ? "…" : usdc(usdcRaw)}`}>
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
            <Field label={t("div.method", "Cách chia")}>
              <select
                className="input"
                value={form.mode}
                onChange={(e) => {
                  setForm({ ...form, mode: e.target.value });
                  setPlan(null);
                }}
              >
                <option value="merkle">{t("div.methodMerkle", "Merkle: nạp một lần, nhà đầu tư tự nhận")}</option>
                <option value="push">{t("div.methodPush", "Chuyển trực tiếp từng ví (cách cũ)")}</option>
              </select>
            </Field>
            {merkle && (
              <Field label={t("div.claimWindowDays", "Hạn nhận (ngày)")}>
                <input
                  className="input"
                  inputMode="numeric"
                  value={form.days}
                  onChange={(e) => setForm({ ...form, days: e.target.value })}
                />
              </Field>
            )}
            <Field label={t("div.period", "Kỳ")}>
              <input
                className="input"
                placeholder={t("div.periodPlaceholder", "Quý 4/2026")}
                value={form.period}
                onChange={(e) => setForm({ ...form, period: e.target.value })}
              />
            </Field>
            <Field label={t("div.notes", "Ghi chú")}>
              <input className="input" value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
            </Field>
            <button className="btn btn-ghost" type="submit" disabled={busy === "preview"}>
              {busy === "preview" ? t("div.previewing", "Đang tính…") : t("div.previewBtn", "Xem trước phân bổ")}
            </button>
            <button className="btn" type="button" disabled={!plan || plan.payouts.length === 0 || !!busy} onClick={() => void distribute()}>
              {busy === "distribute"
                ? merkle
                  ? t("div.fundingMerkle", "Đang nạp mUSDC + root…")
                  : t("div.sendingUsdc", "Đang chuyển mUSDC…")
                : merkle
                  ? t("div.createMerkleLegacy", "Tạo đợt chia Merkle (legacy)")
                  : t("div.confirmDistribute", "Xác nhận chia cổ tức")}
            </button>
          </form>
        </Card>

        <div className="space-y-5 lg:col-span-2">
          {plan && (
            <Card title={`Phân bổ dự kiến · ${plan.symbol} · snapshot block #${plan.snapshot_block}`} flush>
              <div className="grid gap-3 p-4 sm:grid-cols-3">
                <Stat label="Cung hợp lệ" value={tokens(plan.eligible_supply)} hint={`Tổng cung ${tokens(plan.total_supply)}`} />
                <Stat label="Sẽ chi" value={usdc(plan.distributed_amount)} hint={`Dư làm tròn ${usdc(plan.dust)}`} />
                <Stat label="Người nhận" value={plan.payouts.length} hint={`${plan.excluded.length} ví bị loại`} />
              </div>
              {plan.mode === "merkle" && (
                <div className="border-t border-[var(--line)] px-4 py-2 text-xs text-[var(--muted)]">
                  <span className="mono break-all">root {plan.merkle_root}</span> · {plan.leaves} lá · snapshot kiểm bằng{" "}
                  {plan.snapshot_check === "events+eth_call" ? "sự kiện Transfer + balanceOf tại khối" : "sự kiện Transfer"}
                </div>
              )}
              {plan.payouts.length === 0 ? (
                <Empty>Không có nhà đầu tư hợp lệ để chia</Empty>
              ) : (
                <table className="table">
                  <thead>
                    <tr>
                      <th>Nhà đầu tư</th>
                      <th className="text-right">Số dư</th>
                      <th className="text-right">Tỷ lệ</th>
                      <th className="text-right">Nhận</th>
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
                      <span className="mono">{shortAddr(x.address)}</span> {x.display_name ? `(${x.display_name})` : ""} ·{" "}
                      {tokens(x.balance)} · {x.reason}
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
        notify(`Đã nhận ${usdc(res.amount)} về ví`, "ok");
        await data.reload();
        await refreshUsdc();
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });
  return (
    <>
      <PageHeader
        title={t("div.incomeTitle", "Thu nhập")}
        subtitle={t("div.incomeSub", "")}
        actions={<ExportCsvButton path="/export/my-dividends.csv" filename="my-dividends.csv" onError={(m) => notify(m, "err")} />}
      />
      <div className="mb-5 grid gap-3 sm:grid-cols-3">
        <Stat label={t("div.totalReceived", "Tổng đã nhận")} value={mine ? usdc(mine.total_received) : "…"} />
        <Stat label={t("div.pendingClaim", "Chờ nhận")} value={mine ? usdc(mine.total_claimable ?? "0") : "…"} />
        <Stat label={t("div.payoutCount", "Số lần nhận")} value={mine ? mine.items.length : "…"} />
      </div>
      <Card title={t("div.incomeTitle", "Thu nhập")} flush>
        {!mine ? (
          <Empty>{t("div.loading", "Đang tải…")}</Empty>
        ) : mine.items.length === 0 ? (
          <Empty>{t("div.emptyIncome", "Chưa nhận cổ tức nào")}</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>{t("div.period", "Kỳ")}</th>
                <th>{t("div.asset", "Tài sản")}</th>
                <th className="text-right">{t("div.gross", "Gộp")}</th>
                <th className="text-right">{t("div.tax", "Thuế khấu trừ")}</th>
                <th className="text-right">{t("div.net", "Thực nhận")}</th>
                <th>{t("div.report", "Báo cáo kỳ")}</th>
                <th>{t("div.status", "Trạng thái")}</th>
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
                        {p.claim_note ??
                          `${t("div.deadlinePrefix", "Hạn")} ${deadlineText(p.deadline, lang)}`}
                      </div>
                    )}
                    {p.zero_reason && (
                      <div className="mt-1 text-xs text-[var(--muted)]">
                        {t("div.zeroReason", "Lý do")}: {p.zero_reason}
                      </div>
                    )}
                  </td>
                  <td className="text-right whitespace-nowrap">
                    {p.status === "claimable" && p.dist_status === "open" && (
                      <button className="btn btn-sm" disabled={!!busy} onClick={() => void claim(p.distribution_id)}>
                        {busy === `claim-${p.distribution_id}`
                          ? t("div.claiming", "Đang nhận…")
                          : t("div.claim", "Nhận cổ tức")}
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
        title={isAuditor ? t("div.auditorPageTitle", "Báo cáo kỳ & cổ tức") : t("div.oversightPageTitle", "Cổ tức")}
        subtitle={
          isAuditor
            ? t(
                "roles.auditor.dividendsSubtitle",
                "Xem chứng từ Sổ cái và ký EIP-712 báo cáo lãi lỗ kỳ (ngoại lệ hẹp so với chế độ chỉ đọc).",
              )
            : t("div.oversightSub", "Theo dõi các đợt chia cổ tức của đơn vị phát hành (chỉ xem).")
        }
      />
      {isAuditor && (
        <div className="mb-5 space-y-3">
          <Field label={t("div.asset", "Tài sản")}>
            <select
              className="input max-w-md"
              value={assetId ?? ""}
              onChange={(e) => setAssetId(e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">{t("div.pickAsset", "Chọn tài sản")}</option>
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
