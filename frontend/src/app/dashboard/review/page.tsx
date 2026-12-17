"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Tag } from "@/components/ds/primitives";
import type { Tone } from "@/components/ds/states";
import { AssetStateTag, DossierTrack, PageHead, n0, nextStep } from "@/components/ds/workflow";
import { useLanguage, type TranslateParams } from "@/context/LanguageContext";
import { api, type Dossier, type LinkedWallet, type PendingKycRow } from "@/lib/api";
import { isoTime, shortAddr } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

type TFn = (key: string, paramsOrFallback?: string | TranslateParams, fallback?: string) => string;

const TABS = [
  { key: "submitted", labelKey: "comp.review.tab.submitted", states: ["submitted"] },
  { key: "legal_review", labelKey: "comp.review.tab.legal_review", states: ["legal_review"] },
  { key: "listing_review", labelKey: "comp.review.tab.listing_review", states: ["listing_review"] },
  { key: "needs_info", labelKey: "comp.review.tab.needs_info", states: ["needs_info"] },
  {
    key: "done",
    labelKey: "comp.review.tab.done",
    states: ["approved", "offering", "operating", "offering_failed", "liquidating", "closed"],
  },
  { key: "rejected", labelKey: "comp.review.tab.rejected", states: ["rejected"] },
] as const;
type TabKey = (typeof TABS)[number]["key"];
type Queue = "kyc" | "wallets" | "dossiers";

const DAY = 86400 * 1000;
const age = (iso: string | null | undefined) =>
  iso ? Date.now() - new Date(/[zZ]$/.test(iso) ? iso : `${iso}Z`).getTime() : 0;

function formatQChoice(prefix: string, val: unknown, t: TFn): string {
  if (val == null || val === "") return "—";
  const s = String(val);
  const incomeMap: Record<string, string> = {
    "<100m": "comp.kyc.q.income.lt100m",
    "100-500m": "comp.kyc.q.income.100_500m",
    "500m-1b": "comp.kyc.q.income.500m_1b",
    ">1b": "comp.kyc.q.income.gt1b",
  };
  if (prefix === "income" && incomeMap[s]) return t(incomeMap[s]);
  const key = `comp.kyc.q.${prefix}.${s}`;
  const translated = t(key, s);
  return translated;
}

function QuestionnaireBlock({ q, t }: { q: PendingKycRow["questionnaire"]; t: TFn }) {
  if (!q || typeof q !== "object") {
    return <p className="ds-muted">{t("comp.review.noQuestionnaire")}</p>;
  }
  const row = q as Record<string, unknown>;
  return (
    <dl style={{ display: "grid", gap: 4, fontSize: 12 }}>
      <div>
        <dt className="ds-muted">{t("comp.kyc.q.experience")}</dt>
        <dd>{formatQChoice("exp", row.experience, t)}</dd>
      </div>
      <div>
        <dt className="ds-muted">{t("comp.kyc.q.risk")}</dt>
        <dd>{formatQChoice("risk", row.risk_tolerance, t)}</dd>
      </div>
      <div>
        <dt className="ds-muted">{t("comp.kyc.q.source")}</dt>
        <dd>{formatQChoice("src", row.source_of_funds, t)}</dd>
      </div>
      <div>
        <dt className="ds-muted">{t("comp.kyc.q.income")}</dt>
        <dd>{formatQChoice("income", row.annual_income, t)}</dd>
      </div>
      <div>
        <dt className="ds-muted">{t("comp.kyc.q.professionalShort")}</dt>
        <dd>{row.professional ? t("admin.yes") : t("admin.no")}</dd>
      </div>
      <div>
        <dt className="ds-muted">{t("comp.kyc.q.risksShort")}</dt>
        <dd>{row.understands_rwa_risks ? t("admin.yes") : t("admin.no")}</dd>
      </div>
    </dl>
  );
}

function SelfieThumb({ kycId, enabled, alt }: { kycId: number; enabled?: boolean; alt: string }) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!enabled) return;
    let revoked: string | null = null;
    void api
      .fetchKycSelfieBlob(kycId)
      .then((blob) => {
        revoked = URL.createObjectURL(blob);
        setUrl(revoked);
      })
      .catch(() => setUrl(null));
    return () => {
      if (revoked) URL.revokeObjectURL(revoked);
    };
  }, [kycId, enabled]);
  if (!enabled) return null;
  if (!url) return <span className="ds-muted">…</span>;
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={url} alt={alt} style={{ maxWidth: 160, maxHeight: 160, borderRadius: 8, objectFit: "cover" }} />;
}

function KycQueue({ t }: { t: TFn }) {
  const { notify, fail } = useShell();
  const pending = useData(api.pendingKyc, fail);
  const { busy, run } = useBusy();
  const [foreign, setForeign] = useState<Record<number, boolean>>({});
  const [tier, setTier] = useState<Record<number, 1 | 2>>({});
  const [revealed, setRevealed] = useState<Record<number, string>>({});

  const chosen = (id: number, stored?: boolean | null) => (id in foreign ? foreign[id] : (stored ?? undefined));
  const chosenTier = (id: number) => tier[id] ?? 1;

  return (
    <section className="ds-panel" aria-label={t("comp.review.queueKyc")}>
      <div className="ds-panel-body">
        <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 12, display: "flex", gap: 8, alignItems: "center" }}>
          {t("comp.review.queueKyc")}
          {pending.data && pending.data.length > 0 ? <Tag tone="action">{pending.data.length}</Tag> : null}
        </h2>
        {!pending.data ? (
          <p className="ds-empty">{t("admin.loading")}</p>
        ) : pending.data.length === 0 ? (
          <p className="ds-empty">{t("comp.review.kycEmpty")}</p>
        ) : (
          <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: 16 }}>
            {pending.data.map((k: PendingKycRow) => {
              const f = chosen(k.id, k.verified ? k.foreign : undefined);
              return (
                <li key={k.id} style={{ borderTop: "1px solid var(--ds-line)", paddingTop: 16 }}>
                  <div style={{ display: "grid", gap: 12, gridTemplateColumns: "minmax(0,1fr) auto" }}>
                    <div>
                      <div style={{ fontWeight: 600 }}>{k.full_name}</div>
                      <div className="ds-muted" style={{ fontSize: 12 }}>
                        {k.user?.username} · {k.user?.address ? shortAddr(k.user.address) : ""} ·{" "}
                        {t("comp.review.idLabel")}{" "}
                        <span className="mono">{revealed[k.id] ?? k.id_number}</span>
                        {!revealed[k.id] && (
                          <button
                            type="button"
                            className="ds-link"
                            style={{ marginLeft: 8 }}
                            disabled={busy === `id-${k.id}`}
                            onClick={() =>
                              void run(`id-${k.id}`, async () => {
                                try {
                                  const res = await api.revealIdentity(k.id);
                                  setRevealed((p) => ({ ...p, [k.id]: res.id_number }));
                                } catch (err) {
                                  fail(err);
                                }
                              })
                            }
                          >
                            {t("comp.review.reveal")}
                          </button>
                        )}
                      </div>
                      {k.ocr && (
                        <div style={{ marginTop: 8, fontSize: 12 }} className="ds-muted">
                          <div>
                            {t("comp.kyc.scanConfidence", { pct: k.ocr.confidence.toFixed(0) })}
                            {k.ocr.qr_ok ? ` · ${t("comp.review.scanCheckQr")}` : ""}
                            {k.ocr.mrz_ok ? ` · ${t("comp.review.scanCheckBack")}` : ""}
                          </div>
                          {(k.ocr.warnings || []).length > 0 && (
                            <ul style={{ color: "var(--ds-red, #AD2417)", marginTop: 4 }}>
                              {k.ocr.warnings.map((w) => (
                                <li key={w.code}>{w.message}</li>
                              ))}
                            </ul>
                          )}
                          <details style={{ marginTop: 4, fontSize: 11 }}>
                            <summary style={{ cursor: "pointer" }}>{t("admin.techDetails")}</summary>
                            <div className="mono" style={{ marginTop: 2 }}>
                              {t("comp.kyc.scanTechMeta", { engine: k.ocr.engine, id: k.ocr.id })}
                            </div>
                          </details>
                        </div>
                      )}
                      <div style={{ marginTop: 12 }}>
                        <div className="ds-muted" style={{ fontSize: 12, marginBottom: 4 }}>
                          {t("comp.review.questionnaire")}
                        </div>
                        <QuestionnaireBlock q={k.questionnaire} t={t} />
                      </div>
                    </div>
                    <div style={{ textAlign: "right" }}>
                      <div className="ds-muted" style={{ fontSize: 12, marginBottom: 4 }}>
                        {t("comp.review.selfie")}
                      </div>
                      <SelfieThumb
                        kycId={k.id}
                        enabled={Boolean(k.has_selfie)}
                        alt={t("comp.kyc.selfieAlt")}
                      />
                      {!k.has_selfie && <div className="ds-muted">{t("comp.review.noSelfie")}</div>}
                      {k.selfie_sha256 && (
                        <details className="ds-muted" style={{ fontSize: 10, maxWidth: 160, marginTop: 4, textAlign: "left" }}>
                          <summary style={{ cursor: "pointer" }}>{t("admin.techDetails")}</summary>
                          <div className="mono" style={{ wordBreak: "break-all", marginTop: 2 }}>
                            {k.selfie_sha256.slice(0, 16)}…
                          </div>
                        </details>
                      )}
                    </div>
                  </div>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 12, alignItems: "center" }}>
                    <select
                      className="ds-input"
                      style={{ width: "auto" }}
                      aria-label={t("comp.review.nationalityAria")}
                      value={f === undefined ? "" : f ? "1" : "0"}
                      onChange={(e) => setForeign((m) => ({ ...m, [k.id]: e.target.value === "1" }))}
                    >
                      <option value="" disabled>
                        {t("comp.review.pickNat")}
                      </option>
                      <option value="0">{t("comp.kyc.residency.vn")}</option>
                      <option value="1">{t("comp.kyc.residency.foreign")}</option>
                    </select>
                    <select
                      className="ds-input"
                      style={{ width: "auto" }}
                      aria-label={t("comp.review.tierAria")}
                      value={chosenTier(k.id)}
                      onChange={(e) => setTier((m) => ({ ...m, [k.id]: Number(e.target.value) as 1 | 2 }))}
                    >
                      <option value={1}>{t("comp.kyc.tier.1")}</option>
                      <option value={2}>{t("comp.kyc.tier.2")}</option>
                    </select>
                    <button
                      type="button"
                      className="ds-btn ds-btn-primary ds-btn-sm"
                      disabled={busy === `ok-${k.id}` || f === undefined}
                      onClick={() => {
                        if (f === undefined) return;
                        void run(`ok-${k.id}`, async () => {
                          try {
                            await api.approveKyc(k.id, f, chosenTier(k.id));
                            notify(t("comp.review.approvedNotify"));
                            await pending.reload();
                          } catch (err) {
                            fail(err);
                          }
                        });
                      }}
                    >
                      {t("comp.review.approve")}
                    </button>
                    <button
                      type="button"
                      className="ds-btn ds-btn-danger ds-btn-sm"
                      disabled={busy === `no-${k.id}`}
                      onClick={() =>
                        void run(`no-${k.id}`, async () => {
                          try {
                            await api.rejectKyc(k.id);
                            notify(t("comp.review.rejectedNotify"));
                            await pending.reload();
                          } catch (err) {
                            fail(err);
                          }
                        })
                      }
                    >
                      {t("comp.review.reject")}
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </section>
  );
}

const WALLET_TONE: Record<LinkedWallet["status"], Tone> = {
  pending: "review",
  approving: "action",
  approved: "good",
  unlinking: "action",
  rejected: "bad",
  unlinked: "closed",
};

function LinkedWalletsQueue({ t, onChanged }: { t: TFn; onChanged?: () => void }) {
  const { notify, fail } = useShell();
  const [filter, setFilter] = useState<"pending" | "approved" | "all">("pending");
  const [items, setItems] = useState<LinkedWallet[] | null>(null);
  const { busy, run } = useBusy();
  const [notes, setNotes] = useState<Record<number, string>>({});
  const failRef = useRef(fail);
  const reqIdRef = useRef(0);
  useEffect(() => {
    failRef.current = fail;
  }, [fail]);

  const loadRows = useCallback(async () => {
    const reqId = ++reqIdRef.current;
    try {
      const data = await api.complianceLinkedWallets(filter === "all" ? undefined : filter);
      if (reqId === reqIdRef.current) setItems(data);
    } catch (err) {
      if (reqId === reqIdRef.current) failRef.current(err);
    }
  }, [filter]);

  useEffect(() => {
    void loadRows();
    return () => {
      reqIdRef.current += 1;
    };
  }, [loadRows]);

  function statusText(status: LinkedWallet["status"]) {
    if (status === "approving") return t("comp.linkedWallets.status.approving");
    if (status === "approved") return t("comp.linkedWallets.status.approved");
    if (status === "unlinking") return t("comp.linkedWallets.status.unlinking");
    if (status === "rejected") return t("comp.linkedWallets.status.rejected");
    if (status === "unlinked") return t("comp.linkedWallets.status.unlinked");
    return t("comp.linkedWallets.status.pending");
  }

  return (
    <section className="ds-panel" aria-label={t("comp.review.walletsTitle")}>
      <div className="ds-panel-body">
        <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: 12, marginBottom: 12 }}>
          <h2 style={{ fontSize: 16, fontWeight: 600, display: "flex", gap: 8, alignItems: "center" }}>
            {t("comp.review.walletsTitle")}
            {filter === "pending" && items && items.length > 0 ? <Tag tone="action">{items.length}</Tag> : null}
          </h2>
          <div className="ds-filter" role="group" aria-label={t("comp.review.walletsTitle")}>
            <button type="button" aria-pressed={filter === "pending"} onClick={() => setFilter("pending")}>
              {t("comp.review.walletsFilterPending")}
            </button>
            <button type="button" aria-pressed={filter === "approved"} onClick={() => setFilter("approved")}>
              {t("comp.review.walletsFilterApproved")}
            </button>
            <button type="button" aria-pressed={filter === "all"} onClick={() => setFilter("all")}>
              {t("comp.review.walletsFilterAll")}
            </button>
          </div>
        </div>

        {!items ? (
          <p className="ds-empty">{t("admin.loading")}</p>
        ) : items.length === 0 ? (
          <p className="ds-empty">{t("comp.review.walletsEmpty")}</p>
        ) : (
          <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: 16 }}>
            {items.map((w: LinkedWallet) => (
              <li key={w.id} style={{ borderTop: "1px solid var(--ds-line)", paddingTop: 14 }}>
                <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: 8 }}>
                  <div>
                    <div style={{ fontWeight: 600 }}>
                      {w.user?.display_name || t("comp.review.walletsUserFallback", { id: w.user_id })}{" "}
                      <span className="ds-muted" style={{ fontWeight: 400 }}>
                        ({w.user?.username || w.user_id})
                      </span>
                    </div>
                    <div className="ds-muted" style={{ fontSize: 12, marginTop: 2 }}>
                      {t("comp.linkedWallets.primary")}:{" "}
                      <span className="mono">{w.user?.address ? shortAddr(w.user.address) : "—"}</span> ·{" "}
                      {t("comp.linkedWallets.field.address")}: <span className="mono">{w.address}</span>
                      {w.label ? ` · ${w.label}` : ""}
                    </div>
                    <div className="ds-muted" style={{ fontSize: 12, marginTop: 2 }}>
                      {isoTime(w.created_at)}
                    </div>
                    {w.review_note && (
                      <div className="ds-muted" style={{ fontSize: 12, marginTop: 2 }}>
                        {t("comp.review.walletsNote")}: {w.review_note}
                      </div>
                    )}
                    <details className="ds-muted" style={{ fontSize: 11, marginTop: 4 }}>
                      <summary style={{ cursor: "pointer" }}>{t("admin.techDetails")}</summary>
                      <div className="mono" style={{ marginTop: 2 }}>
                        <div>
                          {t("comp.linkedWallets.identity")}: {w.identity || "—"}
                        </div>
                        <div>
                          {t("comp.linkedWallets.sigPreview")}: {w.signature_preview}
                        </div>
                        {w.tx_hash && (
                          <div title={w.tx_hash}>
                            {t("admin.txId")}: {shortAddr(w.tx_hash)}
                          </div>
                        )}
                        {w.unlink_tx_hash && (
                          <div title={w.unlink_tx_hash}>
                            {t("comp.linkedWallets.unlinkTx")}: {shortAddr(w.unlink_tx_hash)}
                          </div>
                        )}
                      </div>
                    </details>
                  </div>
                  <Tag tone={WALLET_TONE[w.status]}>{statusText(w.status)}</Tag>
                </div>

                {(w.status === "pending" ||
                  w.status === "approving" ||
                  w.status === "approved" ||
                  w.status === "unlinking") && (
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 10, alignItems: "center" }}>
                    {w.status !== "approving" && (
                      <input
                        className="ds-input"
                        style={{ maxWidth: 280 }}
                        placeholder={t("comp.review.walletsReasonPlaceholder")}
                        value={notes[w.id] ?? ""}
                        disabled={busy === `lw-row-${w.id}`}
                        onChange={(e) => setNotes((prev) => ({ ...prev, [w.id]: e.target.value }))}
                      />
                    )}
                    {(w.status === "pending" || w.status === "approving") && (
                      <>
                        <button
                          type="button"
                          className="ds-btn ds-btn-primary ds-btn-sm"
                          disabled={busy === `lw-row-${w.id}`}
                          onClick={() =>
                            void run(`lw-row-${w.id}`, async () => {
                              try {
                                await api.approveLinkedWallet(w.id);
                                notify(t("comp.review.walletsApprovedNotify"));
                                await loadRows();
                                onChanged?.();
                              } catch (err) {
                                fail(err);
                              }
                            })
                          }
                        >
                          {w.status === "approving"
                            ? t("comp.review.walletsRetryApprove")
                            : t("comp.review.walletsApprove")}
                        </button>
                        {w.status === "pending" && (
                          <button
                            type="button"
                            className="ds-btn ds-btn-danger ds-btn-sm"
                            disabled={busy === `lw-row-${w.id}`}
                            onClick={() =>
                              void run(`lw-row-${w.id}`, async () => {
                                try {
                                  await api.rejectLinkedWallet(w.id, (notes[w.id] || "").trim() || undefined);
                                  setNotes((prev) => {
                                    const next = { ...prev };
                                    delete next[w.id];
                                    return next;
                                  });
                                  notify(t("comp.review.walletsRejectedNotify"));
                                  await loadRows();
                                  onChanged?.();
                                } catch (err) {
                                  fail(err);
                                }
                              })
                            }
                          >
                            {t("comp.review.reject")}
                          </button>
                        )}
                      </>
                    )}
                    {(w.status === "approved" || w.status === "unlinking") && (
                      <button
                        type="button"
                        className="ds-btn ds-btn-danger ds-btn-sm"
                        disabled={busy === `lw-row-${w.id}`}
                        onClick={() =>
                          void run(`lw-row-${w.id}`, async () => {
                            try {
                              await api.unlinkLinkedWallet(w.id, (notes[w.id] || "").trim() || undefined);
                              setNotes((prev) => {
                                const next = { ...prev };
                                delete next[w.id];
                                return next;
                              });
                              notify(t("comp.review.walletsUnlinkedNotify"));
                              await loadRows();
                              onChanged?.();
                            } catch (err) {
                              fail(err);
                            }
                          })
                        }
                      >
                        {w.status === "unlinking"
                          ? t("comp.review.walletsRetryUnlink")
                          : t("comp.review.walletsUnlink")}
                      </button>
                    )}
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}

function ReviewPage() {
  const { role, fail } = useShell();
  const { t } = useLanguage();
  const list = useData(() => api.dossiers(), fail);
  const mine: string[] = role === "admin" ? ["listing_review"] : ["submitted", "legal_review"];
  const [picked, setTab] = useState<TabKey | null>(null);
  const [queue, setQueue] = useState<Queue>(role === "compliance" ? "kyc" : "dossiers");
  const [pendingWalletCount, setPendingWalletCount] = useState(0);

  const reloadPendingWalletCount = () => {
    if (role !== "compliance") return;
    void api
      .complianceLinkedWallets("pending")
      .then((res) => setPendingWalletCount(res.length))
      .catch(() => {});
  };

  useEffect(() => {
    reloadPendingWalletCount();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [role]);
  const all = list.data;
  const tab: TabKey = picked ?? ((mine.find((k) => (all ?? []).some((d) => d.state === k)) ?? mine[0]) as TabKey);

  const figures = useMemo(() => {
    const rows = all ?? [];
    const waiting = rows.filter((d) => mine.includes(d.state));
    const oldest = waiting.reduce((m, d) => Math.max(m, age(d.updated_at)), 0);
    return {
      waiting: waiting.length,
      oldestDays: Math.floor(oldest / DAY),
      issuer: rows.filter((d) => d.state === "needs_info").length,
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [all, role]);

  const states = TABS.find((tb) => tb.key === tab)!.states as readonly string[];
  const rows = (all ?? [])
    .filter((d) => states.includes(d.state))
    .sort((a, b) => age(b.updated_at) - age(a.updated_at));

  return (
    <>
      <PageHead
        title={role === "admin" ? t("comp.review.titleAdmin") : t("comp.review.titleCompliance")}
      />
      {role === "compliance" && (
        <div className="ds-filter" role="group" aria-label={t("comp.review.queuesAria")} style={{ marginBottom: 20 }}>
          <button type="button" aria-pressed={queue === "kyc"} onClick={() => setQueue("kyc")}>
            {t("comp.review.queueKyc")}
          </button>
          <button type="button" aria-pressed={queue === "wallets"} onClick={() => setQueue("wallets")}>
            {t("comp.review.queueWallets")}
            {pendingWalletCount > 0 ? <span className="num">{pendingWalletCount}</span> : null}
          </button>
          <button type="button" aria-pressed={queue === "dossiers"} onClick={() => setQueue("dossiers")}>
            {t("comp.review.queueDossiers")}
          </button>
        </div>
      )}

      {queue === "kyc" && role === "compliance" ? (
        <KycQueue t={t} />
      ) : queue === "wallets" && role === "compliance" ? (
        <LinkedWalletsQueue t={t} onChanged={reloadPendingWalletCount} />
      ) : (
        <>
          <dl className="ds-figures" style={{ marginBottom: 24 }}>
            <div>
              <dt>{t("comp.review.fig.waiting")}</dt>
              <dd>{all ? n0(figures.waiting) : "—"}</dd>
            </div>
            <div>
              <dt>{t("comp.review.fig.oldest")}</dt>
              <dd style={figures.oldestDays >= 3 ? { color: "var(--ds-amber)" } : undefined}>
                {all && figures.waiting ? n0(figures.oldestDays) : "—"}
                <small>{t("comp.review.fig.daysUnit")}</small>
              </dd>
            </div>
            <div>
              <dt>{t("comp.review.fig.issuer")}</dt>
              <dd>{all ? n0(figures.issuer) : "—"}</dd>
            </div>
          </dl>
          <section className="ds-panel" aria-label={t("comp.review.dossiersAria")}>
            <div className="ds-filter" role="group" aria-label={t("comp.review.filterStepAria")}>
              {TABS.map((tb) => (
                <button key={tb.key} type="button" aria-pressed={tab === tb.key} onClick={() => setTab(tb.key)}>
                  {t(tb.labelKey)}
                  <span className="num">
                    {(all ?? []).filter((d) => (tb.states as readonly string[]).includes(d.state)).length}
                  </span>
                </button>
              ))}
            </div>
            {all == null ? (
              <p className="ds-empty">{t("comp.review.dossiersLoading")}</p>
            ) : rows.length === 0 ? (
              <p className="ds-empty">{t("comp.review.dossiersEmpty")}</p>
            ) : (
              <table className="ds-table">
                <thead>
                  <tr>
                    <th>{t("comp.review.col.asset")}</th>
                    <th>{t("comp.review.col.status")}</th>
                    <th>{t("comp.review.col.progress")}</th>
                    <th className="r">{t("comp.review.col.supply")}</th>
                    <th>{t("comp.review.col.updated")}</th>
                    <th>
                      <span className="sr-only">{t("comp.review.col.action")}</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((d: Dossier) => {
                    const days = Math.floor(age(d.updated_at) / DAY);
                    return (
                      <tr key={d.id}>
                        <td>
                          <Link className="ds-asset-name" href={`/dashboard/dossiers/${d.id}`}>
                            {d.title}
                          </Link>
                          <div className="ds-parcel">
                            {d.certificate_no
                              ? t("comp.review.certNo", { no: d.certificate_no })
                              : t("comp.review.noCert")}
                          </div>
                        </td>
                        <td>
                          <AssetStateTag state={d.state} />
                        </td>
                        <td>
                          <DossierTrack d={d} />
                        </td>
                        <td className="r num">{n0(d.max_supply_tokens)}</td>
                        <td className="nowrap">
                          <span className="ds-muted">{isoTime(d.updated_at)}</span>
                          {mine.includes(d.state) && days >= 3 && (
                            <>
                              {" "}
                              <Tag tone="action">{t("comp.review.daysBadge", { days })}</Tag>
                            </>
                          )}
                        </td>
                        <td className="r">
                          <Link
                            href={`/dashboard/dossiers/${d.id}`}
                            className={`ds-btn ds-btn-sm ${mine.includes(d.state) ? "ds-btn-primary" : "ds-btn-secondary"}`}
                          >
                            {nextStep(d, role)}
                          </Link>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </section>
        </>
      )}
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["compliance", "admin"]}>
      <ReviewPage />
    </AppShell>
  );
}
