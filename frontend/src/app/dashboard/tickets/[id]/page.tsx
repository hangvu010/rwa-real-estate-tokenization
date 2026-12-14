"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { FormEvent, useMemo, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Button, Tag } from "@/components/ds/primitives";
import type { Tone } from "@/components/ds/states";
import { PageHead } from "@/components/ds/workflow";
import { useLanguage } from "@/context/LanguageContext";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { friendlyError, isoTime, shortAddr } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

const STAFF_TRANSITIONS: Record<string, string[]> = {
  new: ["in_progress"],
  in_progress: ["waiting_other", "resolved", "escalated"],
  waiting_other: ["in_progress"],
};

function stateTone(state: string): Tone {
  if (state === "new") return "review";
  if (state === "in_progress") return "action";
  if (state === "waiting_other") return "legal";
  if (state === "resolved") return "good";
  if (state === "escalated") return "bad";
  return "neutral";
}

function TicketDetailView() {
  const { t } = useLanguage();
  const { user } = useAuth();
  const { fail, notify } = useShell();
  const { busy, run } = useBusy();
  const params = useParams();
  const id = Number(params.id);
  const role = user?.role_label ?? "investor";
  const isStaff = role === "compliance" || role === "admin" || role === "auditor";
  const canWrite = role === "compliance" || role === "admin";
  const isInvestor = role === "investor";

  const [actionErr, setActionErr] = useState("");
  const [replyErr, setReplyErr] = useState("");
  const [loadErr, setLoadErr] = useState("");
  const [toState, setToState] = useState("");
  const [reason, setReason] = useState("");
  const [internal, setInternal] = useState(false);

  const validId = Number.isFinite(id) && id > 0;

  const detailQ = useData(
    async () => {
      if (!validId) throw new Error("invalid_id");
      setLoadErr("");
      return api.ticket(id);
    },
    (e) => {
      setLoadErr(friendlyError(e));
      if (String(e) !== "Error: invalid_id") fail(e);
    },
    validId ? id : 0,
  );
  const ticket = detailQ.data;

  const nextStates = useMemo(() => {
    if (!ticket) return [];
    return STAFF_TRANSITIONS[ticket.state] ?? [];
  }, [ticket]);

  async function onReply(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!ticket) return;
    setReplyErr("");
    const form = e.currentTarget;
    const fd = new FormData(form);
    const body = String(fd.get("body") || "").trim();
    if (!body) return;
    try {
      await run("reply", async () => {
        await api.postTicketMessage(ticket.id, {
          body,
          internal: canWrite ? internal : false,
        });
        notify(t("ticket.sent", "Đã gửi tin nhắn"));
        form.reset();
        setInternal(false);
        await detailQ.reload();
      });
    } catch (ex) {
      setReplyErr(friendlyError(ex));
    }
  }

  async function onTransition(e: FormEvent) {
    e.preventDefault();
    if (!ticket || !toState) return;
    setActionErr("");
    if ((toState === "resolved" || toState === "escalated") && !reason.trim()) {
      setActionErr(t("ticket.needReason", "Cần ghi lý do"));
      return;
    }
    try {
      await run("transition", async () => {
        await api.transitionTicket(ticket.id, { to: toState, reason: reason.trim() });
        notify(t("ticket.transitioned", "Đã cập nhật trạng thái"));
        setReason("");
        setToState("");
        await detailQ.reload();
      });
    } catch (ex) {
      setActionErr(friendlyError(ex));
    }
  }

  async function onAssign() {
    if (!ticket || !user?.id) return;
    setActionErr("");
    try {
      await run("assign", async () => {
        await api.assignTicket(ticket.id, user.id);
        notify(t("ticket.assigned", "Đã gán người xử lý"));
        await detailQ.reload();
      });
    } catch (ex) {
      setActionErr(friendlyError(ex));
    }
  }

  async function onReopen() {
    if (!ticket) return;
    setActionErr("");
    try {
      await run("reopen", async () => {
        await api.reopenTicket(ticket.id);
        notify(t("ticket.reopened", "Đã mở lại phiếu"));
        await detailQ.reload();
      });
    } catch (ex) {
      setActionErr(friendlyError(ex));
    }
  }

  if (!validId) {
    return <p className="ds-error">{t("ticket.invalidId", "Mã phiếu không hợp lệ")}</p>;
  }
  if (loadErr) {
    return <p className="ds-error">{loadErr || t("ticket.notFound", "Không tìm thấy phiếu khiếu nại")}</p>;
  }
  if (!ticket) {
    return <p className="ds-empty">{t("common.loading", "Đang tải…")}</p>;
  }

  return (
    <>
      <PageHead
        title={ticket.public_code}
        sub={ticket.subject}
        crumbs={
          <Link href="/dashboard/tickets">{t("ticket.title", "Khiếu nại")}</Link>
        }
        tags={
          <>
            <Tag tone={stateTone(ticket.state)}>{t(`ticket.state.${ticket.state}`, ticket.state)}</Tag>
            {ticket.overdue && <Tag tone="bad">{t("ticket.overdue", "Quá hạn")}</Tag>}
            <Tag tone="neutral">{t(`ticket.cat.${ticket.category}`, ticket.category)}</Tag>
          </>
        }
      />

      <section className="ds-panel" style={{ marginBottom: 16 }}>
        <dl className="ds-stack" style={{ gap: 8, margin: 0 }}>
          <div>
            <dt className="ds-muted">{t("ticket.body", "Nội dung")}</dt>
            <dd style={{ whiteSpace: "pre-wrap" }}>{ticket.body}</dd>
          </div>
          <div className="ds-row" style={{ gap: 24, flexWrap: "wrap" }}>
            <div>
              <dt className="ds-muted">{t("ticket.slaDue", "Hạn phản hồi")}</dt>
              <dd className="num">{isoTime(ticket.sla_due_at)}</dd>
            </div>
            <div>
              <dt className="ds-muted">{t("ticket.firstResponse", "Phản hồi lần đầu")}</dt>
              <dd className="num">{isoTime(ticket.first_response_at) || "—"}</dd>
            </div>
            {ticket.assignee_id != null && (
              <div>
                <dt className="ds-muted">{t("ticket.assignee", "Người xử lý")}</dt>
                <dd className="num">#{ticket.assignee_id}</dd>
              </div>
            )}
          </div>
        </dl>
      </section>

      {canWrite && (
        <section className="ds-panel" style={{ marginBottom: 16 }}>
          <div className="ds-row" style={{ gap: 12, flexWrap: "wrap", alignItems: "end" }}>
            <Button variant="secondary" disabled={!!busy} onClick={() => void onAssign()}>
              {t("ticket.assign", "Gán cho tôi")}
            </Button>
            {nextStates.length > 0 && (
              <form onSubmit={onTransition} className="ds-row" style={{ gap: 8, flexWrap: "wrap", alignItems: "end" }}>
                <label className="ds-field">
                  <span>{t("ticket.transition", "Chuyển trạng thái")}</span>
                  <select
                    className="ds-input"
                    value={toState}
                    onChange={(e) => setToState(e.target.value)}
                    required
                  >
                    <option value="">—</option>
                    {nextStates.map((s) => (
                      <option key={s} value={s}>
                        {t(`ticket.state.${s}`, s)}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="ds-field">
                  <span>{t("ticket.reason", "Lý do")}</span>
                  <input
                    className="ds-input"
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    placeholder={
                      toState === "resolved" || toState === "escalated"
                        ? t("ticket.needReason", "Cần ghi lý do")
                        : ""
                    }
                  />
                </label>
                <Button type="submit" variant="primary" disabled={!!busy || !toState}>
                  {t("ticket.applyTransition", "Áp dụng")}
                </Button>
              </form>
            )}
          </div>
          {actionErr && <p className="ds-error" style={{ marginTop: 12 }}>{actionErr}</p>}
        </section>
      )}

      {isInvestor && ticket.state === "resolved" && (
        <section className="ds-panel" style={{ marginBottom: 16 }}>
          <Button variant="secondary" disabled={!!busy} onClick={() => void onReopen()}>
            {t("ticket.reopen", "Mở lại phiếu")}
          </Button>
          {actionErr && <p className="ds-error" style={{ marginTop: 12 }}>{actionErr}</p>}
        </section>
      )}

      <section className="ds-panel" style={{ marginBottom: 16 }}>
        <h2 style={{ marginTop: 0 }}>{t("ticket.thread", "Luồng trao đổi")}</h2>
        <div className="ds-stack" style={{ gap: 12 }}>
          {(ticket.messages ?? []).length === 0 ? (
            <p className="ds-muted">{t("ticket.threadEmpty", "Chưa có tin nhắn trao đổi.")}</p>
          ) : (
            (ticket.messages ?? []).map((m) => (
              <article
                key={m.id}
                style={{
                  borderLeft: m.internal ? "3px solid var(--ds-line)" : "3px solid var(--ds-jade)",
                  paddingLeft: 12,
                }}
              >
                <div className="ds-row" style={{ gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                  <span className="num ds-muted">#{m.author_id}</span>
                  <span className="num ds-muted">{isoTime(m.created_at)}</span>
                  {m.internal && <Tag tone="legal">{t("ticket.internalTag", "Nội bộ")}</Tag>}
                </div>
                <p style={{ whiteSpace: "pre-wrap", marginBottom: 4 }}>{m.body}</p>
                {m.attachment_sha256 ? (
                  <p className="ds-muted num" style={{ margin: 0 }}>
                    sha256 {shortAddr(`0x${m.attachment_sha256}`)}
                    {m.attachment_uri ? ` · ${m.attachment_uri}` : ""}
                  </p>
                ) : null}
              </article>
            ))
          )}
        </div>
      </section>

      {(isInvestor || canWrite) && (
        <section className="ds-panel">
          <h2 style={{ marginTop: 0 }}>{t("ticket.reply", "Trả lời")}</h2>
          <form onSubmit={onReply} className="ds-stack" style={{ gap: 12 }}>
            <label className="ds-field">
              <span>{t("ticket.body", "Nội dung")}</span>
              <textarea className="ds-input" name="body" rows={3} required />
            </label>
            {canWrite && (
              <label className="ds-row" style={{ gap: 8, alignItems: "center" }}>
                <input
                  type="checkbox"
                  checked={internal}
                  onChange={(e) => setInternal(e.target.checked)}
                />
                <span>{t("ticket.internalNote", "Ghi chú nội bộ")}</span>
              </label>
            )}
            {replyErr && <p className="ds-error">{replyErr}</p>}
            <Button type="submit" variant="primary" disabled={!!busy}>
              {t("ticket.send", "Gửi")}
            </Button>
          </form>
        </section>
      )}

      {isStaff && !canWrite && actionErr && <p className="ds-error">{actionErr}</p>}
    </>
  );
}

export default function TicketDetailPage() {
  return (
    <AppShell allow={["investor", "compliance", "admin", "auditor"]}>
      <TicketDetailView />
    </AppShell>
  );
}
