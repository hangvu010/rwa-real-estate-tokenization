"use client";

import Link from "next/link";
import { useLanguage } from "@/context/LanguageContext";
import { governanceApi, type GovernanceMotion, type MotionStage } from "@/lib/api";
import { duration, friendlyError } from "@/lib/format";
import { useData } from "@/lib/useData";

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

function countdown(m: GovernanceMotion): string | null {
  if (m.stage === "awaiting_second" && m.second_seconds_left != null) {
    return duration(m.second_seconds_left);
  }
  if (m.stage === "discussion" && m.discussion_seconds_left != null) {
    return duration(m.discussion_seconds_left);
  }
  return null;
}

export function MotionsList({ refreshKey }: { refreshKey: number }) {
  const { t, lang } = useLanguage();
  const list = useData(() => governanceApi.motions(), (err) => console.warn(friendlyError(err)), refreshKey);
  const rows = list.data;

  return (
    <section className="ds-panel">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-[var(--ink)]">
          {t("gov.motion.listTitle", "Đề xuất nghiệp vụ theo mẫu")}
        </h2>
        <button type="button" className="ds-btn ds-btn-secondary ds-btn-sm" onClick={() => void list.reload()}>
          {t("common.reload", "Tải lại")}
        </button>
      </div>
      {!rows ? (
        <p className="text-sm text-[var(--muted)]">{t("common.loading", "Đang tải…")}</p>
      ) : rows.length === 0 ? (
        <p className="text-sm text-[var(--muted)]">{t("gov.motion.listEmpty", "Chưa có đề xuất theo mẫu.")}</p>
      ) : (
        <ul className="divide-y divide-[var(--ds-line)]">
          {rows.map((m) => {
            const left = countdown(m);
            const threshold = lang === "en" ? m.threshold.label_en : m.threshold.label_vi;
            return (
              <li key={m.id} className="flex flex-wrap items-start justify-between gap-2 py-3">
                <div className="min-w-0">
                  <div className="text-xs text-[var(--muted)] mono">
                    {m.symbol} · #{m.id} · {m.template}
                  </div>
                  <Link className="ds-link text-sm font-semibold" href={`/dashboard/governance/motions/${m.id}`}>
                    {m.title}
                  </Link>
                  <div className="mt-0.5 text-xs text-[var(--muted)]">
                    {t(STAGE_KEYS[m.stage], m.stage)}
                    {left ? ` · ${left}` : ""}
                    {` · ${threshold}`}
                  </div>
                </div>
                <Link className="ds-btn ds-btn-secondary ds-btn-sm shrink-0" href={`/dashboard/governance/motions/${m.id}`}>
                  {t("gov.motion.open", "Xem")}
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
