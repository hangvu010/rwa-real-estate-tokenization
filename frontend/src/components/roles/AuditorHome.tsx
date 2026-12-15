"use client";

import Link from "next/link";
import { useShell } from "@/components/AppShell";
import { Tag } from "@/components/ds/primitives";
import { PageHead, n0 } from "@/components/ds/workflow";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { useLanguage } from "@/context/LanguageContext";
import { api } from "@/lib/api";
import { ROLE_LABEL, isoTime, shortAddr } from "@/lib/format";
import { useData } from "@/lib/useData";

export function AuditorHome() {
  const { notify, fail } = useShell();
  const { t } = useLanguage();
  const overview = useData(api.adminOverview, fail);
  const sync = useData(api.syncStatus, fail);
  const anchor = useData(api.auditAnchorStatus, fail);
  const logs = useData(() => api.auditLog(15), fail);

  const a = anchor.data;
  const s = sync.data;
  const ov = overview.data;

  const chainIntegrity = !a
    ? "…"
    : a.chain_ok
      ? t("roles.auditor.integrityOk", "Chuỗi băm nguyên vẹn")
      : t("roles.auditor.integrityBroken", "Chuỗi băm bị đứt");

  const syncLabel = !s
    ? "…"
    : s.status === "SYNCED"
      ? t("roles.auditor.syncOk", "Đồng bộ")
      : s.status === "OFFLINE"
        ? t("roles.auditor.syncOffline", "Node offline")
        : `${t("roles.auditor.syncDrift", "Có sai lệch")} (${s.drift_count})`;

  return (
    <div className="ds-stack">
      <PageHead
        title={t("roles.auditor.title", "Tổng quan kiểm toán")}
        sub={t(
          "roles.auditor.sub",
          "Tài khoản kiểm toán chỉ có quyền đọc: tra cứu nhật ký chuyển trạng thái, đối chiếu Chain–DB và xuất báo cáo CSV.",
        )}
        actions={
          <div className="ds-row">
            <Tag tone="neutral">{t("roles.auditor.readOnlyBadge", "Chỉ đọc (Read-only)")}</Tag>
            <Link href="/dashboard/audit" className="ds-btn ds-btn-primary ds-btn-sm">
              {t("roles.auditor.openAudit", "Nhật ký kiểm toán")}
            </Link>
            <Link href="/dashboard/sync" className="ds-btn ds-btn-secondary ds-btn-sm">
              {t("roles.auditor.openSync", "Đối chiếu Chain–DB")}
            </Link>
            <Link href="/dashboard/dividends" className="ds-btn ds-btn-secondary ds-btn-sm">
              {t("roles.auditor.openPeriodReports", "Báo cáo kỳ")}
            </Link>
          </div>
        }
      />

      <dl className="ds-figures" style={{ background: "var(--ds-surface)", paddingInline: 20, borderRadius: "var(--ds-r-panel)", border: "1px solid var(--ds-line)" }}>
        <div>
          <dt>{t("roles.auditor.kpi.hashChain", "Chuỗi băm state_transitions")}</dt>
          <dd>{chainIntegrity}</dd>
        </div>
        <div>
          <dt>{t("roles.auditor.kpi.entries", "Số bản ghi chuyển trạng thái")}</dt>
          <dd className="num">{a ? n0(a.entries) : "…"}</dd>
        </div>
        <div>
          <dt>{t("roles.auditor.kpi.sync", "Đối chiếu Chain–DB")}</dt>
          <dd>{syncLabel}</dd>
        </div>
        <div>
          <dt>{t("roles.auditor.kpi.assets", "Tài sản trong hệ thống")}</dt>
          <dd className="num">{ov ? n0(ov.counts.assets) : "…"}</dd>
        </div>
      </dl>

      <section className="ds-panel" aria-labelledby="auditor-exports">
        <div className="ds-panel-head">
          <h2 id="auditor-exports">{t("roles.auditor.exportsTitle", "Xuất báo cáo kiểm toán (CSV UTF-8)")}</h2>
          <span className="ds-faint">{t("roles.auditor.exportsHint", "Chỉ đọc · không gửi giao dịch")}</span>
        </div>
        <div className="ds-panel-body ds-row">
          <ExportCsvButton
            path="/export/audit.csv"
            filename="audit-log.csv"
            label={t("roles.auditor.exp.audit", "Xuất nhật ký kiểm toán")}
            onError={(m) => notify(m, "err")}
          />
          <ExportCsvButton
            path="/export/assets.csv"
            filename="assets.csv"
            label={t("roles.auditor.exp.assets", "Xuất danh sách tài sản")}
            onError={(m) => notify(m, "err")}
          />
          <ExportCsvButton
            path="/export/aml-alerts.csv"
            filename="aml-alerts.csv"
            label={t("roles.auditor.exp.aml", "Xuất cảnh báo AML")}
            onError={(m) => notify(m, "err")}
          />
          <ExportCsvButton
            path="/export/sales.csv"
            filename="primary-sales.csv"
            label={t("roles.auditor.exp.sales", "Xuất bán sơ cấp (cũ)")}
            onError={(m) => notify(m, "err")}
          />
          <ExportCsvButton
            path="/export/listings.csv"
            filename="market-listings.csv"
            label={t("roles.auditor.exp.listings", "Xuất lệnh thị trường")}
            onError={(m) => notify(m, "err")}
          />
        </div>
      </section>

      <section className="ds-panel" aria-labelledby="auditor-recent">
        <div className="ds-panel-head">
          <h2 id="auditor-recent">{t("roles.auditor.recentTitle", "Nhật ký ký giao dịch & thao tác gần nhất")}</h2>
          <Link href="/dashboard/audit" className="ds-btn ds-btn-quiet ds-btn-sm">
            {t("roles.auditor.viewFullAudit", "Xem toàn bộ nhật ký")}
          </Link>
        </div>
        {!logs.data ? (
          <p className="ds-empty">{t("common.loading", "Đang tải…")}</p>
        ) : logs.data.length === 0 ? (
          <p className="ds-empty">{t("roles.auditor.noLogs", "Chưa có bản ghi kiểm toán nào.")}</p>
        ) : (
          <table className="ds-table">
            <thead>
              <tr>
                <th>{t("roles.auditor.col.time", "Thời điểm")}</th>
                <th>{t("roles.auditor.col.actor", "Người thực hiện")}</th>
                <th>{t("roles.auditor.col.action", "Hành động")}</th>
                <th>{t("roles.auditor.col.contract", "Hợp đồng")}</th>
                <th>Tx</th>
              </tr>
            </thead>
            <tbody>
              {logs.data.map((r) => (
                <tr key={r.id}>
                  <td className="nowrap ds-muted">{isoTime(r.created_at)}</td>
                  <td>
                    <div className="font-medium">{r.username ?? "—"}</div>
                    <div className="text-xs ds-faint">{ROLE_LABEL[r.role_label] ?? r.role_label}</div>
                  </td>
                  <td className="ds-hash" data-no-i18n="true">
                    {r.action}
                  </td>
                  <td className="ds-hash" data-no-i18n="true">
                    {r.contract}
                  </td>
                  <td className="ds-hash" title={r.tx_hash} data-no-i18n="true">
                    {r.tx_hash ? shortAddr(r.tx_hash) : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
