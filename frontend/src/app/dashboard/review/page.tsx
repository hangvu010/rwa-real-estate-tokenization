"use client";

/*
 * Duyệt hồ sơ tài sản (Compliance, Admin) + hàng đợi KYC onboarding (P1-04):
 * selfie, bảng hỏi, chọn bậc 1/2 và cư trú khi duyệt.
 */
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Tag } from "@/components/ds/primitives";
import type { Tone } from "@/components/ds/states";
import { AssetStateTag, DossierTrack, PageHead, n0, nextStep } from "@/components/ds/workflow";
import { useLanguage } from "@/context/LanguageContext";
import { api, type Dossier, type LinkedWallet, type PendingKycRow } from "@/lib/api";
import { isoTime, shortAddr } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

const TABS = [
  { key: "submitted", label: "Chờ nhận", states: ["submitted"] },
  { key: "legal_review", label: "Thẩm định pháp lý", states: ["legal_review"] },
  { key: "listing_review", label: "Duyệt niêm yết", states: ["listing_review"] },
  { key: "needs_info", label: "Chờ issuer bổ sung", states: ["needs_info"] },
  { key: "done", label: "Đã duyệt", states: ["approved", "offering", "operating", "offering_failed", "liquidating", "closed"] },
  { key: "rejected", label: "Từ chối", states: ["rejected"] },
] as const;
type TabKey = (typeof TABS)[number]["key"];
type Queue = "kyc" | "wallets" | "dossiers";

const DAY = 86400 * 1000;
const age = (iso: string | null | undefined) => (iso ? Date.now() - new Date(/[zZ]$/.test(iso) ? iso : `${iso}Z`).getTime() : 0);

function QuestionnaireBlock({
  q,
  t,
}: {
  q: PendingKycRow["questionnaire"];
  t: (k: string, f?: string) => string;
}) {
  if (!q || typeof q !== "object") {
    return <p className="ds-muted">{t("kyc.review.noQ", "Không có bảng hỏi")}</p>;
  }
  const row = q as Record<string, unknown>;
  return (
    <dl style={{ display: "grid", gap: 4, fontSize: 12 }}>
      <div>
        <dt className="ds-muted">{t("kyc.q.experience", "Kinh nghiệm đầu tư")}</dt>
        <dd>{String(row.experience ?? "—")}</dd>
      </div>
      <div>
        <dt className="ds-muted">{t("kyc.q.risk", "Khẩu vị rủi ro")}</dt>
        <dd>{String(row.risk_tolerance ?? "—")}</dd>
      </div>
      <div>
        <dt className="ds-muted">{t("kyc.q.source", "Nguồn tiền")}</dt>
        <dd>{String(row.source_of_funds ?? "—")}</dd>
      </div>
      <div>
        <dt className="ds-muted">{t("kyc.q.income", "Thu nhập năm")}</dt>
        <dd>{String(row.annual_income ?? "—")}</dd>
      </div>
      <div>
        <dt className="ds-muted">{t("kyc.q.professional", "NĐT chuyên nghiệp")}</dt>
        <dd>{row.professional ? t("common.yes", "Có") : t("common.no", "Không")}</dd>
      </div>
      <div>
        <dt className="ds-muted">{t("kyc.q.risks", "Hiểu rủi ro RWA")}</dt>
        <dd>{row.understands_rwa_risks ? t("common.yes", "Có") : t("common.no", "Không")}</dd>
      </div>
    </dl>
  );
}

function SelfieThumb({ kycId, enabled }: { kycId: number; enabled?: boolean }) {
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
  return <img src={url} alt="selfie" style={{ maxWidth: 160, maxHeight: 160, borderRadius: 8, objectFit: "cover" }} />;
}

function KycQueue({ t }: { t: (k: string, f?: string) => string }) {
  const { notify, fail } = useShell();
  const pending = useData(api.pendingKyc, fail);
  const { busy, run } = useBusy();
  const [foreign, setForeign] = useState<Record<number, boolean>>({});
  const [tier, setTier] = useState<Record<number, 1 | 2>>({});
  const [revealed, setRevealed] = useState<Record<number, string>>({});

  const chosen = (id: number, stored?: boolean | null) => (id in foreign ? foreign[id] : (stored ?? undefined));
  const chosenTier = (id: number) => tier[id] ?? 1;

  return (
    <section className="ds-panel" aria-label={t("kyc.review.queue", "Hàng đợi KYC")}>
      <div className="ds-panel-body">
        <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 12, display: "flex", gap: 8, alignItems: "center" }}>
        {t("kyc.review.queue", "Hàng đợi KYC")}
        {pending.data && pending.data.length > 0 ? <Tag tone="action">{pending.data.length}</Tag> : null}
      </h2>
      {!pending.data ? (
        <p className="ds-empty">{t("common.loading", "Đang tải…")}</p>
      ) : pending.data.length === 0 ? (
        <p className="ds-empty">{t("kyc.review.empty", "Không có hồ sơ KYC chờ duyệt")}</p>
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
                      {k.user?.username} · {k.user?.address ? shortAddr(k.user.address) : ""} · CCCD{" "}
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
                          {t("kyc.review.reveal", "Xem CCCD")}
                        </button>
                      )}
                    </div>
                    {k.ocr && (
                      <div style={{ marginTop: 8, fontSize: 12 }} className="ds-muted">
                        OCR {k.ocr.engine} · {k.ocr.confidence.toFixed(0)}%
                        {k.ocr.qr_ok ? " · QR" : ""}
                        {k.ocr.mrz_ok ? " · MRZ" : ""}
                        {(k.ocr.warnings || []).length > 0 && (
                          <ul style={{ color: "var(--ds-red, #AD2417)", marginTop: 4 }}>
                            {k.ocr.warnings.map((w) => (
                              <li key={w.code}>{w.message}</li>
                            ))}
                          </ul>
                        )}
                      </div>
                    )}
                    <div style={{ marginTop: 12 }}>
                      <div className="ds-muted" style={{ fontSize: 12, marginBottom: 4 }}>
                        {t("kyc.review.questionnaire", "Bảng hỏi nhà đầu tư")}
                      </div>
                      <QuestionnaireBlock q={k.questionnaire} t={t} />
                    </div>
                  </div>
                  <div style={{ textAlign: "right" }}>
                    <div className="ds-muted" style={{ fontSize: 12, marginBottom: 4 }}>
                      {t("kyc.review.selfie", "Selfie")}
                    </div>
                    <SelfieThumb kycId={k.id} enabled={Boolean(k.has_selfie)} />
                    {!k.has_selfie && <div className="ds-muted">{t("kyc.review.noSelfie", "Không có selfie")}</div>}
                    {k.selfie_sha256 && (
                      <div className="mono ds-muted" style={{ fontSize: 10, maxWidth: 160, wordBreak: "break-all", marginTop: 4 }}>
                        {k.selfie_sha256.slice(0, 16)}…
                      </div>
                    )}
                  </div>
                </div>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 12, alignItems: "center" }}>
                  <select
                    className="ds-input"
                    style={{ width: "auto" }}
                    aria-label={t("kyc.review.nationality", "Quốc tịch")}
                    value={f === undefined ? "" : f ? "1" : "0"}
                    onChange={(e) => setForeign((m) => ({ ...m, [k.id]: e.target.value === "1" }))}
                  >
                    <option value="" disabled>
                      {t("kyc.review.pickNat", "Chọn quốc tịch")}
                    </option>
                    <option value="0">{t("kyc.residency.vn", "Việt Nam")}</option>
                    <option value="1">{t("kyc.residency.foreignShort", "Nước ngoài")}</option>
                  </select>
                  <select
                    className="ds-input"
                    style={{ width: "auto" }}
                    aria-label={t("kyc.review.tier", "Bậc KYC")}
                    value={chosenTier(k.id)}
                    onChange={(e) => setTier((m) => ({ ...m, [k.id]: Number(e.target.value) as 1 | 2 }))}
                  >
                    <option value={1}>{t("kyc.tier.1", "Bậc 1 — phổ thông")}</option>
                    <option value={2}>{t("kyc.tier.2", "Bậc 2 — chuyên nghiệp")}</option>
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
                          notify(t("kyc.review.approved", "Đã duyệt KYC"));
                          await pending.reload();
                        } catch (err) {
                          fail(err);
                        }
                      });
                    }}
                  >
                    {t("kyc.review.approve", "Duyệt")}
                  </button>
                  <button
                    type="button"
                    className="ds-btn ds-btn-danger ds-btn-sm"
                    disabled={busy === `no-${k.id}`}
                    onClick={() =>
                      void run(`no-${k.id}`, async () => {
                        try {
                          await api.rejectKyc(k.id);
                          notify(t("kyc.review.rejected", "Đã từ chối KYC"));
                          await pending.reload();
                        } catch (err) {
                          fail(err);
                        }
                      })
                    }
                  >
                    {t("kyc.review.reject", "Từ chối")}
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

function LinkedWalletsQueue({
  t,
  onChanged,
}: {
  t: (k: string, f?: string) => string;
  onChanged?: () => void;
}) {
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
    if (status === "approving") return t("linkedWallets.status.approving", "Đang đăng ký on-chain");
    if (status === "approved") return t("linkedWallets.status.approved", "Đã liên kết");
    if (status === "unlinking") return t("linkedWallets.status.unlinking", "Đang gỡ liên kết");
    if (status === "rejected") return t("linkedWallets.status.rejected", "Đã từ chối");
    if (status === "unlinked") return t("linkedWallets.status.unlinked", "Đã gỡ liên kết");
    return t("linkedWallets.status.pending", "Chờ Compliance duyệt");
  }

  return (
    <section className="ds-panel" aria-label={t("linkedWallets.queue.title", "Hàng đợi liên kết nhiều ví")}>
      <div className="ds-panel-body">
        <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: 12, marginBottom: 12 }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, display: "flex", gap: 8, alignItems: "center" }}>
          {t("linkedWallets.queue.title", "Hàng đợi liên kết nhiều ví")}
          {filter === "pending" && items && items.length > 0 ? <Tag tone="action">{items.length}</Tag> : null}
        </h2>
        <div className="ds-filter" role="group" aria-label={t("linkedWallets.queue.title", "Hàng đợi liên kết nhiều ví")}>
          <button type="button" aria-pressed={filter === "pending"} onClick={() => setFilter("pending")}>
            {t("linkedWallets.queue.filterPending", "Chờ duyệt")}
          </button>
          <button type="button" aria-pressed={filter === "approved"} onClick={() => setFilter("approved")}>
            {t("linkedWallets.queue.filterApproved", "Đã liên kết")}
          </button>
          <button type="button" aria-pressed={filter === "all"} onClick={() => setFilter("all")}>
            {t("linkedWallets.queue.filterAll", "Tất cả")}
          </button>
        </div>
      </div>

      {!items ? (
        <p className="ds-empty">{t("common.loading", "Đang tải…")}</p>
      ) : items.length === 0 ? (
        <p className="ds-empty">{t("linkedWallets.queue.empty", "Không có yêu cầu liên kết ví nào.")}</p>
      ) : (
        <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: 16 }}>
          {items.map((w: LinkedWallet) => (
            <li key={w.id} style={{ borderTop: "1px solid var(--ds-line)", paddingTop: 14 }}>
              <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: 8 }}>
                <div>
                  <div style={{ fontWeight: 600 }}>
                    {w.user?.display_name || `User #${w.user_id}`}{" "}
                    <span className="ds-muted" style={{ fontWeight: 400 }}>
                      ({w.user?.username || w.user_id})
                    </span>
                  </div>
                  <div className="ds-muted" style={{ fontSize: 12, marginTop: 2 }}>
                    {t("linkedWallets.primary", "Ví chính")}:{" "}
                    <span className="mono">{w.user?.address ? shortAddr(w.user.address) : "—"}</span> ·{" "}
                    {t("linkedWallets.field.address", "Ví mới")}:{" "}
                    <span className="mono">{w.address}</span>
                    {w.label ? ` · ${w.label}` : ""}
                  </div>
                  <div className="ds-muted" style={{ fontSize: 12, marginTop: 2 }}>
                    ONCHAINID: <span className="mono">{w.identity || "—"}</span> ·{" "}
                    {isoTime(w.created_at)}
                    {w.tx_hash ? ` · tx ${shortAddr(w.tx_hash)}` : ""}
                    {w.unlink_tx_hash ? ` · unlink ${shortAddr(w.unlink_tx_hash)}` : ""}
                  </div>
                  <div className="mono ds-muted" style={{ fontSize: 11, marginTop: 4 }}>
                    sig: {w.signature_preview}
                  </div>
                  {w.review_note && (
                    <div className="ds-muted" style={{ fontSize: 12, marginTop: 2 }}>
                      {t("linkedWallets.queue.note", "Ghi chú")}: {w.review_note}
                    </div>
                  )}
                </div>
                <Tag tone={WALLET_TONE[w.status]}>{statusText(w.status)}</Tag>
              </div>

              {(w.status === "pending" || w.status === "approving" || w.status === "approved" || w.status === "unlinking") && (
                <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 10, alignItems: "center" }}>
                  {w.status !== "approving" && (
                    <input
                      className="ds-input"
                      style={{ maxWidth: 280 }}
                      placeholder={t("linkedWallets.queue.reasonPlaceholder", "Lý do từ chối / gỡ liên kết (tuỳ chọn)")}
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
                              notify(t("linkedWallets.queue.approved", "Đã duyệt và đăng ký ví phụ lên ONCHAINID"));
                              await loadRows();
                              onChanged?.();
                            } catch (err) {
                              fail(err);
                            }
                          })
                        }
                      >
                        {w.status === "approving"
                          ? t("linkedWallets.queue.retryApprove", "Đối soát / Thử lại duyệt")
                          : t("linkedWallets.queue.approve", "Duyệt & đăng ký ONCHAINID")}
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
                                notify(t("linkedWallets.queue.rejected", "Đã từ chối yêu cầu liên kết ví"));
                                await loadRows();
                                onChanged?.();
                              } catch (err) {
                                fail(err);
                              }
                            })
                          }
                        >
                          {t("linkedWallets.queue.reject", "Từ chối")}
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
                            notify(t("linkedWallets.queue.unlinked", "Đã gỡ liên kết ví khỏi ONCHAINID"));
                            await loadRows();
                            onChanged?.();
                          } catch (err) {
                            fail(err);
                          }
                        })
                      }
                    >
                      {w.status === "unlinking"
                        ? t("linkedWallets.queue.retryUnlink", "Đối soát / Thử lại gỡ")
                        : t("linkedWallets.queue.unlink", "Gỡ liên kết")}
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
    return { waiting: waiting.length, oldestDays: Math.floor(oldest / DAY), issuer: rows.filter((d) => d.state === "needs_info").length };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [all, role]);

  const states = TABS.find((t) => t.key === tab)!.states as readonly string[];
  const rows = (all ?? []).filter((d) => states.includes(d.state)).sort((a, b) => age(b.updated_at) - age(a.updated_at));

  return (
    <>
      <PageHead title={role === "admin" ? "Duyệt niêm yết" : t("kyc.review.title", "Duyệt hồ sơ & KYC")} />
      {role === "compliance" && (
        <div className="ds-filter" role="group" aria-label={t("kyc.review.queues", "Hàng đợi")} style={{ marginBottom: 20 }}>
          <button type="button" aria-pressed={queue === "kyc"} onClick={() => setQueue("kyc")}>
            {t("kyc.review.queue", "Hàng đợi KYC")}
          </button>
          <button type="button" aria-pressed={queue === "wallets"} onClick={() => setQueue("wallets")}>
            {t("linkedWallets.queue.tab", "Ví liên kết")}
            {pendingWalletCount > 0 ? <span className="num">{pendingWalletCount}</span> : null}
          </button>
          <button type="button" aria-pressed={queue === "dossiers"} onClick={() => setQueue("dossiers")}>
            {t("kyc.review.dossiers", "Hồ sơ tài sản")}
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
              <dt>Chờ bạn xử lý</dt>
              <dd>{all ? n0(figures.waiting) : "—"}</dd>
            </div>
            <div>
              <dt>Chờ lâu nhất</dt>
              <dd style={figures.oldestDays >= 3 ? { color: "var(--ds-amber)" } : undefined}>
                {all && figures.waiting ? n0(figures.oldestDays) : "—"}
                <small>ngày</small>
              </dd>
            </div>
            <div>
              <dt>Chờ issuer bổ sung</dt>
              <dd>{all ? n0(figures.issuer) : "—"}</dd>
            </div>
          </dl>
          <section className="ds-panel" aria-label="Hàng đợi hồ sơ">
            <div className="ds-filter" role="group" aria-label="Lọc theo bước">
              {TABS.map((tb) => (
                <button key={tb.key} type="button" aria-pressed={tab === tb.key} onClick={() => setTab(tb.key)}>
                  {tb.label}
                  <span className="num">{(all ?? []).filter((d) => (tb.states as readonly string[]).includes(d.state)).length}</span>
                </button>
              ))}
            </div>
            {all == null ? (
              <p className="ds-empty">Đang tải hồ sơ…</p>
            ) : rows.length === 0 ? (
              <p className="ds-empty">Không có hồ sơ nào ở bước này.</p>
            ) : (
              <table className="ds-table">
                <thead>
                  <tr>
                    <th>Tài sản</th>
                    <th>Trạng thái</th>
                    <th>Tiến trình</th>
                    <th className="r">Tổng cung</th>
                    <th>Cập nhật</th>
                    <th>
                      <span className="sr-only">Hành động</span>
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
                          <div className="ds-parcel">{d.certificate_no ? `GCN ${d.certificate_no}` : "Chưa có GCN"}</div>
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
                              <Tag tone="action">{days} ngày</Tag>
                            </>
                          )}
                        </td>
                        <td className="r">
                          <Link href={`/dashboard/dossiers/${d.id}`} className={`ds-btn ds-btn-sm ${mine.includes(d.state) ? "ds-btn-primary" : "ds-btn-secondary"}`}>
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
