"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";
import { Tag } from "@/components/ds/primitives";
import { useLanguage } from "@/context/LanguageContext";
import { api, type IncidentItem } from "@/lib/api";
import { friendlyError, toRaw, usdc, USDC_DECIMALS } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { shortHash } from "./safeHref";

const INCIDENT_STATUSES = ["open", "in_progress", "resolved"] as const;

function parsePhotos(json: string): string[] {
  try {
    const v = JSON.parse(json || "[]");
    return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];
  } catch {
    return [];
  }
}

export function IncidentsTab({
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
  const incidents = useData(() => api.listIncidents(assetId), onFail, assetId);
  const { busy, run } = useBusy();

  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [photos, setPhotos] = useState("");
  const [quote, setQuote] = useState("0");
  const [status, setStatus] = useState("open");

  const statusLabel = (s: string) => t(`ops.incident.status.${s}`, s);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!canWrite) return;
    void run("create", async () => {
      try {
        const hashes = photos
          .split(/[\s,]+/)
          .map((s) => s.trim().toLowerCase())
          .filter(Boolean);
        await api.createIncident(assetId, {
          title: title.trim(),
          description: description.trim(),
          photo_sha256_json: JSON.stringify(hashes),
          quote_raw: toRaw(quote || "0", USDC_DECIMALS),
          status,
        });
        onNotify(t("ops.incident.created", "Đã tạo sự cố"), "ok");
        setTitle("");
        setDescription("");
        setPhotos("");
        setQuote("0");
        await incidents.reload();
      } catch (err) {
        onNotify(friendlyError(err), "err");
      }
    });
  };

  const setStatusOf = (row: IncidentItem, next: string) => {
    if (!canWrite) return;
    void run(`st-${row.id}`, async () => {
      try {
        await api.updateIncident(row.id, { status: next });
        onNotify(t("ops.incident.updated", "Đã cập nhật sự cố"), "ok");
        await incidents.reload();
      } catch (err) {
        onNotify(friendlyError(err), "err");
      }
    });
  };

  return (
    <div className="ds-stack">
      {canWrite && (
        <section className="ds-panel" aria-labelledby="inc-form-h">
          <div className="ds-panel-head">
            <h2 id="inc-form-h">{t("ops.incident.formTitle", "Báo sự cố / bảo trì")}</h2>
          </div>
          <form className="ds-panel-body ds-stack" onSubmit={submit}>
            <div className="grid gap-3 md:grid-cols-2">
              <label className="ds-field md:col-span-2">
                <span>{t("ops.incident.titleField", "Tiêu đề")}</span>
                <input className="ds-input" required value={title} onChange={(e) => setTitle(e.target.value)} />
              </label>
              <label className="ds-field md:col-span-2">
                <span>{t("ops.incident.description", "Mô tả")}</span>
                <textarea className="ds-input min-h-[80px]" value={description} onChange={(e) => setDescription(e.target.value)} />
              </label>
              <label className="ds-field">
                <span>{t("ops.incident.photos", "Hash ảnh (sha256, cách nhau bởi dấu phẩy)")}</span>
                <input className="ds-input font-mono text-[13px]" value={photos} onChange={(e) => setPhotos(e.target.value)} />
              </label>
              <label className="ds-field">
                <span>{t("ops.incident.quote", "Báo giá (mUSDC)")}</span>
                <input className="ds-input" value={quote} onChange={(e) => setQuote(e.target.value)} />
              </label>
              <label className="ds-field">
                <span>{t("ops.incident.statusLabel", "Trạng thái")}</span>
                <select className="ds-input" value={status} onChange={(e) => setStatus(e.target.value)}>
                  {INCIDENT_STATUSES.map((s) => (
                    <option key={s} value={s}>
                      {statusLabel(s)}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <button type="submit" className="ds-btn ds-btn-primary" disabled={!!busy}>
              {busy === "create" ? t("common.saving", "Đang lưu…") : t("ops.incident.submit", "Lưu sự cố")}
            </button>
          </form>
        </section>
      )}

      <section className="ds-panel" aria-labelledby="inc-list-h">
        <div className="ds-panel-head">
          <h2 id="inc-list-h">{t("ops.incident.listTitle", "Sự cố và bảo trì")}</h2>
        </div>
        {!incidents.data ? (
          <p className="ds-empty">{t("common.loading", "Đang tải…")}</p>
        ) : incidents.data.length === 0 ? (
          <p className="ds-empty">{t("ops.incident.empty", "Chưa có sự cố nào.")}</p>
        ) : (
          <table className="ds-table">
            <thead>
              <tr>
                <th>{t("ops.incident.titleField", "Tiêu đề")}</th>
                <th>{t("ops.incident.photosCol", "Ảnh (hash)")}</th>
                <th className="r">{t("ops.incident.quoteCol", "Báo giá")}</th>
                <th>{t("ops.incident.statusLabel", "Trạng thái")}</th>
                <th>{t("ops.incident.proposal", "Đề xuất biểu quyết")}</th>
                {canWrite && <th />}
              </tr>
            </thead>
            <tbody>
              {incidents.data.map((row) => {
                const hashes = parsePhotos(row.photo_sha256_json);
                return (
                  <tr key={row.id}>
                    <td>
                      <strong>{row.title}</strong>
                      {row.description && <div className="ds-muted text-[13px]">{row.description}</div>}
                    </td>
                    <td className="text-[12px]">
                      {hashes.length === 0 ? (
                        <span className="ds-muted">—</span>
                      ) : (
                        hashes.map((h, idx) => (
                          <div key={`${h}-${idx}`} className="ds-hash" title={h}>
                            {shortHash(h)}
                          </div>
                        ))
                      )}
                    </td>
                    <td className="r tabular-nums">{usdc(row.quote_raw)}</td>
                    <td>
                      <Tag tone={row.status === "resolved" ? "good" : row.status === "open" ? "neutral" : "action"}>
                        {statusLabel(row.status)}
                      </Tag>
                    </td>
                    <td>
                      <Link className="ds-link text-[13px]" href={row.proposal_placeholder}>
                        {t("ops.incident.toProposal", "Chuyển thành đề xuất (P2-07)")}
                      </Link>
                    </td>
                    {canWrite && (
                      <td className="r whitespace-nowrap space-x-1">
                        {row.status === "open" && (
                          <button
                            type="button"
                            className="ds-btn ds-btn-secondary ds-btn-sm"
                            disabled={!!busy}
                            onClick={() => setStatusOf(row, "in_progress")}
                          >
                            {statusLabel("in_progress")}
                          </button>
                        )}
                        {row.status !== "resolved" && (
                          <button
                            type="button"
                            className="ds-btn ds-btn-secondary ds-btn-sm"
                            disabled={!!busy}
                            onClick={() => setStatusOf(row, "resolved")}
                          >
                            {statusLabel("resolved")}
                          </button>
                        )}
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
