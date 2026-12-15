"use client";

import { FormEvent, useState } from "react";
import { Tag } from "@/components/ds/primitives";
import { useLanguage } from "@/context/LanguageContext";
import { api, type LedgerEntryItem, type PeriodSummary } from "@/lib/api";
import { friendlyError, toRaw, usdc, USDC_DECIMALS } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { safeDocHref, shortHash } from "./safeHref";

const CATEGORIES = [
  "rent",
  "management_fee",
  "maintenance",
  "land_tax",
  "insurance",
  "spv_fee",
  "other",
] as const;

const PERIOD_RE = /^\d{4}-(0[1-9]|1[0-2])$/;

function currentPeriod() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

export function LedgerTab({
  assetId,
  canWrite,
  onNotify,
  onFail,
}: {
  assetId: number;
  canWrite: boolean;
  onNotify: (text: string, kind?: "ok" | "err") => void;
  onFail: (err: unknown) => void;
}) {
  const { t } = useLanguage();
  const [period, setPeriod] = useState(currentPeriod);
  const periodOk = PERIOD_RE.test(period);
  const periodKey = periodOk ? period : "invalid";

  const entries = useData(
    () => (periodOk ? api.listLedger(assetId, period) : Promise.resolve([] as LedgerEntryItem[])),
    onFail,
    `${assetId}:${periodKey}`,
  );
  const summaryLoad = useData(
    () => (periodOk ? api.periodSummary(assetId, period) : Promise.resolve(null as PeriodSummary | null)),
    onFail,
    `summary:${assetId}:${periodKey}:${entries.data?.length ?? 0}`,
  );
  const reserves = useData(() => api.getReserves(assetId), onFail, assetId);
  const leases = useData(() => api.listLeases(assetId), onFail, assetId);
  const { busy, run } = useBusy();

  const summary =
    periodOk && summaryLoad.data && summaryLoad.data.period === period ? summaryLoad.data : null;

  const [kind, setKind] = useState("income");
  const [category, setCategory] = useState("rent");
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [currencyNote, setCurrencyNote] = useState("");
  const [docSha, setDocSha] = useState("");
  const [docUri, setDocUri] = useState("");
  const [leaseId, setLeaseId] = useState<string>("");
  const [vacancyDraft, setVacancyDraft] = useState<string | null>(null);
  const [maintDraft, setMaintDraft] = useState<string | null>(null);
  const [voidingId, setVoidingId] = useState<number | null>(null);
  const [voidReason, setVoidReason] = useState("");

  const vacancyBps = vacancyDraft ?? String(reserves.data?.vacancy_bps ?? 300);
  const maintBps = maintDraft ?? String(reserves.data?.maintenance_bps ?? 100);

  const kindLabel = (k: string) => t(`ops.ledger.kind.${k}`, k);
  const catLabel = (c: string) => t(`ops.ledger.cat.${c}`, c);

  const reloadAll = async () => {
    await entries.reload();
    await summaryLoad.reload();
    await reserves.reload();
    await leases.reload();
  };

  let distributableNegative = false;
  if (summary) {
    try {
      distributableNegative = BigInt(summary.distributable_raw) < BigInt(0);
    } catch {
      distributableNegative = summary.distributable_raw.startsWith("-");
    }
  }

  const submitEntry = (e: FormEvent) => {
    e.preventDefault();
    if (!canWrite || !periodOk) return;
    void run("entry", async () => {
      try {
        await api.createLedgerEntry(assetId, {
          period,
          kind,
          category,
          amount_raw: toRaw(amount, USDC_DECIMALS),
          currency_note: currencyNote.trim(),
          doc_sha256: docSha.trim().toLowerCase(),
          doc_uri: docUri.trim(),
          note: note.trim(),
          lease_id: leaseId ? Number(leaseId) : null,
        });
        onNotify(t("ops.ledger.created", "Đã ghi sổ"), "ok");
        setAmount("");
        setNote("");
        setDocSha("");
        setDocUri("");
        setLeaseId("");
        await reloadAll();
      } catch (err) {
        onNotify(friendlyError(err), "err");
      }
    });
  };

  const confirmVoid = (entryId: number) => {
    if (!canWrite || !voidReason.trim()) return;
    void run(`void-${entryId}`, async () => {
      try {
        await api.voidLedgerEntry(entryId, voidReason.trim());
        onNotify(t("ops.ledger.voided", "Đã void dòng sổ"), "ok");
        setVoidingId(null);
        setVoidReason("");
        await reloadAll();
      } catch (err) {
        onNotify(friendlyError(err), "err");
      }
    });
  };

  const saveReserves = (e: FormEvent) => {
    e.preventDefault();
    if (!canWrite) return;
    void run("reserves", async () => {
      try {
        await api.putReserves(assetId, {
          vacancy_bps: Number(vacancyBps),
          maintenance_bps: Number(maintBps),
        });
        onNotify(t("ops.reserve.saved", "Đã lưu chính sách dự phòng"), "ok");
        setVacancyDraft(null);
        setMaintDraft(null);
        await reloadAll();
      } catch (err) {
        onNotify(friendlyError(err), "err");
      }
    });
  };

  const active = (entries.data ?? []).filter((r) => !r.voided);
  const incomeSum = active
    .filter((r) => r.kind === "income")
    .reduce((s, r) => s + BigInt(r.amount_raw), BigInt(0));
  const expenseSum = active
    .filter((r) => r.kind === "expense")
    .reduce((s, r) => s + BigInt(r.amount_raw), BigInt(0));

  return (
    <div className="ds-stack">
      <section className="ds-panel" aria-label={t("ops.ledger.period", "Kỳ")}>
        <div className="ds-panel-body flex flex-wrap items-end gap-3">
          <label className="ds-field">
            <span>{t("ops.ledger.period", "Kỳ (YYYY-MM)")}</span>
            <input
              className="ds-input"
              type="month"
              value={period}
              onChange={(e) => setPeriod(e.target.value)}
            />
          </label>
          {!periodOk && (
            <p className="ds-muted text-[13px]">{t("ops.ledger.periodInvalid", "Chọn kỳ hợp lệ YYYY-MM")}</p>
          )}
        </div>
      </section>

      {summary && (
        <section className="ds-panel" aria-labelledby="summary-h">
          <div className="ds-panel-head">
            <h2 id="summary-h">{t("ops.ledger.summaryTitle", "Tổng hợp kỳ")}</h2>
            {summary.vacant && <Tag tone="action">{t("ops.ledger.vacant", "Kỳ trống")}</Tag>}
          </div>
          <div className="ds-panel-body grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <div className="ds-sunken">
              <div className="ds-muted text-[12px]">{kindLabel("income")}</div>
              <div className="num tabular-nums text-[16px] font-semibold">{usdc(summary.income_raw)}</div>
            </div>
            <div className="ds-sunken">
              <div className="ds-muted text-[12px]">{kindLabel("expense")}</div>
              <div className="num tabular-nums text-[16px] font-semibold">{usdc(summary.expense_raw)}</div>
            </div>
            <div className="ds-sunken">
              <div className="ds-muted text-[12px]">
                {t("ops.ledger.vacancyReserve", "Dự phòng trống phòng")} ({summary.vacancy_bps} bps)
              </div>
              <div className="num tabular-nums text-[16px] font-semibold">{usdc(summary.vacancy_reserve_raw)}</div>
            </div>
            <div className="ds-sunken">
              <div className="ds-muted text-[12px]">
                {t("ops.ledger.maintReserve", "Dự phòng bảo trì")} ({summary.maintenance_bps} bps)
              </div>
              <div className="num tabular-nums text-[16px] font-semibold">{usdc(summary.maintenance_reserve_raw)}</div>
            </div>
            <div className="ds-sunken">
              <div className="ds-muted text-[12px]">{t("ops.ledger.distributable", "Lợi nhuận phân phối được")}</div>
              <div
                className={`num tabular-nums text-[16px] font-semibold ${
                  distributableNegative ? "text-[var(--ds-red)]" : "text-[var(--ds-jade)]"
                }`}
              >
                {usdc(summary.distributable_raw)}
              </div>
            </div>
          </div>
        </section>
      )}

      {canWrite && (
        <>
          <section className="ds-panel" aria-labelledby="reserve-h">
            <div className="ds-panel-head">
              <h2 id="reserve-h">{t("ops.reserve.title", "Chính sách dự phòng")}</h2>
            </div>
            <form className="ds-panel-body flex flex-wrap items-end gap-3" onSubmit={saveReserves}>
              <label className="ds-field">
                <span>{t("ops.reserve.vacancy", "Trống phòng (bps, 300–500)")}</span>
                <input
                  className="ds-input"
                  type="number"
                  min={300}
                  max={500}
                  value={vacancyBps}
                  onChange={(e) => setVacancyDraft(e.target.value)}
                />
              </label>
              <label className="ds-field">
                <span>{t("ops.reserve.maintenance", "Bảo trì (bps, 100–300)")}</span>
                <input
                  className="ds-input"
                  type="number"
                  min={100}
                  max={300}
                  value={maintBps}
                  onChange={(e) => setMaintDraft(e.target.value)}
                />
              </label>
              <button type="submit" className="ds-btn ds-btn-secondary" disabled={!!busy}>
                {busy === "reserves" ? t("common.saving", "Đang lưu…") : t("ops.reserve.save", "Lưu bps")}
              </button>
            </form>
          </section>

          <section className="ds-panel" aria-labelledby="entry-form-h">
            <div className="ds-panel-head">
              <h2 id="entry-form-h">{t("ops.ledger.formTitle", "Ghi phiếu thu / chi")}</h2>
            </div>
            <form className="ds-panel-body ds-stack" onSubmit={submitEntry}>
              <div className="grid gap-3 md:grid-cols-3">
                <label className="ds-field">
                  <span>{t("ops.ledger.kindLabel", "Loại")}</span>
                  <select className="ds-input" value={kind} onChange={(e) => setKind(e.target.value)}>
                    <option value="income">{kindLabel("income")}</option>
                    <option value="expense">{kindLabel("expense")}</option>
                  </select>
                </label>
                <label className="ds-field">
                  <span>{t("ops.ledger.categoryLabel", "Danh mục")}</span>
                  <select className="ds-input" value={category} onChange={(e) => setCategory(e.target.value)}>
                    {CATEGORIES.map((c) => (
                      <option key={c} value={c}>
                        {catLabel(c)}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="ds-field">
                  <span>{t("ops.ledger.amountInput", "Số tiền (mUSDC)")}</span>
                  <input className="ds-input" required value={amount} onChange={(e) => setAmount(e.target.value)} />
                </label>
                <label className="ds-field">
                  <span>{t("ops.ledger.leaseLink", "Hợp đồng thuê (tuỳ chọn)")}</span>
                  <select className="ds-input" value={leaseId} onChange={(e) => setLeaseId(e.target.value)}>
                    <option value="">{t("ops.ledger.noLease", "— Không gắn —")}</option>
                    {(leases.data ?? []).map((l) => (
                      <option key={l.id} value={l.id}>
                        #{l.id} · {l.tenant_name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="ds-field md:col-span-2">
                  <span>{t("ops.ledger.docHash", "Hash chứng từ (sha256)")}</span>
                  <input className="ds-input font-mono text-[13px]" required pattern="[0-9a-fA-F]{64}" value={docSha} onChange={(e) => setDocSha(e.target.value)} />
                </label>
                <label className="ds-field">
                  <span>{t("ops.ledger.docUri", "URI chứng từ")}</span>
                  <input
                    className="ds-input"
                    value={docUri}
                    onChange={(e) => setDocUri(e.target.value)}
                    placeholder={t("ops.uriPlaceholder", "https://… hoặc ipfs://…")}
                  />
                </label>
                <label className="ds-field md:col-span-2">
                  <span>{t("ops.ledger.currencyNote", "Ghi chú quy đổi")}</span>
                  <input className="ds-input" value={currencyNote} onChange={(e) => setCurrencyNote(e.target.value)} />
                </label>
                <label className="ds-field">
                  <span>{t("ops.ledger.note", "Ghi chú")}</span>
                  <input className="ds-input" value={note} onChange={(e) => setNote(e.target.value)} />
                </label>
              </div>
              <button type="submit" className="ds-btn ds-btn-primary" disabled={!!busy || !periodOk}>
                {busy === "entry" ? t("common.saving", "Đang lưu…") : t("ops.ledger.submit", "Ghi sổ")}
              </button>
            </form>
          </section>
        </>
      )}

      <section className="ds-panel" aria-labelledby="ledger-table-h">
        <div className="ds-panel-head">
          <h2 id="ledger-table-h">{t("ops.ledger.tableTitle", "Sổ cái thu chi")}</h2>
        </div>
        {!entries.data ? (
          <p className="ds-empty">{t("common.loading", "Đang tải…")}</p>
        ) : entries.data.length === 0 ? (
          <p className="ds-empty">{t("ops.ledger.empty", "Chưa có dòng sổ trong kỳ này.")}</p>
        ) : (
          <table className="ds-table">
            <thead>
              <tr>
                <th>{t("ops.ledger.date", "Ngày")}</th>
                <th>{t("ops.ledger.periodCol", "Kỳ")}</th>
                <th>{t("ops.ledger.kindLabel", "Loại")}</th>
                <th>{t("ops.ledger.categoryLabel", "Danh mục")}</th>
                <th className="r">{t("ops.ledger.amountCol", "Số tiền")}</th>
                <th>{t("ops.lease.docCol", "Chứng từ")}</th>
                <th>{t("ops.ledger.author", "Người ghi")}</th>
                {canWrite && <th />}
              </tr>
            </thead>
            <tbody>
              {entries.data.map((row: LedgerEntryItem) => {
                const href = safeDocHref(row.doc_uri);
                return (
                  <tr key={row.id} className={row.voided ? "opacity-60" : undefined}>
                    <td className="text-[13px]">{row.created_at ? row.created_at.slice(0, 10) : "—"}</td>
                    <td>{row.period}</td>
                    <td>{kindLabel(row.kind)}</td>
                    <td>{catLabel(row.category)}</td>
                    <td className={`r num tabular-nums ${row.voided ? "line-through" : ""}`}>{usdc(row.amount_raw)}</td>
                    <td>
                      <span className="ds-hash" title={row.doc_sha256}>
                        {shortHash(row.doc_sha256)}
                      </span>
                      {href && (
                        <a className="ds-link ml-2 text-[12px]" href={href} target="_blank" rel="noreferrer">
                          {t("ops.viewDoc", "Xem")}
                        </a>
                      )}
                      {row.voided && (
                        <div className="ds-muted text-[12px] mt-1">
                          {t("ops.ledger.voidedTag", "Đã void")}: {row.void_reason || "—"}
                        </div>
                      )}
                    </td>
                    <td className="text-[13px]">{row.created_by_name ?? `#${row.created_by}`}</td>
                    {canWrite && (
                      <td className="r align-top">
                        {!row.voided && voidingId !== row.id && (
                          <button
                            type="button"
                            className="ds-btn ds-btn-secondary ds-btn-sm"
                            disabled={!!busy}
                            onClick={() => {
                              setVoidingId(row.id);
                              setVoidReason("");
                            }}
                          >
                            {t("ops.ledger.void", "Void")}
                          </button>
                        )}
                        {!row.voided && voidingId === row.id && (
                          <div className="ds-stack gap-1 min-w-[180px]">
                            <input
                              className="ds-input text-[13px]"
                              placeholder={t("ops.ledger.voidReason", "Lý do void")}
                              value={voidReason}
                              onChange={(e) => setVoidReason(e.target.value)}
                            />
                            <div className="flex gap-1">
                              <button
                                type="button"
                                className="ds-btn ds-btn-primary ds-btn-sm"
                                disabled={!!busy || !voidReason.trim()}
                                onClick={() => confirmVoid(row.id)}
                              >
                                {t("ops.ledger.voidConfirm", "Xác nhận")}
                              </button>
                              <button
                                type="button"
                                className="ds-btn ds-btn-secondary ds-btn-sm"
                                onClick={() => setVoidingId(null)}
                              >
                                {t("ops.common.cancel", "Hủy")}
                              </button>
                            </div>
                          </div>
                        )}
                      </td>
                    )}
                  </tr>
                );
              })}
              <tr>
                <td colSpan={4} className="font-semibold">
                  {t("ops.ledger.totals", "Tổng (không gồm void)")}
                </td>
                <td className="r num tabular-nums font-semibold">
                  <div>+{usdc(incomeSum.toString())}</div>
                  <div className="ds-muted">−{usdc(expenseSum.toString())}</div>
                </td>
                <td colSpan={canWrite ? 3 : 2} />
              </tr>
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
