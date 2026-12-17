"use client";

import { useEffect, useMemo, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader, Who } from "@/components/ui";
import { KycRevokeCheckbox, KycRevokeResult } from "@/components/KycRevokeOption";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { useLanguage } from "@/context/LanguageContext";
import { api, type AmlAlert, type KycRevocationResult } from "@/lib/api";
import { isoTime, shortAddr, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

const STATUS_TONE: Record<string, "ok" | "bad" | "warn" | "plain"> = {
  open: "warn",
  escalated: "bad",
  frozen: "bad",
  dismissed: "ok",
};

function scoreTone(score: number): "bad" | "warn" | "ok" {
  if (score >= 75) return "bad";
  if (score >= 55) return "warn";
  return "ok";
}

function FeatureName({ name }: { name: string }) {
  return <span className="font-mono text-[12px]">{name}</span>;
}

function AmlPage() {
  const { t, lang } = useLanguage();
  const { notify, fail } = useShell();
  const [filter, setFilter] = useState<string>("open");
  const [kind, setKind] = useState<string>("all");
  const list = useData(
    () => api.amlAlerts({ status: filter === "all" ? undefined : filter, kind: kind === "all" ? undefined : kind }),
    fail,
  );
  const [selected, setSelected] = useState<AmlAlert | null>(null);
  const [note, setNote] = useState("");
  const [revokeKyc, setRevokeKyc] = useState(false);
  const [revokeConfirm, setRevokeConfirm] = useState(false);
  const [revokeResult, setRevokeResult] = useState<KycRevocationResult | null>(null);
  const { busy, run } = useBusy();

  const items = useMemo(() => list.data?.items ?? [], [list.data]);
  const openCount = list.data?.open ?? 0;
  const current = useMemo(() => {
    if (!selected) return null;
    return items.find((a) => a.id === selected.id) ?? selected;
  }, [items, selected]);

  const reload = list.reload;
  useEffect(() => {
    void reload();
  }, [filter, kind, reload]);

  const kindLabel = (k: string) => {
    if (k === "market_buy" || k === "primary_buy" || k === "p2p_transfer") {
      return t(`comp.aml.kind.${k}`);
    }
    return k;
  };

  const statusLabel = (s: string) => {
    if (s === "open" || s === "escalated" || s === "frozen" || s === "dismissed") {
      return t(`comp.aml.status.${s}`);
    }
    return s;
  };

  const severityLabel = (sev: string) => {
    if (sev === "high" || sev === "medium" || sev === "low") {
      return t(`comp.aml.severity.${sev}`);
    }
    return sev;
  };

  const formatUnix = (unix: number) =>
    new Date(unix * 1000).toLocaleString(lang === "en" ? "en-US" : "vi-VN", {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });

  const refresh = async () => {
    await list.reload();
    if (selected) {
      try {
        setSelected(await api.amlAlert(selected.id));
      } catch {
        /* row may have been filtered out */
      }
    }
  };

  const indexAndScore = () =>
    run("index", async () => {
      try {
        const res = await api.amlIndex();
        notify(
          t("comp.aml.scanNotify", {
            scanned: res.scanned_logs,
            inserted: res.inserted,
            flagged: res.scored_new_flagged,
          }),
        );
        await refresh();
      } catch (e) {
        fail(e);
      }
    });

  const freezeFromAlert = () => {
    if (!current) return;
    if (revokeKyc && !revokeConfirm) {
      setRevokeConfirm(true);
      return;
    }
    const id = current.id;
    const withRevoke = revokeKyc;
    void run("freeze", async () => {
      try {
        const row = await api.amlFreeze(id, note, withRevoke);
        const rev = row.kyc_revocation ?? null;
        setRevokeResult(rev);
        notify(
          rev && !rev.ok
            ? t("comp.aml.notifyFreezePartial")
            : rev
              ? t("comp.aml.notifyFreezeRevoke")
              : t("comp.aml.notifyFreeze"),
        );
        setSelected(row);
        setNote("");
        setRevokeKyc(false);
        setRevokeConfirm(false);
        await refresh();
      } catch (e) {
        fail(e);
      }
    });
  };

  const act = (key: string, fn: () => Promise<AmlAlert>, ok: string) =>
    run(key, async () => {
      try {
        const row = await fn();
        notify(ok);
        setSelected(row);
        setNote("");
        await refresh();
      } catch (e) {
        fail(e);
      }
    });

  return (
    <>
      <PageHeader
        title={t("comp.aml.title")}
        subtitle={t("comp.aml.subtitle")}
        actions={
          <>
            <select
              className="input w-44"
              value={filter}
              onChange={(e) => {
                setFilter(e.target.value);
                setSelected(null);
              }}
              aria-label={t("comp.aml.filterStatusAria")}
            >
              <option value="open">{t("comp.aml.status.openCount", { count: openCount })}</option>
              <option value="escalated">{t("comp.aml.status.escalated")}</option>
              <option value="frozen">{t("comp.aml.status.frozen")}</option>
              <option value="dismissed">{t("comp.aml.status.dismissed")}</option>
              <option value="all">{t("comp.aml.status.all")}</option>
            </select>
            <select
              className="input w-44"
              value={kind}
              onChange={(e) => {
                setKind(e.target.value);
                setSelected(null);
              }}
              aria-label={t("comp.aml.filterKindAria")}
            >
              <option value="all">{t("comp.aml.kind.all")}</option>
              <option value="market_buy">{t("comp.aml.kind.market_buy")}</option>
              <option value="primary_buy">{t("comp.aml.kind.primary_buy")}</option>
              <option value="p2p_transfer">{t("comp.aml.kind.p2p_transfer")}</option>
            </select>
            <button className="btn btn-sm" disabled={busy === "index"} onClick={() => void indexAndScore()}>
              {busy === "index" ? t("comp.aml.scanning") : t("comp.aml.scanBtn")}
            </button>
            <ExportCsvButton path="/export/aml-alerts.csv" filename="aml-alerts.csv" onError={(m) => notify(m, "err")} />
          </>
        }
      />
      {list.data?.model && !list.data.model.model_loaded && (
        <div
          className="mb-4 rounded-md border border-[#b45309] bg-[#fef3c7] px-4 py-3 text-sm text-[#142030]"
          role="alert"
          data-testid="aml-model-status"
        >
          <p>{t("comp.aml.modelInactive")}</p>
          <details className="mt-1.5 text-xs text-[#142030]/75">
            <summary className="cursor-pointer select-none">{t("admin.techDetails")}</summary>
            <div className="mt-1 font-mono">
              {t("comp.aml.modelMeta", {
                version: list.data.model.model_version ?? "—",
                runtime: list.data.model.sklearn_version ?? "—",
              })}
              {list.data.model.error ? ` · ${list.data.model.error}` : ""}
            </div>
          </details>
        </div>
      )}
      {list.data?.model?.model_loaded && (
        <div className="mb-4 text-xs text-[#142030]/60" data-testid="aml-model-status">
          <span>{t("comp.aml.modelActive")}</span>{" "}
          <details className="inline">
            <summary className="inline cursor-pointer underline">{t("admin.techDetails")}</summary>
            <span className="ml-2 font-mono">
              {t("comp.aml.modelMeta", {
                version: list.data.model.model_version ?? "—",
                runtime: list.data.model.sklearn_version ?? "—",
              })}
            </span>
          </details>
        </div>
      )}
      <div className="grid items-start gap-5 lg:grid-cols-5">
        <Card
          className="lg:col-span-3"
          title={t("comp.aml.queueTitle")}
          flush
          actions={
            <span className="text-xs text-[#142030]/50">
              {t("comp.aml.alertCount", { count: items.length })}
            </span>
          }
        >
          {!list.data ? (
            <Empty>{t("admin.loading")}</Empty>
          ) : items.length === 0 ? (
            <Empty>{t("comp.aml.empty")}</Empty>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>{t("comp.aml.col.score")}</th>
                  <th>{t("comp.aml.col.kind")}</th>
                  <th>{t("comp.aml.col.wallet")}</th>
                  <th>{t("comp.aml.col.asset")}</th>
                  <th>{t("comp.aml.col.rule")}</th>
                  <th>{t("comp.aml.col.status")}</th>
                </tr>
              </thead>
              <tbody>
                {items.map((row) => (
                  <tr
                    key={row.id}
                    className={`cursor-pointer ${current?.id === row.id ? "bg-[#E4E8ED]/80" : ""}`}
                    tabIndex={0}
                    aria-selected={current?.id === row.id}
                    onClick={() => {
                      setSelected(row);
                      setNote(row.note ?? "");
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        setSelected(row);
                        setNote(row.note ?? "");
                      }
                    }}
                  >
                    <td>
                      <Badge tone={scoreTone(row.risk_score)}>{row.risk_score.toFixed(0)}</Badge>
                    </td>
                    <td>{kindLabel(row.kind)}</td>
                    <td>
                      <Who name={row.wallet_name || shortAddr(row.wallet)} address={row.wallet} />
                    </td>
                    <td>{row.symbol ?? "—"}</td>
                    <td className="max-w-[12rem] truncate text-xs">
                      {row.rule_flags.length
                        ? row.rule_flags.map((f) => f.label || f.code).join(", ")
                        : t("comp.aml.behavioralBadge")}
                    </td>
                    <td>
                      <Badge tone={STATUS_TONE[row.status] ?? "plain"}>{statusLabel(row.status)}</Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
        <Card
          className="lg:col-span-2"
          title={current ? t("comp.aml.detailTitleId", { id: current.id }) : t("comp.aml.detailTitle")}
        >
          {!current ? (
            <Empty>{t("comp.aml.selectPrompt")}</Empty>
          ) : (
            <div className="space-y-4 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={scoreTone(current.risk_score)}>
                  {t("comp.aml.scoreOf100", { score: current.risk_score.toFixed(1) })}
                </Badge>
                <Badge tone={STATUS_TONE[current.status] ?? "plain"}>{statusLabel(current.status)}</Badge>
              </div>
              <dl className="grid grid-cols-[8.5rem_1fr] gap-x-3 gap-y-1.5 text-[13px]">
                <dt className="text-[#142030]/50">{t("comp.aml.field.kind")}</dt>
                <dd>{kindLabel(current.kind)}</dd>
                <dt className="text-[#142030]/50">{t("comp.aml.field.wallet")}</dt>
                <dd>
                  <Who name={current.wallet_name || shortAddr(current.wallet)} address={current.wallet} />
                </dd>
                <dt className="text-[#142030]/50">{t("comp.aml.field.counterparty")}</dt>
                <dd>
                  {current.counterparty ? (
                    <Who name={current.counterparty_name || shortAddr(current.counterparty)} address={current.counterparty} />
                  ) : (
                    "—"
                  )}
                </dd>
                <dt className="text-[#142030]/50">{t("comp.aml.field.asset")}</dt>
                <dd>{current.title ? `${current.title} (${current.symbol})` : (current.symbol ?? "—")}</dd>
                <dt className="text-[#142030]/50">{t("comp.aml.field.amount")}</dt>
                <dd>{tokens(current.amount, current.symbol ?? "")}</dd>
                <dt className="text-[#142030]/50">{t("comp.aml.field.value")}</dt>
                <dd>{current.cost ? usdc(current.cost) : "—"}</dd>
                <dt className="text-[#142030]/50">{t("comp.aml.field.time")}</dt>
                <dd>{current.block_timestamp ? formatUnix(current.block_timestamp) : "—"}</dd>
              </dl>

              <div>
                <h3 className="mb-1.5 text-[13px] font-semibold">{t("comp.aml.rulesHeading")}</h3>
                {current.rule_flags.length === 0 ? (
                  <p className="text-[13px] text-[#142030]/60">{t("comp.aml.noRuleFlags")}</p>
                ) : (
                  <ul className="space-y-1.5">
                    {current.rule_flags.map((f) => (
                      <li key={f.code} className="rounded-md border border-[#E4E8ED] bg-[#EEF1F4] px-2.5 py-1.5">
                        <div className="flex items-center gap-2">
                          <Badge tone={f.severity === "high" ? "bad" : f.severity === "medium" ? "warn" : "plain"}>
                            {severityLabel(f.severity)}
                          </Badge>
                          <span className="font-medium">{f.label}</span>
                        </div>
                        <p className="mt-0.5 text-[12px] text-[#142030]/70">{f.detail}</p>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div>
                <h3 className="mb-1.5 text-[13px] font-semibold">{t("comp.aml.factorsHeading")}</h3>
                {current.contributions.length === 0 ? (
                  <p className="text-[13px] text-[#142030]/60">{t("comp.aml.noFactors")}</p>
                ) : (
                  <table className="table text-[12px]">
                    <thead>
                      <tr>
                        <th>{t("comp.aml.col.factor")}</th>
                        <th className="text-right">{t("comp.aml.col.value")}</th>
                        <th className="text-right">{t("comp.aml.col.deviation")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {current.contributions.map((c) => (
                        <tr key={c.feature}>
                          <td>
                            <FeatureName name={c.feature} />
                          </td>
                          <td className="text-right tabular-nums">{c.value.toFixed(3)}</td>
                          <td className="text-right tabular-nums">{c.z.toFixed(2)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>

              <details className="rounded-md border border-[#E4E8ED] px-3 py-2 text-[12px] text-[#142030]/70">
                <summary className="cursor-pointer select-none font-medium">{t("admin.techDetails")}</summary>
                <div className="mt-2 space-y-1.5">
                  <div>
                    <div className="text-[#142030]/50">{t("admin.txId")}</div>
                    <div className="break-all font-mono text-[11px]">{current.tx_hash}</div>
                  </div>
                  {current.model_version && (
                    <div className="font-mono text-[11px]">{current.model_version}</div>
                  )}
                  {current.report_hash && (
                    <div>
                      <div className="text-[#142030]/50">{t("comp.aml.reportHash")}</div>
                      <div className="break-all font-mono text-[11px]">{current.report_hash}</div>
                    </div>
                  )}
                  {current.anchor_tx_hash && (
                    <div>
                      <div className="text-[#142030]/50">{t("comp.aml.anchorTx")}</div>
                      <div className="break-all font-mono text-[11px]">{current.anchor_tx_hash}</div>
                    </div>
                  )}
                </div>
              </details>

              {current.reviewer && (
                <p className="text-[12px] text-[#142030]/60">
                  {current.reviewer} · {isoTime(current.reviewed_at)} {current.note ? `· ${current.note}` : ""}
                </p>
              )}

              {current.status === "open" || current.status === "escalated" ? (
                <div className="space-y-2 border-t border-[#E4E8ED] pt-3">
                  <label className="block text-[12px] text-[#142030]/60">
                    {t("comp.aml.noteLabel")}
                    <textarea
                      className="input mt-1 min-h-[4.5rem] w-full"
                      value={note}
                      onChange={(e) => setNote(e.target.value)}
                      maxLength={500}
                      placeholder={t("comp.aml.notePlaceholder")}
                    />
                  </label>
                  <KycRevokeCheckbox
                    id="aml-revoke-kyc"
                    checked={revokeKyc}
                    disabled={busy != null}
                    onChange={(v) => {
                      setRevokeKyc(v);
                      setRevokeConfirm(false);
                    }}
                  />
                  {revokeConfirm && (
                    <p
                      role="alert"
                      className="rounded-md border border-[var(--danger)] px-3 py-2 text-sm text-[var(--danger)]"
                    >
                      {t("comp.revoke.confirm")}
                    </p>
                  )}
                  <div className="flex flex-wrap gap-2">
                    <button
                      className="btn btn-sm"
                      disabled={busy != null}
                      onClick={() =>
                        void act("dismiss", () => api.amlDismiss(current.id, note), t("comp.aml.notifyDismiss"))
                      }
                    >
                      {busy === "dismiss" ? "…" : t("comp.aml.dismissBtn")}
                    </button>
                    {current.status === "open" && (
                      <button
                        className="btn btn-sm"
                        disabled={busy != null}
                        onClick={() =>
                          void act("escalate", () => api.amlEscalate(current.id, note), t("comp.aml.notifyEscalate"))
                        }
                      >
                        {busy === "escalate" ? "…" : t("comp.aml.escalateBtn")}
                      </button>
                    )}
                    <button
                      className="btn btn-danger btn-sm"
                      disabled={busy != null}
                      onClick={freezeFromAlert}
                    >
                      {busy === "freeze"
                        ? "…"
                        : revokeConfirm
                          ? t("comp.revoke.confirmBtn")
                          : t("comp.aml.freezeBtn")}
                    </button>
                  </div>
                  <KycRevokeResult result={revokeResult} />
                  <p className="text-[11px] text-[#142030]/50">{t("comp.aml.footerNote")}</p>
                </div>
              ) : null}
            </div>
          )}
        </Card>
      </div>
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["compliance"]}>
      <AmlPage />
    </AppShell>
  );
}
