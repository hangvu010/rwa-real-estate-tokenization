"use client";

import { FormEvent, useEffect, useState } from "react";
import { Tag } from "@/components/ds/primitives";
import { useLanguage } from "@/context/LanguageContext";
import { api, type LedgerEntryItem, type PeriodSummary } from "@/lib/api";
import { friendlyError, toRaw, usdc, USDC_DECIMALS } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

const CATEGORIES = [
  "rent",
  "management_fee",
  "maintenance",
  "land_tax",
  "insurance",
  "spv_fee",
  "other",
] as const;

function shortHash(h: string) {
  if (!h || h.length < 12) return h || "—";
  return `${h.slice(0, 8)}…${h.slice(-4)}`;
}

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
  const entries = useData(() => api.listLedger(assetId, period), onFail);
  const reserves = useData(() => api.getReserves(assetId), onFail);
  const { busy, run } = useBusy();

  const [summary, setSummary] = useState<PeriodSummary | null>(null);
  const [kind, setKind] = useState("income");
  const [category, setCategory] = useState("rent");
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [currencyNote, setCurrencyNote] = useState("");
  const [docSha, setDocSha] = useState("");
  const [docUri, setDocUri] = useState("");
  const [vacancyBps, setVacancyBps] = useState("300");
  const [maintBps, setMaintBps] = useState("100");

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const s = await api.periodSummary(assetId, period);
        if (!cancelled) setSummary(s);
      } catch (err) {
        if (!cancelled) onFail(err);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [assetId, period, entries.data, onFail]);

  useEffect(() => {
    if (reserves.data) {
      setVacancyBps(String(reserves.data.vacancy_bps));
      setMaintBps(String(reserves.data.maintenance_bps));
    }
  }, [reserves.data]);

  const reloadAll = async () => {
    await entries.reload();
    await reserves.reload();
  };

  const submitEntry = (e: FormEvent) => {
    e.preventDefault();
    if (!canWrite) return;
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
        });
        onNotify(t("ops.ledger.created", "Đã ghi sổ"), "ok");
        setAmount("");
        setNote("");
        setDocSha("");
        setDocUri("");
        await reloadAll();
      } catch (err) {
        onNotify(friendlyError(err), "err");
      }
    });
  };

  const voidEntry = (row: LedgerEntryItem) => {
    if (!canWrite || row.voided) return;
    const reason = window.prompt(t("ops.ledger.voidPrompt", "Lý do void dòng sổ:"));
    if (!reason?.trim()) return;
    void run(`void-${row.id}`, async () => {
      try {
        await api.voidLedgerEntry(row.id, reason.trim());
        onNotify(t("ops.ledger.voided", "Đã void dòng sổ"), "ok");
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
            <input className="ds-input" value={period} onChange={(e) => setPeriod(e.target.value)} pattern="\d{4}-\d{2}" />
          </label>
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
              <div className="ds-muted text-[12px]">{t("ops.ledger.income", "Thu")}</div>
              <div className="tabular-nums text-[16px] font-semibold">{usdc(summary.income_raw)}</div>
            </div>
            <div className="ds-sunken">
              <div className="ds-muted text-[12px]">{t("ops.ledger.expense", "Chi")}</div>
              <div className="tabular-nums text-[16px] font-semibold">{usdc(summary.expense_raw)}</div>
            </div>
            <div className="ds-sunken">
              <div className="ds-muted text-[12px]">
                {t("ops.ledger.vacancyReserve", "Dự phòng trống phòng")} ({summary.vacancy_bps} bps)
              </div>
              <div className="tabular-nums text-[16px] font-semibold">{usdc(summary.vacancy_reserve_raw)}</div>
            </div>
            <div className="ds-sunken">
              <div className="ds-muted text-[12px]">
                {t("ops.ledger.maintReserve", "Dự phòng bảo trì")} ({summary.maintenance_bps} bps)
              </div>
              <div className="tabular-nums text-[16px] font-semibold">{usdc(summary.maintenance_reserve_raw)}</div>
            </div>
            <div className="ds-sunken">
              <div className="ds-muted text-[12px]">{t("ops.ledger.distributable", "Lợi nhuận phân phối được")}</div>
              <div className="tabular-nums text-[16px] font-semibold text-[var(--ds-jade)]">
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
                <input className="ds-input" type="number" min={300} max={500} value={vacancyBps} onChange={(e) => setVacancyBps(e.target.value)} />
              </label>
              <label className="ds-field">
                <span>{t("ops.reserve.maintenance", "Bảo trì (bps, 100–300)")}</span>
                <input className="ds-input" type="number" min={100} max={300} value={maintBps} onChange={(e) => setMaintBps(e.target.value)} />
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
                  <span>{t("ops.ledger.kind", "Loại")}</span>
                  <select className="ds-input" value={kind} onChange={(e) => setKind(e.target.value)}>
                    <option value="income">{t("ops.ledger.income", "Thu")}</option>
                    <option value="expense">{t("ops.ledger.expense", "Chi")}</option>
                  </select>
                </label>
                <label className="ds-field">
                  <span>{t("ops.ledger.category", "Danh mục")}</span>
                  <select className="ds-input" value={category} onChange={(e) => setCategory(e.target.value)}>
                    {CATEGORIES.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="ds-field">
                  <span>{t("ops.ledger.amount", "Số tiền (mUSDC)")}</span>
                  <input className="ds-input" required value={amount} onChange={(e) => setAmount(e.target.value)} />
                </label>
                <label className="ds-field md:col-span-2">
                  <span>{t("ops.ledger.docHash", "Hash chứng từ (sha256)")}</span>
                  <input className="ds-input font-mono text-[13px]" required pattern="[0-9a-fA-F]{64}" value={docSha} onChange={(e) => setDocSha(e.target.value)} />
                </label>
                <label className="ds-field">
                  <span>{t("ops.ledger.docUri", "URI chứng từ")}</span>
                  <input className="ds-input" value={docUri} onChange={(e) => setDocUri(e.target.value)} />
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
              <button type="submit" className="ds-btn ds-btn-primary" disabled={!!busy}>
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
                <th>{t("ops.ledger.period", "Kỳ")}</th>
                <th>{t("ops.ledger.kind", "Loại")}</th>
                <th>{t("ops.ledger.category", "Danh mục")}</th>
                <th className="r">{t("ops.ledger.amount", "Số tiền")}</th>
                <th>{t("ops.ledger.docHash", "Chứng từ")}</th>
                <th>{t("ops.ledger.author", "Người ghi")}</th>
                {canWrite && <th />}
              </tr>
            </thead>
            <tbody>
              {entries.data.map((row) => (
                <tr key={row.id} className={row.voided ? "opacity-50 line-through" : undefined}>
                  <td className="text-[13px]">{row.created_at ? row.created_at.slice(0, 10) : "—"}</td>
                  <td>{row.period}</td>
                  <td>{row.kind}</td>
                  <td>{row.category}</td>
                  <td className="r tabular-nums">{usdc(row.amount_raw)}</td>
                  <td>
                    <span className="ds-hash" title={row.doc_sha256}>
                      {shortHash(row.doc_sha256)}
                    </span>
                    {row.doc_uri && (
                      <a className="ds-link ml-2 text-[12px]" href={row.doc_uri} target="_blank" rel="noreferrer">
                        {t("ops.viewDoc", "Xem")}
                      </a>
                    )}
                  </td>
                  <td className="text-[13px]">{row.created_by_name ?? `#${row.created_by}`}</td>
                  {canWrite && (
                    <td className="r">
                      {!row.voided && (
                        <button
                          type="button"
                          className="ds-btn ds-btn-secondary ds-btn-sm"
                          disabled={!!busy}
                          onClick={() => voidEntry(row)}
                        >
                          {t("ops.ledger.void", "Void")}
                        </button>
                      )}
                    </td>
                  )}
                </tr>
              ))}
              <tr>
                <td colSpan={4} className="font-semibold">
                  {t("ops.ledger.totals", "Tổng (không gồm void)")}
                </td>
                <td className="r tabular-nums font-semibold">
                  <div>
                    +{usdc(incomeSum.toString())}
                  </div>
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
