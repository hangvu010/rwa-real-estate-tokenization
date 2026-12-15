"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";
import { useShell } from "@/components/AppShell";
import { SaleAppraisalNotice } from "@/components/governance/SaleAppraisalNotice";
import { useLanguage } from "@/context/LanguageContext";
import { governanceApi, type GovernanceMotion, type MotionStage } from "@/lib/api";
import { duration, friendlyError, shortAddr, tokens } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

const STAGE_ORDER: MotionStage[] = [
  "draft",
  "awaiting_second",
  "discussion",
  "voting",
  "passed",
  "queued",
  "executed",
];

const STAGE_KEYS: Record<MotionStage, string> = {
  draft: "gov.motion.stage.draft",
  awaiting_second: "gov.motion.stage.second",
  discussion: "gov.motion.stage.discussion",
  voting: "gov.motion.stage.voting",
  passed: "gov.motion.stage.passed",
  rejected: "gov.motion.stage.rejected",
  queued: "gov.motion.stage.queued",
  executed: "gov.motion.stage.executed",
  expired: "gov.motion.stage.expired",
};

function stageIndex(stage: MotionStage): number {
  if (stage === "rejected" || stage === "expired") return -1;
  return STAGE_ORDER.indexOf(stage);
}

export function MotionDetail({ motionId }: { motionId: number }) {
  const { t, lang } = useLanguage();
  const { notify, fail, config } = useShell();
  const labMode = config?.lab_mode === true;
  const motion = useData(() => governanceApi.motion(motionId), fail);
  const comments = useData(() => governanceApi.motionComments(motionId), fail);
  const { busy, run } = useBusy();
  const [comment, setComment] = useState("");

  const m = motion.data;

  const act = (key: string, fn: () => Promise<GovernanceMotion>, ok: string) =>
    void run(key, async () => {
      try {
        await fn();
        notify(ok, "ok");
        await motion.reload();
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });

  const sendComment = (e: FormEvent) => {
    e.preventDefault();
    if (!comment.trim()) return;
    void run("comment", async () => {
      try {
        await governanceApi.addMotionComment(motionId, comment.trim());
        setComment("");
        notify(t("gov.motion.commentOk", "Đã gửi bình luận"), "ok");
        await comments.reload();
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });
  };

  if (!m) {
    return <p className="ds-muted text-sm">{t("common.loading", "Đang tải…")}</p>;
  }

  const idx = stageIndex(m.stage);
  const thresholdLabel = lang === "en" ? m.threshold.label_en : m.threshold.label_vi;
  const canComment = !["draft", "expired"].includes(m.stage);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-xs text-[var(--muted)] mono">
            {m.symbol} · #{m.id} · {m.template}
          </p>
          <h1 className="text-xl font-semibold text-[var(--ink)]">{m.title}</h1>
          <p className="mt-1 text-sm text-[var(--muted)]">
            {m.proposer_name ?? shortAddr(m.proposer)} · {t(STAGE_KEYS[m.stage], m.stage)}
          </p>
        </div>
        <Link className="ds-link text-sm" href="/dashboard/governance">
          {t("gov.motion.back", "← Quản trị")}
        </Link>
      </div>

      <ol className="flex flex-wrap gap-1.5" aria-label={t("gov.motion.stageBar", "Thanh giai đoạn")}>
        {STAGE_ORDER.map((s, i) => {
          const done = idx >= 0 && i <= idx;
          const current = m.stage === s;
          return (
            <li
              key={s}
              className={`rounded-full border px-2.5 py-1 text-[11px] ${
                current
                  ? "border-[var(--ds-jade)] bg-[var(--ds-surface)] font-semibold"
                  : done
                    ? "border-[var(--ds-line)] text-[var(--ink)]"
                    : "border-[var(--ds-line)] text-[var(--muted)]"
              }`}
            >
              {t(STAGE_KEYS[s])}
            </li>
          );
        })}
        {(m.stage === "rejected" || m.stage === "expired") && (
          <li className="rounded-full border border-[var(--danger)] px-2.5 py-1 text-[11px] text-[var(--danger)]">
            {t(STAGE_KEYS[m.stage])}
          </li>
        )}
      </ol>

      {m.stage === "awaiting_second" && m.second_seconds_left != null && (
        <p className="text-sm text-[var(--muted)]">
          {t("gov.motion.secondCountdown", "Còn thời gian ủng hộ")}:{" "}
          <strong className="tabular-nums text-[var(--ink)]">{duration(m.second_seconds_left)}</strong>
        </p>
      )}
      {m.stage === "discussion" && m.discussion_seconds_left != null && (
        <p className="text-sm text-[var(--muted)]">
          {t("gov.motion.discussionCountdown", "Còn thời gian thảo luận")}:{" "}
          <strong className="tabular-nums text-[var(--ink)]">{duration(m.discussion_seconds_left)}</strong>
        </p>
      )}
      {labMode &&
        ((m.stage === "discussion" && (m.discussion_seconds_left ?? 0) > 0) ||
          (m.stage === "awaiting_second" && (m.second_seconds_left ?? 0) > 0)) && (
          <div>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              disabled={!!busy}
              onClick={() => {
                const left =
                  m.stage === "discussion" ? (m.discussion_seconds_left ?? 0) : (m.second_seconds_left ?? 0);
                act(
                  "skip-wait",
                  async () => {
                    await governanceApi.advance(1, left + 60);
                    return governanceApi.motion(motionId);
                  },
                  t("gov.motion.skipWaitOk", "Đã tua hết thời gian chờ (lab)"),
                );
              }}
            >
              {busy === "skip-wait"
                ? "…"
                : m.stage === "discussion"
                  ? t("gov.motion.skipDiscussion", "Bỏ qua thời gian thảo luận (lab)")
                  : t("gov.motion.skipSecond", "Bỏ qua thời gian ủng hộ (lab)")}
            </button>
          </div>
        )}

      {m.template === "sell_asset" && !["executed", "rejected", "expired"].includes(m.stage) && (
        <SaleAppraisalNotice appraisal={m.sale_appraisal} assetId={m.asset_id} />
      )}
      {m.template === "confirm_sale" &&
        m.property_status &&
        m.property_status !== "ForSale" &&
        m.property_status !== "Sold" &&
        !["executed", "rejected", "expired"].includes(m.stage) && (
          <p role="alert" className="rounded-md border border-[var(--warn)] bg-[var(--warn-soft)] px-3 py-2 text-xs">
            {t(
              "gov.motion.confirmSaleNeedsForSale",
              "Chỉ xác nhận đã bán khi tài sản đang ở trạng thái Đang rao bán. Hãy thông qua và thực thi đề xuất Bán tài sản trước.",
            )}
          </p>
        )}
      {m.template === "sell_asset" && m.stage === "executed" && m.property_status === "ForSale" && (
        <p className="rounded-md bg-[var(--ds-surface)] px-3 py-2 text-xs">
          {t(
            "gov.motion.nextConfirmSale",
            "Tài sản đang rao bán. Khi đã ký hợp đồng mua bán, tạo đề xuất “Xác nhận đã bán” để chuyển sang Đã bán và mở được thanh lý.",
          )}{" "}
          <Link
            className="ds-link underline"
            href={`/dashboard/governance/new?asset_id=${m.asset_id}&template=confirm_sale`}
          >
            {t("gov.motion.tpl.confirmSale", "Xác nhận đã bán (chuyển Đã bán)")}
          </Link>
        </p>
      )}

      <div className="ds-panel space-y-2 text-sm">
        {m.body && <p className="whitespace-pre-wrap">{m.body}</p>}
        <p>
          <span className="text-[var(--muted)]">{t("gov.motion.threshold", "Ngưỡng áp dụng")}: </span>
          <strong>{thresholdLabel}</strong>
        </p>
        {m.issuer_votes_excluded && (
          <p className="text-xs text-[var(--muted)]">
            {t(
              "gov.motion.coi",
              "Xung đột lợi ích: phiếu của ví Issuer không được tính trên đề xuất buyback này (ép on-chain).",
            )}
          </p>
        )}
        {m.on_chain && (
          <div className="text-xs text-[var(--muted)] tabular-nums">
            {t("gov.motion.tally", "Phiếu")}: {tokens(m.for_votes)} / {tokens(m.against_votes)} / {tokens(m.abstain_votes)}
          </div>
        )}
      </div>

      <div className="flex flex-wrap gap-2">
        {m.stage === "draft" && m.is_author && (
          <button
            type="button"
            className="ds-btn ds-btn-primary"
            disabled={!!busy}
            onClick={() =>
              act("submit", () => governanceApi.submitMotion(m.id), t("gov.motion.submitted", "Đã nộp đề xuất"))
            }
          >
            {busy === "submit" ? "…" : t("gov.motion.submit", "Nộp đề xuất")}
          </button>
        )}
        {m.can_second && (
          <button
            type="button"
            className="ds-btn ds-btn-primary"
            disabled={!!busy}
            onClick={() =>
              act("second", () => governanceApi.secondMotion(m.id), t("gov.motion.seconded", "Đã ủng hộ đề xuất"))
            }
          >
            {busy === "second" ? "…" : t("gov.motion.second", "Ủng hộ")}
          </button>
        )}
        {m.can_open_voting && (
          <button
            type="button"
            className="ds-btn ds-btn-primary"
            disabled={!!busy}
            onClick={() =>
              act(
                "open",
                () => governanceApi.openMotionVoting(m.id),
                t("gov.motion.opened", "Đã mở bỏ phiếu on-chain"),
              )
            }
          >
            {busy === "open" ? "…" : t("gov.motion.openVoting", "Mở bỏ phiếu")}
          </button>
        )}
        <button type="button" className="ds-btn ds-btn-secondary" disabled={!!busy} onClick={() => void motion.reload()}>
          {t("common.reload", "Tải lại")}
        </button>
      </div>

      {canComment && (
        <section className="ds-panel space-y-3">
          <h2 className="text-sm font-semibold">{t("gov.motion.comments", "Thảo luận công khai")}</h2>
          <ul className="space-y-2">
            {(comments.data ?? []).length === 0 ? (
              <li className="text-sm text-[var(--muted)]">{t("gov.motion.noComments", "Chưa có bình luận.")}</li>
            ) : (
              (comments.data ?? []).map((c) => (
                <li key={c.id} className="border-b border-[var(--ds-line)] pb-2 text-sm">
                  <div className="text-xs text-[var(--muted)]">
                    {c.author_name ?? `#${c.author_id}`}
                    {c.author_role ? ` · ${c.author_role}` : ""}
                  </div>
                  <p className="mt-0.5 whitespace-pre-wrap">{c.body}</p>
                </li>
              ))
            )}
          </ul>
          <form className="flex flex-col gap-2 sm:flex-row" onSubmit={sendComment}>
            <input
              className="ds-input flex-1"
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              placeholder={t("gov.motion.commentPh", "Viết bình luận…")}
              aria-label={t("gov.motion.comments", "Thảo luận công khai")}
            />
            <button type="submit" className="ds-btn ds-btn-secondary" disabled={!!busy || !comment.trim()}>
              {t("gov.motion.commentSend", "Gửi")}
            </button>
          </form>
        </section>
      )}
    </div>
  );
}
