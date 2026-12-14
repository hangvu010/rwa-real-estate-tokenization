"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useMemo, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Button, Tag } from "@/components/ds/primitives";
import type { Tone } from "@/components/ds/states";
import { PageHead } from "@/components/ds/workflow";
import { useLanguage } from "@/context/LanguageContext";
import { api, type TicketItem } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { friendlyError, isoTime } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

const CATEGORIES = ["transaction", "dividend", "kyc", "disclosure", "governance", "other"] as const;
const STATES = ["new", "in_progress", "waiting_other", "resolved", "escalated"] as const;

async function sha256Hex(file: File): Promise<string> {
  if (!globalThis.crypto?.subtle) {
    throw new Error("crypto.subtle unavailable");
  }
  const buf = await file.arrayBuffer();
  const digest = await crypto.subtle.digest("SHA-256", buf);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

function stateTone(state: string): Tone {
  if (state === "new") return "review";
  if (state === "in_progress") return "action";
  if (state === "waiting_other") return "legal";
  if (state === "resolved") return "good";
  if (state === "escalated") return "bad";
  return "neutral";
}

function TicketsWorkspace() {
  const { t } = useLanguage();
  const { user } = useAuth();
  const router = useRouter();
  const { fail, notify } = useShell();
  const { busy, run } = useBusy();
  const role = user?.role_label ?? "investor";
  const isStaff = role === "compliance" || role === "admin" || role === "auditor";

  const [stateFilter, setStateFilter] = useState("");
  const [overdueOnly, setOverdueOnly] = useState(false);
  const [err, setErr] = useState("");

  const assetsQ = useData(
    () => (isStaff ? Promise.resolve([]) : api.listAssets()),
    fail,
    `${role}|assets`,
  );
  const assets = useMemo(
    () => (assetsQ.data ?? []).map((a) => ({ id: a.id, title: a.title || a.symbol || `#${a.id}` })),
    [assetsQ.data],
  );

  const listQ = useData(
    () =>
      isStaff
        ? api.ticketQueue({
            state: stateFilter || undefined,
            overdue: overdueOnly ? true : undefined,
          })
        : api.myTickets(),
    fail,
    `${role}|${stateFilter}|${overdueOnly}`,
  );
  const rows = listQ.data ?? [];

  async function onCreate(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setErr("");
    const form = e.currentTarget;
    const fd = new FormData(form);
    const category = String(fd.get("category") || "");
    const subject = String(fd.get("subject") || "").trim();
    const body = String(fd.get("body") || "").trim();
    const priority = String(fd.get("priority") || "normal");
    const assetRaw = String(fd.get("asset_id") || "");
    const asset_id = assetRaw ? Number(assetRaw) : null;
    let attachment_sha256 = String(fd.get("attachment_sha256") || "")
      .trim()
      .toLowerCase()
      .replace(/^0x/, "");
    const attachment_uri = String(fd.get("attachment_uri") || "").trim();
    const file = (fd.get("file") as File | null) ?? null;

    if (!subject || !body) {
      setErr(t("ticket.needFields", "Cần tiêu đề và nội dung"));
      return;
    }

    try {
      if (file && file.size > 0) {
        attachment_sha256 = await sha256Hex(file);
      }
      await run("create", async () => {
        const created = await api.createTicket({
          category,
          subject,
          body,
          priority,
          asset_id: asset_id && Number.isFinite(asset_id) ? asset_id : null,
          attachment_sha256: attachment_sha256 || undefined,
          attachment_uri: attachment_uri || undefined,
        });
        notify(t("ticket.created", "Đã gửi phiếu khiếu nại"));
        form.reset();
        await listQ.reload();
        router.push(`/dashboard/tickets/${created.id}`);
      });
    } catch (ex) {
      const msg = friendlyError(ex);
      setErr(
        msg.includes("crypto") || msg.includes("hash")
          ? t("ticket.hashError", "Không tính được SHA-256 của tệp")
          : msg,
      );
    }
  }

  return (
    <>
      <PageHead
        title={t("ticket.title", "Khiếu nại")}
        sub={
          isStaff
            ? t("ticket.subtitle.queue", "Hàng đợi khiếu nại, lọc trạng thái / quá hạn SLA và xử lý phiếu.")
            : t(
                "ticket.subtitle.investor",
                "Gửi phiếu khiếu nại, theo dõi SLA phản hồi và trao đổi với Compliance.",
              )
        }
      />

      {isStaff && (
        <div className="ds-panel" style={{ marginBottom: 16 }}>
          <div className="ds-row" style={{ gap: 12, flexWrap: "wrap", alignItems: "end" }}>
            <label className="ds-field">
              <span>{t("ticket.filter.state", "Lọc trạng thái")}</span>
              <select
                className="ds-input"
                value={stateFilter}
                onChange={(e) => setStateFilter(e.target.value)}
              >
                <option value="">{t("ticket.filter.all", "Tất cả")}</option>
                {STATES.map((s) => (
                  <option key={s} value={s}>
                    {t(`ticket.state.${s}`, s)}
                  </option>
                ))}
              </select>
            </label>
            <label className="ds-row" style={{ gap: 8, alignItems: "center" }}>
              <input
                type="checkbox"
                checked={overdueOnly}
                onChange={(e) => setOverdueOnly(e.target.checked)}
              />
              <span>{t("ticket.filter.overdueOnly", "Chỉ quá hạn")}</span>
            </label>
          </div>
        </div>
      )}

      {!isStaff && (
        <section className="ds-panel" style={{ marginBottom: 16 }}>
          <h2 style={{ marginTop: 0 }}>{t("ticket.create", "Gửi khiếu nại")}</h2>
          <form onSubmit={onCreate} className="ds-stack" style={{ gap: 12 }}>
            <label className="ds-field">
              <span>{t("ticket.category", "Loại")}</span>
              <select className="ds-input" name="category" defaultValue="transaction" required>
                {CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {t(`ticket.cat.${c}`, c)}
                  </option>
                ))}
              </select>
            </label>
            <label className="ds-field">
              <span>{t("ticket.asset", "Tài sản (tuỳ chọn)")}</span>
              <select className="ds-input" name="asset_id" defaultValue="">
                <option value="">{t("ticket.assetNone", "— không chọn —")}</option>
                {assets.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.title}
                  </option>
                ))}
              </select>
            </label>
            <label className="ds-field">
              <span>{t("ticket.priority", "Ưu tiên")}</span>
              <select className="ds-input" name="priority" defaultValue="normal">
                <option value="low">{t("ticket.priority.low", "Thấp")}</option>
                <option value="normal">{t("ticket.priority.normal", "Thường")}</option>
                <option value="high">{t("ticket.priority.high", "Cao")}</option>
              </select>
            </label>
            <label className="ds-field">
              <span>{t("ticket.subject", "Tiêu đề")}</span>
              <input className="ds-input" name="subject" required maxLength={256} />
            </label>
            <label className="ds-field">
              <span>{t("ticket.body", "Nội dung")}</span>
              <textarea className="ds-input" name="body" rows={4} required />
            </label>
            <label className="ds-field">
              <span>{t("ticket.attachment", "Chứng cứ (tệp)")}</span>
              <input className="ds-input" name="file" type="file" />
            </label>
            <label className="ds-field">
              <span>{t("ticket.sha", "SHA-256 (nếu không tải tệp)")}</span>
              <input
                className="ds-input num"
                name="attachment_sha256"
                placeholder={t("ticket.shaPlaceholder", "64 ký tự hex")}
              />
            </label>
            <label className="ds-field">
              <span>{t("ticket.uri", "URI / CID")}</span>
              <input className="ds-input" name="attachment_uri" maxLength={512} />
            </label>
            {err && <p className="ds-error">{err}</p>}
            <Button type="submit" variant="primary" disabled={!!busy}>
              {t("ticket.submit", "Gửi phiếu")}
            </Button>
          </form>
        </section>
      )}

      <section className="ds-panel">
        <h2 style={{ marginTop: 0 }}>
          {isStaff ? t("ticket.queue", "Hàng đợi") : t("ticket.list", "Phiếu của tôi")}
        </h2>
        {rows.length === 0 ? (
          <p className="ds-empty">{t("ticket.empty", "Chưa có phiếu khiếu nại.")}</p>
        ) : (
          <div className="ds-table-wrap">
            <table className="ds-table">
              <thead>
                <tr>
                  <th>{t("ticket.col.code", "Mã")}</th>
                  <th>{t("ticket.col.category", "Loại")}</th>
                  <th>{t("ticket.col.subject", "Tiêu đề")}</th>
                  <th>{t("ticket.col.state", "Trạng thái")}</th>
                  <th>{t("ticket.col.sla", "SLA")}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row: TicketItem) => (
                  <tr key={row.id}>
                    <td>
                      <Link href={`/dashboard/tickets/${row.id}`} className="num">
                        {row.public_code}
                      </Link>
                    </td>
                    <td>{t(`ticket.cat.${row.category}`, row.category)}</td>
                    <td>{row.subject}</td>
                    <td>
                      <Tag tone={stateTone(row.state)}>{t(`ticket.state.${row.state}`, row.state)}</Tag>
                      {row.overdue && (
                        <>
                          {" "}
                          <Tag tone="bad">{t("ticket.overdue", "Quá hạn")}</Tag>
                        </>
                      )}
                    </td>
                    <td className="num">{isoTime(row.sla_due_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}

export default function TicketsPage() {
  return (
    <AppShell allow={["investor", "compliance", "admin", "auditor"]}>
      <TicketsWorkspace />
    </AppShell>
  );
}
