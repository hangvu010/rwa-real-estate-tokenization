"use client";

import { FormEvent, useState } from "react";
import { Tag } from "@/components/ds/primitives";
import { useLanguage } from "@/context/LanguageContext";
import { api, type LeaseItem } from "@/lib/api";
import { friendlyError, toRaw, usdc, USDC_DECIMALS } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

function shortHash(h: string) {
  if (!h || h.length < 12) return h || "—";
  return `${h.slice(0, 8)}…${h.slice(-4)}`;
}

export function LeasesTab({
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
  const leases = useData(() => api.listLeases(assetId), onFail);
  const { busy, run } = useBusy();

  const [tenant, setTenant] = useState("");
  const [tax, setTax] = useState("");
  const [rent, setRent] = useState("");
  const [deposit, setDeposit] = useState("0");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [period, setPeriod] = useState("month");
  const [escalation, setEscalation] = useState("");
  const [sha, setSha] = useState("");
  const [uri, setUri] = useState("");
  const [status, setStatus] = useState("draft");

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!canWrite) return;
    void run("create", async () => {
      try {
        await api.createLease(assetId, {
          tenant_name: tenant.trim(),
          tenant_tax_code: tax.trim() || null,
          rent_raw: toRaw(rent, USDC_DECIMALS),
          deposit_raw: toRaw(deposit || "0", USDC_DECIMALS),
          start_date: start,
          end_date: end,
          payment_period: period,
          escalation_json: escalation.trim(),
          file_sha256: sha.trim().toLowerCase(),
          file_uri: uri.trim(),
          status,
        });
        onNotify(t("ops.lease.created", "Đã tạo hợp đồng thuê"), "ok");
        setTenant("");
        setTax("");
        setRent("");
        setDeposit("0");
        setSha("");
        setUri("");
        await leases.reload();
      } catch (err) {
        onNotify(friendlyError(err), "err");
      }
    });
  };

  const setLeaseStatus = (row: LeaseItem, next: string) => {
    if (!canWrite) return;
    void run(`st-${row.id}`, async () => {
      try {
        await api.updateLease(row.id, { status: next });
        onNotify(t("ops.lease.updated", "Đã cập nhật hợp đồng"), "ok");
        await leases.reload();
      } catch (err) {
        onNotify(friendlyError(err), "err");
      }
    });
  };

  return (
    <div className="ds-stack">
      {canWrite && (
        <section className="ds-panel" aria-labelledby="lease-form-h">
          <div className="ds-panel-head">
            <h2 id="lease-form-h">{t("ops.lease.formTitle", "Thêm hợp đồng thuê")}</h2>
          </div>
          <form className="ds-panel-body ds-stack" onSubmit={submit}>
            <div className="grid gap-3 md:grid-cols-2">
              <label className="ds-field">
                <span>{t("ops.lease.tenant", "Bên thuê")}</span>
                <input className="ds-input" required value={tenant} onChange={(e) => setTenant(e.target.value)} />
              </label>
              <label className="ds-field">
                <span>{t("ops.lease.taxCode", "Mã số thuế")}</span>
                <input className="ds-input" value={tax} onChange={(e) => setTax(e.target.value)} />
              </label>
              <label className="ds-field">
                <span>{t("ops.lease.rent", "Giá thuê (mUSDC)")}</span>
                <input className="ds-input" required value={rent} onChange={(e) => setRent(e.target.value)} />
              </label>
              <label className="ds-field">
                <span>{t("ops.lease.deposit", "Tiền cọc (mUSDC)")}</span>
                <input className="ds-input" value={deposit} onChange={(e) => setDeposit(e.target.value)} />
              </label>
              <label className="ds-field">
                <span>{t("ops.lease.start", "Bắt đầu")}</span>
                <input className="ds-input" type="date" required value={start} onChange={(e) => setStart(e.target.value)} />
              </label>
              <label className="ds-field">
                <span>{t("ops.lease.end", "Kết thúc")}</span>
                <input className="ds-input" type="date" required value={end} onChange={(e) => setEnd(e.target.value)} />
              </label>
              <label className="ds-field">
                <span>{t("ops.lease.period", "Kỳ thanh toán")}</span>
                <select className="ds-input" value={period} onChange={(e) => setPeriod(e.target.value)}>
                  <option value="month">{t("ops.lease.month", "Tháng")}</option>
                  <option value="quarter">{t("ops.lease.quarter", "Quý")}</option>
                </select>
              </label>
              <label className="ds-field">
                <span>{t("ops.lease.status", "Trạng thái")}</span>
                <select className="ds-input" value={status} onChange={(e) => setStatus(e.target.value)}>
                  <option value="draft">draft</option>
                  <option value="active">active</option>
                  <option value="ended">ended</option>
                  <option value="terminated">terminated</option>
                </select>
              </label>
              <label className="ds-field md:col-span-2">
                <span>{t("ops.lease.escalation", "Điều khoản tăng giá (JSON)")}</span>
                <input className="ds-input" value={escalation} onChange={(e) => setEscalation(e.target.value)} placeholder='{"annual_pct":5}' />
              </label>
              <label className="ds-field">
                <span>{t("ops.lease.fileHash", "Hash tệp hợp đồng (sha256)")}</span>
                <input className="ds-input font-mono text-[13px]" required pattern="[0-9a-fA-F]{64}" value={sha} onChange={(e) => setSha(e.target.value)} />
              </label>
              <label className="ds-field">
                <span>{t("ops.lease.fileUri", "URI tệp")}</span>
                <input className="ds-input" value={uri} onChange={(e) => setUri(e.target.value)} />
              </label>
            </div>
            <button type="submit" className="ds-btn ds-btn-primary" disabled={!!busy}>
              {busy === "create" ? t("common.saving", "Đang lưu…") : t("ops.lease.submit", "Lưu hợp đồng")}
            </button>
          </form>
        </section>
      )}

      <section className="ds-panel" aria-labelledby="lease-list-h">
        <div className="ds-panel-head">
          <h2 id="lease-list-h">{t("ops.lease.listTitle", "Danh sách hợp đồng")}</h2>
        </div>
        {!leases.data ? (
          <p className="ds-empty">{t("common.loading", "Đang tải…")}</p>
        ) : leases.data.length === 0 ? (
          <p className="ds-empty">{t("ops.lease.empty", "Chưa có hợp đồng thuê.")}</p>
        ) : (
          <table className="ds-table">
            <thead>
              <tr>
                <th>{t("ops.lease.tenant", "Bên thuê")}</th>
                <th className="r">{t("ops.lease.rent", "Giá thuê")}</th>
                <th>{t("ops.lease.term", "Thời hạn")}</th>
                <th>{t("ops.lease.fileHash", "Chứng từ")}</th>
                <th>{t("ops.lease.status", "Trạng thái")}</th>
                {canWrite && <th />}
              </tr>
            </thead>
            <tbody>
              {leases.data.map((row) => (
                <tr key={row.id}>
                  <td>
                    <strong>{row.tenant_name}</strong>
                    {row.tenant_tax_code && <div className="ds-muted text-[12px]">{row.tenant_tax_code}</div>}
                  </td>
                  <td className="r tabular-nums">{usdc(row.rent_raw)}</td>
                  <td className="text-[13px]">
                    {row.start_date} → {row.end_date}
                    <div className="ds-muted">{row.payment_period}</div>
                  </td>
                  <td>
                    <span className="ds-hash" title={row.file_sha256}>
                      {shortHash(row.file_sha256)}
                    </span>
                    {row.file_uri && (
                      <a className="ds-link ml-2 text-[12px]" href={row.file_uri} target="_blank" rel="noreferrer">
                        {t("ops.viewDoc", "Xem")}
                      </a>
                    )}
                  </td>
                  <td>
                    <Tag tone={row.status === "active" ? "good" : "neutral"}>{row.status}</Tag>
                  </td>
                  {canWrite && (
                    <td className="r whitespace-nowrap">
                      {row.status === "draft" && (
                        <button
                          type="button"
                          className="ds-btn ds-btn-secondary ds-btn-sm"
                          disabled={!!busy}
                          onClick={() => setLeaseStatus(row, "active")}
                        >
                          active
                        </button>
                      )}
                      {row.status === "active" && (
                        <button
                          type="button"
                          className="ds-btn ds-btn-secondary ds-btn-sm"
                          disabled={!!busy}
                          onClick={() => setLeaseStatus(row, "ended")}
                        >
                          ended
                        </button>
                      )}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
