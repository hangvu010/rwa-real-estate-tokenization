"use client";

import { FormEvent, useState } from "react";
import { Tag } from "@/components/ds/primitives";
import { useLanguage } from "@/context/LanguageContext";
import { api, type LeaseCreateInput, type LeaseItem } from "@/lib/api";
import { fromRaw, friendlyError, toRaw, usdc, USDC_DECIMALS } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { safeDocHref, shortHash } from "./safeHref";

const LEASE_STATUSES = ["draft", "active", "ended", "terminated"] as const;

type FormState = {
  tenant: string;
  tax: string;
  rent: string;
  deposit: string;
  start: string;
  end: string;
  period: string;
  escalation: string;
  sha: string;
  uri: string;
  status: string;
};

const emptyForm = (): FormState => ({
  tenant: "",
  tax: "",
  rent: "",
  deposit: "0",
  start: "",
  end: "",
  period: "month",
  escalation: "",
  sha: "",
  uri: "",
  status: "draft",
});

function fromLease(row: LeaseItem): FormState {
  return {
    tenant: row.tenant_name,
    tax: row.tenant_tax_code ?? "",
    rent: fromRaw(row.rent_raw, USDC_DECIMALS),
    deposit: fromRaw(row.deposit_raw, USDC_DECIMALS),
    start: row.start_date ?? "",
    end: row.end_date ?? "",
    period: row.payment_period,
    escalation: row.escalation_json || "",
    sha: row.file_sha256,
    uri: row.file_uri || "",
    status: row.status,
  };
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
  const leases = useData(() => api.listLeases(assetId), onFail, assetId);
  const { busy, run } = useBusy();
  const [form, setForm] = useState<FormState>(emptyForm);
  const [editingId, setEditingId] = useState<number | null>(null);

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setForm((prev) => ({ ...prev, [key]: value }));

  const statusLabel = (s: string) => t(`ops.lease.status.${s}`, s);
  const periodLabel = (p: string) => t(`ops.lease.period.${p}`, p);

  const toBody = (): LeaseCreateInput => ({
    tenant_name: form.tenant.trim(),
    tenant_tax_code: form.tax.trim() || null,
    rent_raw: toRaw(form.rent, USDC_DECIMALS),
    deposit_raw: toRaw(form.deposit || "0", USDC_DECIMALS),
    start_date: form.start,
    end_date: form.end,
    payment_period: form.period,
    escalation_json: form.escalation.trim(),
    file_sha256: form.sha.trim().toLowerCase(),
    file_uri: form.uri.trim(),
    status: form.status,
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!canWrite) return;
    void run("save", async () => {
      try {
        if (editingId != null) {
          await api.updateLease(editingId, toBody());
          onNotify(t("ops.lease.updated", "Đã cập nhật hợp đồng"), "ok");
        } else {
          await api.createLease(assetId, toBody());
          onNotify(t("ops.lease.created", "Đã tạo hợp đồng thuê"), "ok");
        }
        setForm(emptyForm());
        setEditingId(null);
        await leases.reload();
      } catch (err) {
        onNotify(friendlyError(err), "err");
      }
    });
  };

  const startEdit = (row: LeaseItem) => {
    setEditingId(row.id);
    setForm(fromLease(row));
  };

  const cancelEdit = () => {
    setEditingId(null);
    setForm(emptyForm());
  };

  return (
    <div className="ds-stack">
      {canWrite && (
        <section className="ds-panel" aria-labelledby="lease-form-h">
          <div className="ds-panel-head">
            <h2 id="lease-form-h">
              {editingId != null
                ? t("ops.lease.editTitle", "Sửa hợp đồng thuê")
                : t("ops.lease.formTitle", "Thêm hợp đồng thuê")}
            </h2>
          </div>
          <form className="ds-panel-body ds-stack" onSubmit={submit}>
            <div className="grid gap-3 md:grid-cols-2">
              <label className="ds-field">
                <span>{t("ops.lease.tenant", "Bên thuê")}</span>
                <input className="ds-input" required value={form.tenant} onChange={(e) => set("tenant", e.target.value)} />
              </label>
              <label className="ds-field">
                <span>{t("ops.lease.taxCode", "Mã số thuế")}</span>
                <input className="ds-input" value={form.tax} onChange={(e) => set("tax", e.target.value)} />
              </label>
              <label className="ds-field">
                <span>{t("ops.lease.rentInput", "Giá thuê (mUSDC)")}</span>
                <input className="ds-input" required value={form.rent} onChange={(e) => set("rent", e.target.value)} />
              </label>
              <label className="ds-field">
                <span>{t("ops.lease.deposit", "Tiền cọc (mUSDC)")}</span>
                <input className="ds-input" value={form.deposit} onChange={(e) => set("deposit", e.target.value)} />
              </label>
              <label className="ds-field">
                <span>{t("ops.lease.start", "Bắt đầu")}</span>
                <input className="ds-input" type="date" required value={form.start} onChange={(e) => set("start", e.target.value)} />
              </label>
              <label className="ds-field">
                <span>{t("ops.lease.end", "Kết thúc")}</span>
                <input className="ds-input" type="date" required value={form.end} onChange={(e) => set("end", e.target.value)} />
              </label>
              <label className="ds-field">
                <span>{t("ops.lease.periodLabel", "Kỳ thanh toán")}</span>
                <select className="ds-input" value={form.period} onChange={(e) => set("period", e.target.value)}>
                  <option value="month">{periodLabel("month")}</option>
                  <option value="quarter">{periodLabel("quarter")}</option>
                </select>
              </label>
              <label className="ds-field">
                <span>{t("ops.lease.statusLabel", "Trạng thái")}</span>
                <select className="ds-input" value={form.status} onChange={(e) => set("status", e.target.value)}>
                  {LEASE_STATUSES.map((s) => (
                    <option key={s} value={s}>
                      {statusLabel(s)}
                    </option>
                  ))}
                </select>
              </label>
              <label className="ds-field md:col-span-2">
                <span>{t("ops.lease.escalation", "Điều khoản tăng giá (JSON)")}</span>
                <input className="ds-input" value={form.escalation} onChange={(e) => set("escalation", e.target.value)} placeholder='{"annual_pct":5}' />
              </label>
              <label className="ds-field">
                <span>{t("ops.lease.fileHash", "Hash tệp hợp đồng (sha256)")}</span>
                <input className="ds-input font-mono text-[13px]" required pattern="[0-9a-fA-F]{64}" value={form.sha} onChange={(e) => set("sha", e.target.value)} />
              </label>
              <label className="ds-field">
                <span>{t("ops.lease.fileUri", "URI tệp")}</span>
                <input
                  className="ds-input"
                  value={form.uri}
                  onChange={(e) => set("uri", e.target.value)}
                  placeholder={t("ops.uriPlaceholder", "https://… hoặc ipfs://…")}
                />
              </label>
            </div>
            <div className="flex flex-wrap gap-2">
              <button type="submit" className="ds-btn ds-btn-primary" disabled={!!busy}>
                {busy === "save"
                  ? t("common.saving", "Đang lưu…")
                  : editingId != null
                    ? t("ops.lease.saveEdit", "Lưu thay đổi")
                    : t("ops.lease.submit", "Lưu hợp đồng")}
              </button>
              {editingId != null && (
                <button type="button" className="ds-btn ds-btn-secondary" onClick={cancelEdit}>
                  {t("ops.lease.cancelEdit", "Hủy sửa")}
                </button>
              )}
            </div>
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
                <th className="r">{t("ops.lease.rentCol", "Giá thuê")}</th>
                <th>{t("ops.lease.term", "Thời hạn")}</th>
                <th>{t("ops.lease.docCol", "Chứng từ")}</th>
                <th>{t("ops.lease.statusLabel", "Trạng thái")}</th>
                {canWrite && <th />}
              </tr>
            </thead>
            <tbody>
              {leases.data.map((row) => {
                const href = safeDocHref(row.file_uri);
                return (
                  <tr key={row.id}>
                    <td>
                      <strong>{row.tenant_name}</strong>
                      {row.tenant_tax_code && <div className="ds-muted text-[12px]">{row.tenant_tax_code}</div>}
                    </td>
                    <td className="r tabular-nums">{usdc(row.rent_raw)}</td>
                    <td className="text-[13px]">
                      {row.start_date} → {row.end_date}
                      <div className="ds-muted">{periodLabel(row.payment_period)}</div>
                    </td>
                    <td>
                      <span className="ds-hash" title={row.file_sha256}>
                        {shortHash(row.file_sha256)}
                      </span>
                      {href && (
                        <a className="ds-link ml-2 text-[12px]" href={href} target="_blank" rel="noreferrer">
                          {t("ops.viewDoc", "Xem")}
                        </a>
                      )}
                    </td>
                    <td>
                      <Tag tone={row.status === "active" ? "good" : "neutral"}>{statusLabel(row.status)}</Tag>
                    </td>
                    {canWrite && (
                      <td className="r whitespace-nowrap">
                        <button type="button" className="ds-btn ds-btn-secondary ds-btn-sm" disabled={!!busy} onClick={() => startEdit(row)}>
                          {t("ops.lease.edit", "Sửa")}
                        </button>
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
