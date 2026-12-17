"use client";

import { useMemo, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader } from "@/components/ui";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { useLanguage, type TranslateParams } from "@/context/LanguageContext";
import { api } from "@/lib/api";
import { isoTime, shortAddr } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { Button, Tag } from "@/components/ds/primitives";
import { n0 } from "@/components/ds/workflow";

type TFn = (key: string, paramsOrFallback?: string | TranslateParams, fallback?: string) => string;

const ALL_ROLES = [
  "admin",
  "compliance",
  "issuer",
  "investor",
  "appraiser",
  "property_manager",
  "auditor",
] as const;

function roleText(role: string, t: TFn): string {
  return (ALL_ROLES as readonly string[]).includes(role) ? t(`admin.role.${role}`) : role;
}

function friendlyServiceName(raw: string, t: TFn): string {
  const lower = raw.toLowerCase();
  if (lower === "off-chain" || lower === "offchain") return t("admin.service.offchain");
  if (lower.includes("identity")) return t("admin.service.identityRegistry");
  if (lower.includes("document")) return t("admin.service.documentRegistry");
  if (lower.includes("risk")) return t("admin.service.riskAnchor");
  if (lower.includes("offering") || lower.includes("escrow")) return t("admin.service.offeringEscrow");
  if (lower.includes("market")) return t("admin.service.marketplace");
  if (lower.includes("dividend")) return t("admin.service.dividendDistributor");
  if (lower.includes("redemption")) return t("admin.service.redemptionVault");
  if (lower.includes("valuation") || lower.includes("oracle")) return t("admin.service.valuationOracle");
  if (lower.includes("settlement") || lower.includes("order")) return t("admin.service.orderSettlement");
  if (lower.includes("usdc")) return t("admin.service.musdc");
  if (lower.includes("govern")) return t("admin.service.governance");
  if (lower.includes("token")) return t("admin.service.assetToken");
  return t("admin.service.other");
}

/** Hash-chained workflow log vs the latest anchored audit proof. */
function AnchorPanel() {
  const { t } = useLanguage();
  const { role, notify, fail } = useShell();
  const status = useData(api.auditAnchorStatus, fail);
  const { busy, run } = useBusy();
  const s = status.data;
  const tone = !s ? "neutral" : !s.chain_ok ? "legal" : s.matches === false ? "legal" : s.anchored ? "good" : "action";
  const verdict = !s
    ? t("admin.audit.verdictChecking")
    : !s.chain_ok
      ? t("admin.audit.verdictBroken", { id: s.first_bad_id ?? "?" })
      : !s.anchored
        ? t("admin.audit.verdictUnanchored")
        : s.matches === false
          ? t("admin.audit.verdictMismatch")
          : t("admin.audit.verdictOk");

  return (
    <section className="ds-panel" aria-labelledby="anchor" style={{ marginBottom: 24 }}>
      <div className="ds-panel-head">
        <h2 id="anchor">{t("admin.audit.anchorTitle")}</h2>
        <Tag tone={tone}>{verdict}</Tag>
      </div>
      <div className="ds-panel-body">
        <dl className="ds-figures" style={{ border: 0 }}>
          <div>
            <dt>{t("admin.audit.fig.entries")}</dt>
            <dd>{s ? n0(s.entries) : "—"}</dd>
          </div>
          <div>
            <dt>{t("admin.audit.fig.anchored")}</dt>
            <dd>{s?.anchored ? n0(s.anchored.entries) : "—"}</dd>
          </div>
          <div>
            <dt>{t("admin.audit.fig.pending")}</dt>
            <dd style={s?.entries_since_anchor ? { color: "var(--ds-amber)" } : undefined}>
              {s?.entries_since_anchor != null ? n0(s.entries_since_anchor) : s ? n0(s.entries) : "—"}
            </dd>
          </div>
          <div>
            <dt>{t("admin.audit.fig.lastAnchor")}</dt>
            <dd style={{ fontSize: 15 }}>{s?.anchored ? isoTime(s.anchored.anchored_at) : "—"}</dd>
          </div>
        </dl>
        {role === "compliance" && (
          <div style={{ marginTop: 12 }}>
            <Button
              variant="primary"
              disabled={!s || !s.chain_ok || busy === "anchor" || s.entries_since_anchor === 0}
              onClick={() =>
                void run("anchor", async () => {
                  try {
                    await api.anchorAudit();
                    notify(t("admin.audit.anchorNotify"));
                    await status.reload();
                  } catch (err) {
                    fail(err);
                  }
                })
              }
            >
              {busy === "anchor" ? t("admin.audit.anchoring") : t("admin.audit.anchorBtn")}
            </Button>
          </div>
        )}
        {(s?.anchored || (s && s.history.length > 0)) && (
          <details className="mt-4 text-xs text-[var(--muted)]">
            <summary className="cursor-pointer select-none font-medium text-[var(--ink)]">
              {t("admin.techDetails")}
            </summary>
            {s?.anchored && (
              <p className="ds-faint ds-hash mt-2" title={s.anchored.head}>
                {t("admin.audit.proofHead")}: {s.anchored.head}
              </p>
            )}
            {s && s.history.length > 0 && (
              <div className="mt-3">
                <div className="mb-1 font-medium text-[var(--ink)]">{t("admin.audit.historyTitle")}</div>
                <table className="ds-table">
                  <thead>
                    <tr>
                      <th>{t("admin.audit.col.time")}</th>
                      <th className="r">{t("admin.audit.col.count")}</th>
                      <th>{t("admin.audit.col.head")}</th>
                      <th>{t("admin.txId")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {s.history.slice(0, 5).map((h) => (
                      <tr key={h.tx_hash}>
                        <td className="nowrap">{isoTime(h.created_at)}</td>
                        <td className="r num">{n0(h.entries)}</td>
                        <td className="ds-hash" title={h.head}>
                          {shortAddr(h.head)}
                        </td>
                        <td className="ds-hash" title={h.tx_hash}>
                          {shortAddr(h.tx_hash)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </details>
        )}
      </div>
    </section>
  );
}

function AuditPage() {
  const { t } = useLanguage();
  const { notify, fail } = useShell();
  const rows = useData(() => api.auditLog(500), fail).data;
  const [q, setQ] = useState("");
  const [role, setRole] = useState("");

  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return (rows ?? []).filter(
      (r) =>
        (!role || r.role_label === role) &&
        (!needle ||
          [r.action, r.contract, r.tx_hash, r.username ?? "", r.payload].some((v) =>
            v.toLowerCase().includes(needle),
          )),
    );
  }, [rows, q, role]);

  return (
    <>
      <PageHeader
        title={t("admin.audit.title")}
        subtitle={t("admin.audit.subtitle")}
        actions={<ExportCsvButton path="/export/audit.csv" filename="audit.csv" onError={(m) => notify(m, "err")} />}
      />
      <AnchorPanel />
      <Card
        title={t("admin.audit.recordsTitle", { count: filtered.length })}
        actions={
          <div className="flex gap-2">
            <select
              className="input h-8 w-40 text-xs"
              value={role}
              onChange={(e) => setRole(e.target.value)}
              aria-label={t("admin.audit.filterRoleAria")}
            >
              <option value="">{t("admin.audit.allRoles")}</option>
              {ALL_ROLES.map((k) => (
                <option key={k} value={k}>
                  {t(`admin.role.${k}`)}
                </option>
              ))}
            </select>
            <input
              className="input h-8 w-60 text-xs"
              placeholder={t("admin.audit.searchPlaceholder")}
              aria-label={t("admin.audit.searchAria")}
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
          </div>
        }
        flush
      >
        {!rows ? (
          <Empty>{t("admin.loading")}</Empty>
        ) : filtered.length === 0 ? (
          <Empty>{t("admin.audit.empty")}</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>{t("admin.audit.col.time")}</th>
                <th>{t("admin.audit.col.actor")}</th>
                <th>{t("admin.audit.col.action")}</th>
                <th>{t("admin.audit.col.scope")}</th>
                <th>{t("admin.audit.col.details")}</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((r) => {
                const hasPayload = Boolean(r.payload && r.payload !== "{}");
                const isOffchain = r.contract === "off-chain";
                return (
                  <tr key={r.id}>
                    <td className="whitespace-nowrap text-[13px]">{isoTime(r.created_at)}</td>
                    <td>
                      <div className="font-medium">{r.username ?? "—"}</div>
                      <div className="text-xs text-[var(--muted)]">{roleText(r.role_label, t)}</div>
                    </td>
                    <td>
                      <span className="font-medium">{r.action}</span>
                    </td>
                    <td>
                      {isOffchain ? (
                        <Badge tone="plain">{t("admin.service.offchain")}</Badge>
                      ) : (
                        <Badge tone="info">{friendlyServiceName(r.contract, t)}</Badge>
                      )}
                    </td>
                    <td>
                      <details className="text-xs text-[var(--muted)]">
                        <summary className="cursor-pointer select-none">{t("admin.techDetails")}</summary>
                        <div className="mt-1 space-y-0.5 font-mono text-[11px]">
                          <div>
                            {t("admin.audit.techContract")}: {r.contract}
                          </div>
                          {r.tx_hash && (
                            <div title={r.tx_hash}>
                              {t("admin.txId")}: {shortAddr(r.tx_hash)}
                            </div>
                          )}
                          {hasPayload && (
                            <div className="max-w-[320px] break-all" title={r.payload}>
                              {t("admin.audit.techParams")}:{" "}
                              {formatAuditPayload(r.payload, t("admin.audit.unlimited"))}
                            </div>
                          )}
                        </div>
                      </details>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </Card>
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["admin", "compliance", "auditor"]}>
      <AuditPage />
    </AppShell>
  );
}

const MAX_UINT256 = "115792089237316195423570985008687907853269984665640564039457584007913129639935";

/** Readable audit parameters: drop raw tuple parentheses and name unlimited allowances. */
function formatAuditPayload(payload: string, unlimitedLabel: string): string {
  let out = payload.trim();
  if (out.startsWith("(") && out.endsWith(")")) out = out.slice(1, -1);
  out = out.split(MAX_UINT256).join(unlimitedLabel);
  return out;
}
