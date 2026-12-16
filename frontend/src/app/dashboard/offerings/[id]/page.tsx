"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Button, CapBar, Field, Tag } from "@/components/ds/primitives";
import {
  AssetStateTag,
  LEGAL_ITEMS,
  Notice,
  OfferingStateTag,
  PageHead,
  Timeline,
  musdc,
  n0,
} from "@/components/ds/workflow";
import { usePaymentOtp } from "@/components/ui/PaymentOtpModal";
import { useLanguage } from "@/context/LanguageContext";
import { api, type OfferingView, type TransitionRow } from "@/lib/api";
import { isoTime, shortAddr } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

const POSITION_TONE: Record<string, "neutral" | "review" | "good" | "action" | "legal"> = {
  Escrowed: "review",
  Held: "action",
  Allocated: "good",
  Refunded: "neutral",
};

function OfferingPage() {
  const { id } = useParams<{ id: string }>();
  const oid = Number(id);
  const validOid = Number.isInteger(oid) && oid > 0;
  const { role, notify, fail, refreshUsdc } = useShell();
  const { t, lang } = useLanguage();
  const locale = lang === "en" ? "en-US" : "vi-VN";
  const { busy, run } = useBusy();
  const otp = usePaymentOtp();
  const view = useData(
    () => (validOid ? api.offering(oid) : Promise.reject(new Error(t("trading.offering.invalidId")))),
    fail,
    id,
  );
  const canSeeTimeline = ["issuer", "compliance", "admin", "auditor"].includes(role);
  const canOperate = ["issuer", "compliance", "admin"].includes(role);
  const timeline = useData<TransitionRow[] | null>(
    () => (validOid && canSeeTimeline ? api.wfOffering(oid).then((w) => w.timeline) : Promise.resolve(null)),
    () => undefined,
    id,
  );
  const [qty, setQty] = useState("");
  const [selectedWallet, setSelectedWallet] = useState("");
  const o = view.data;
  const effectiveWallet = o?.linked_wallets?.some((w) => w.address === selectedWallet)
    ? selectedWallet
    : (o?.linked_wallets?.[0]?.address ?? "");

  if (!validOid) return <p className="ds-empty">{t("trading.offering.invalidId")}</p>;
  if (!o) return <p className="ds-empty">{t("trading.offering.loading")}</p>;

  const price = Number(o.price_raw) / 1e6;
  const tokensWanted = Math.max(0, Math.floor(Number(qty) || 0));
  const cost = tokensWanted * price;
  const fee = (cost * o.fee_bps) / 10000;
  const remainingHardCap = Math.max(0, o.hard_cap_tokens - o.sold_tokens);
  const soldOut = remainingHardCap <= 0;
  const maxBuy = o.eligibility ? Math.min(o.eligibility.remaining_tokens, remainingHardCap) : remainingHardCap;
  const minRequired =
    remainingHardCap > 0 && remainingHardCap < o.min_purchase_tokens ? remainingHardCap : o.min_purchase_tokens;
  const raised = (o.sold_tokens * Number(o.price_raw)) / 1e6;
  const pos = o.position;
  const elig = o.eligibility;
  const hasAllocated =
    pos?.state === "Allocated" || Boolean(o.positions_by_wallet?.some((p) => p.state === "Allocated"));

  const after = async (msg: string) => {
    notify(msg);
    await Promise.all([view.reload(), timeline.reload()]);
    void refreshUsdc?.();
  };
  const act = (key: string, fn: () => Promise<unknown>, msg: string) =>
    void run(key, async () => {
      try {
        await fn();
        await after(msg);
      } catch (err) {
        fail(err);
      }
    });

  function subscribe() {
    const amount = String(tokensWanted);
    const acting = effectiveWallet || undefined;
    void run("subscribe", async () => {
      try {
        await otp.guard({ tx_type: "OFFERING_SUBSCRIBE", target_id: oid, amount }, async (answer) => {
          await api.subscribeOffering(oid, amount, answer, acting);
          setQty("");
          await after(t("trading.offering.subscribedOk", { qty: n0(tokensWanted) }));
        });
      } catch (err) {
        fail(err);
      }
    });
  }

  const checklist = LEGAL_ITEMS.map((i) => ({
    key: i.key,
    label: t(`trading.legalItem.${i.key}`, i.label),
    passed: !!o.legal_checklist?.[i.key]?.passed,
    note: o.legal_checklist?.[i.key]?.note,
  }));
  const subtype = t(`trading.subtype.${o.subtype}`, o.subtype);
  const posLabel = (state: string) => t(`trading.offering.pos.${state}`, state);

  return (
    <>
      <PageHead
        crumbs={
          <>
            <Link href="/dashboard/offerings">{t("trading.offerings.title")}</Link> / {o.title}
          </>
        }
        tags={
          <>
            <AssetStateTag state={o.state === "settled" ? "operating" : "offering"} />
            <OfferingStateTag state={o.state} />
            {o.foreign_only && <Tag tone="review">{t("asset.nq05Badge")}</Tag>}
          </>
        }
        title={o.title}
        sub={`${o.address}. ${subtype}${o.area_m2 ? ` ${n0(o.area_m2)} m²` : ""}${o.spv_name ? t("trading.offering.spvOwnedBy", { spv: o.spv_name }) : ""}.`}
      />

      <div className="ds-split">
        <div className="ds-stack" style={{ gap: 28 }}>
          <dl className="ds-figures" style={{ margin: 0 }}>
            <div>
              <dt>{t("trading.offering.fig.valuation")}</dt>
              <dd>
                {musdc(o.valuation_raw)}
                <small>mUSDC</small>
              </dd>
            </div>
            <div>
              <dt>{t("trading.offering.fig.price")}</dt>
              <dd>
                {musdc(o.price_raw)}
                <small>{t("trading.perTokenUnit")}</small>
              </dd>
            </div>
            <div>
              <dt>{t("trading.offering.fig.maxSupply")}</dt>
              <dd>
                {n0(o.max_supply_tokens)}
                <small>token</small>
              </dd>
            </div>
            <div>
              <dt>{t("trading.offering.fig.investors")}</dt>
              <dd>{n0(o.investor_count)}</dd>
            </div>
          </dl>

          <section aria-labelledby="cap" className="ds-stack">
            <h2 id="cap">{t("trading.offering.progressTitle")}</h2>
            <CapBar
              raised={raised}
              softCap={(o.soft_cap_tokens * Number(o.price_raw)) / 1e6}
              hardCap={(o.hard_cap_tokens * Number(o.price_raw)) / 1e6}
            />
            <p className="ds-faint">
              {t("trading.offering.progressDetail", {
                sold: n0(o.sold_tokens),
                hard: n0(o.hard_cap_tokens),
                opens: isoTime(o.opens_at),
                closes: isoTime(o.closes_at),
              })}
            </p>
          </section>

          {o.description && (
            <section aria-labelledby="about">
              <h2 id="about" style={{ marginBottom: 8 }}>
                {t("trading.offering.aboutTitle")}
              </h2>
              <p className="ds-muted" style={{ whiteSpace: "pre-line" }}>
                {o.description}
              </p>
            </section>
          )}

          <section aria-labelledby="legal" className="ds-stack">
            <h2 id="legal">{t("trading.offering.legalTitle")}</h2>
            <div className="ds-seal">
              <div className="ds-seal-mark" aria-hidden="true" style={{ whiteSpace: "pre-line" }}>
                {t("trading.offering.sealMark")}
              </div>
              <dl className="ds-dl">
                <dt>{t("trading.offering.certNo")}</dt>
                <dd className="num">{o.certificate_no || "—"}</dd>
                <dt>{t("trading.offering.certChecksum")}</dt>
                <dd>
                  {o.certificate_sha256 ? (
                    <details className="text-xs">
                      <summary className="cursor-pointer ds-muted">{t("trading.techDetails")}</summary>
                      <div className="ds-hash mt-1 break-all">{o.certificate_sha256}</div>
                    </details>
                  ) : (
                    "—"
                  )}
                </dd>
                <dt>{t("trading.offering.ownerSpv")}</dt>
                <dd>{o.spv_name ?? "—"}</dd>
                <dt>{t("trading.offering.valuationValidUntil")}</dt>
                <dd>{isoTime(o.valuation_valid_until)}</dd>
              </dl>
            </div>
            <ul className="ds-check" aria-label={t("trading.offering.checklistAria")}>
              {checklist.map((c) => (
                <li key={c.key}>
                  <Tag tone={c.passed ? "good" : "action"}>
                    {c.passed ? t("asset.common.passed") : t("asset.common.unconfirmed")}
                  </Tag>
                  <span>
                    {c.label}
                    {c.note && <span className="block ds-faint">{c.note}</span>}
                  </span>
                </li>
              ))}
            </ul>
          </section>

          <section aria-labelledby="terms">
            <h2 id="terms" style={{ marginBottom: 12 }}>
              {t("trading.offering.termsTitle")}
            </h2>
            <div className="ds-panel">
              <table className="ds-table">
                <tbody>
                  <tr>
                    <td>{t("trading.offering.termSoftCap")}</td>
                    <td className="r num">{t("trading.tokensCount", { count: n0(o.soft_cap_tokens) })}</td>
                  </tr>
                  <tr>
                    <td>{t("trading.offering.termHardCap")}</td>
                    <td className="r num">{t("trading.tokensCount", { count: n0(o.hard_cap_tokens) })}</td>
                  </tr>
                  <tr>
                    <td>{t("trading.offering.termMinBuy")}</td>
                    <td className="r num">{t("trading.tokensCount", { count: n0(o.min_purchase_tokens) })}</td>
                  </tr>
                  <tr>
                    <td>{t("trading.offering.termKycLimits")}</td>
                    <td className="r num">
                      {n0(o.tier1_max_tokens)} / {t("trading.tokensCount", { count: n0(o.tier2_max_tokens) })}
                    </td>
                  </tr>
                  <tr>
                    <td>{t("trading.offering.termPlatformFee")}</td>
                    <td className="r num">{(o.fee_bps / 100).toLocaleString(locale)}%</td>
                  </tr>
                  <tr>
                    <td>{t("trading.offering.termRetained")}</td>
                    <td className="r num">
                      {t("trading.offering.termRetainedValue", {
                        tokens: n0(o.retained_tokens),
                        days: n0(o.retained_lockup_days),
                      })}
                    </td>
                  </tr>
                  <tr>
                    <td>{t("trading.offering.termToken")}</td>
                    <td className="r num">{o.symbol ?? "—"}</td>
                  </tr>
                </tbody>
              </table>
              {(o.token_address || o.chain_offering_id != null) && (
                <div className="border-t border-[var(--ds-line)] px-4 py-2.5 text-xs ds-faint">
                  <details>
                    <summary className="cursor-pointer">{t("trading.techDetails")}</summary>
                    <div className="mt-1.5 space-y-1">
                      {o.token_address && (
                        <div className="ds-hash" title={o.token_address}>
                          {t("trading.contractLabel")}: {shortAddr(o.token_address)}
                        </div>
                      )}
                      {o.chain_offering_id != null && (
                        <div className="num">
                          {t("trading.offering.termOfferingId")}: #{o.chain_offering_id}
                        </div>
                      )}
                    </div>
                  </details>
                </div>
              )}
            </div>
          </section>

          {canSeeTimeline && timeline.data && (
            <section aria-labelledby="tl" className="ds-panel">
              <div className="ds-panel-head">
                <h2 id="tl">{t("trading.offering.timelineTitle")}</h2>
              </div>
              <div className="ds-panel-body">
                <Timeline rows={timeline.data} entity="offering" />
              </div>
            </section>
          )}
        </div>

        <aside className="ds-panel ds-sticky ds-buybox" aria-labelledby="box">
          {role === "investor" ? (
            <>
              <div className="ds-panel-head">
                <h2 id="box">{t("trading.offering.subscribeBoxTitle")}</h2>
                <OfferingStateTag state={o.state} />
              </div>
              <div className="ds-panel-body ds-stack">
                {o.positions_by_wallet && o.positions_by_wallet.length > 0 ? (
                  <div className="ds-stack" style={{ gap: 8 }}>
                    <strong style={{ fontSize: 13 }}>{t("offering.positionsByWallet")}</strong>
                    {o.positions_by_wallet.map((wp) => (
                      <div key={wp.address} className="ds-ok-box" style={{ display: "grid", gap: 6 }}>
                        <div className="ds-row" style={{ justifyContent: "space-between", gap: 8 }}>
                          <span className="mono" style={{ fontSize: 12 }}>
                            {shortAddr(wp.address)}
                            {wp.label ? ` (${wp.label})` : ""}
                          </span>
                          <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                            {wp.status === "unlinked" && <Tag tone="closed">{t("offering.wallet.unlinked")}</Tag>}
                            <Tag tone={POSITION_TONE[wp.state] ?? "neutral"}>{posLabel(wp.state)}</Tag>
                          </div>
                        </div>
                        <span className="num">
                          {t("trading.tokensCount", { count: n0(wp.amount_tokens) })}, {musdc(wp.paid_raw)} mUSDC
                        </span>
                        {wp.state === "Escrowed" && ["open", "paused"].includes(o.state) && (
                          <Button
                            size="sm"
                            variant="secondary"
                            disabled={busy === `cancel-${wp.address}`}
                            onClick={() =>
                              act(
                                `cancel-${wp.address}`,
                                () => api.cancelSubscription(oid, wp.address),
                                t("trading.offering.cancelOk"),
                              )
                            }
                          >
                            {busy === `cancel-${wp.address}`
                              ? t("trading.offering.cancelling")
                              : t("trading.offering.cancelBtn")}
                          </Button>
                        )}
                        {wp.state === "Escrowed" && ["failed", "cancelled"].includes(o.state) && (
                          <Button
                            size="sm"
                            variant="primary"
                            disabled={busy === `refund-${wp.address}`}
                            onClick={() =>
                              act(
                                `refund-${wp.address}`,
                                () => api.claimRefund(oid, wp.address),
                                t("trading.offering.refundOk"),
                              )
                            }
                          >
                            {busy === `refund-${wp.address}`
                              ? t("trading.offering.refunding")
                              : t("trading.offering.refundBtn")}
                          </Button>
                        )}
                      </div>
                    ))}
                  </div>
                ) : pos ? (
                  <div className="ds-ok-box" style={{ display: "grid", gap: 6 }}>
                    <div className="ds-row" style={{ justifyContent: "space-between" }}>
                      <strong>{t("trading.offering.yourPosition")}</strong>
                      <Tag tone={POSITION_TONE[pos.state] ?? "neutral"}>{posLabel(pos.state)}</Tag>
                    </div>
                    <span className="num">
                      {t("trading.tokensCount", { count: n0(pos.amount_tokens) })}, {musdc(pos.paid_raw)} mUSDC
                    </span>
                  </div>
                ) : null}
                {elig && (
                  <dl className="ds-dl">
                    <dt>{t("trading.offering.kycLabel")}</dt>
                    <dd>
                      {t("trading.offering.kycTierValue", { tier: elig.tier })}
                      {elig.foreign ? t("trading.offering.kycForeignSuffix") : ""}
                    </dd>
                    {elig.identity_subscribed_tokens != null && (
                      <>
                        <dt>{t("offering.identitySubscribed")}</dt>
                        <dd className="num">
                          {n0(elig.identity_subscribed_tokens)} /{" "}
                          {t("trading.tokensCount", { count: n0(elig.limit_tokens) })}
                        </dd>
                      </>
                    )}
                    <dt>{t("trading.offering.remainingBuyLabel")}</dt>
                    <dd className="num">{t("trading.tokensCount", { count: n0(elig.remaining_tokens) })}</dd>
                  </dl>
                )}
                {elig && !elig.eligible && (
                  <Notice tone="action">
                    {elig.reasons.join("; ")}.{" "}
                    <Link href="/dashboard/kyc">{t("trading.offering.updateKycLink")}</Link>
                  </Notice>
                )}

                {o.state === "open" && elig?.eligible && !soldOut && (
                  <>
                    {o.linked_wallets && o.linked_wallets.length > 1 && (
                      <Field id="sub-wallet" label={t("offering.wallet.select")}>
                        <select
                          id="sub-wallet"
                          className="ds-input mono"
                          value={effectiveWallet}
                          onChange={(e) => setSelectedWallet(e.target.value)}
                        >
                          {o.linked_wallets.map((w) => (
                            <option key={w.address} value={w.address}>
                              {shortAddr(w.address)}
                              {w.label ? ` — ${w.label}` : ""}
                            </option>
                          ))}
                        </select>
                      </Field>
                    )}
                    <Field
                      id="qty"
                      label={t("trading.offering.qtyLabel")}
                      hint={t("trading.offering.qtyHint", { min: n0(minRequired), max: n0(maxBuy) })}
                    >
                      <div className="ds-affix">
                        <input
                          id="qty"
                          className="ds-input num"
                          type="number"
                          inputMode="numeric"
                          min={minRequired}
                          max={maxBuy}
                          step="1"
                          value={qty}
                          onChange={(e) => setQty(e.target.value)}
                        />
                        <span>token</span>
                      </div>
                    </Field>
                    <div className="ds-cost" aria-live="polite">
                      <span className="ds-muted">{t("trading.offering.escrowCostLabel")}</span>
                      <strong>{cost.toLocaleString(locale, { maximumFractionDigits: 2 })} mUSDC</strong>
                    </div>
                    <p className="ds-faint">
                      {t("trading.offering.feeNote", {
                        fee: fee.toLocaleString(locale, { maximumFractionDigits: 2 }),
                      })}
                    </p>
                    <Button
                      variant="primary"
                      block
                      size="lg"
                      onClick={subscribe}
                      disabled={busy === "subscribe" || tokensWanted < minRequired || tokensWanted > maxBuy}
                    >
                      {busy === "subscribe"
                        ? t("trading.offering.subscribing")
                        : t("trading.offering.subscribeBtn")}
                    </Button>
                  </>
                )}
                {o.state === "scheduled" && (
                  <p className="ds-muted">{t("trading.offering.scheduledNote", { time: isoTime(o.opens_at) })}</p>
                )}
                {o.state === "paused" && <Notice tone="action">{t("trading.offering.pausedNote")}</Notice>}
                {o.state === "open" && soldOut && <p className="ds-muted">{t("trading.offering.soldOutNote")}</p>}

                {!(o.positions_by_wallet && o.positions_by_wallet.length > 0) &&
                  pos?.state === "Escrowed" &&
                  ["open", "paused"].includes(o.state) && (
                    <Button
                      variant="secondary"
                      block
                      disabled={busy === "cancel"}
                      onClick={() => act("cancel", () => api.cancelSubscription(oid), t("trading.offering.cancelOk"))}
                    >
                      {busy === "cancel" ? t("trading.offering.cancelling") : t("trading.offering.cancelBtn")}
                    </Button>
                  )}
                {!(o.positions_by_wallet && o.positions_by_wallet.length > 0) &&
                  pos?.state === "Escrowed" &&
                  ["failed", "cancelled"].includes(o.state) && (
                    <Button
                      variant="primary"
                      block
                      disabled={busy === "refund"}
                      onClick={() => act("refund", () => api.claimRefund(oid), t("trading.offering.refundOk"))}
                    >
                      {busy === "refund" ? t("trading.offering.refunding") : t("trading.offering.refundBtn")}
                    </Button>
                  )}
                {hasAllocated && o.real_estate_id && (
                  <Link className="ds-btn ds-btn-secondary ds-block" href={`/dashboard/assets/${o.real_estate_id}`}>
                    {t("trading.offering.viewOwnedAsset")}
                  </Link>
                )}
              </div>
            </>
          ) : canOperate ? (
            <OperatePanel o={o} busy={busy} act={act} />
          ) : (
            <>
              <div className="ds-panel-head">
                <h2 id="box">{t("offering.readOnlyTitle")}</h2>
                <OfferingStateTag state={o.state} />
              </div>
              <div className="ds-panel-body ds-stack">
                <dl className="ds-dl">
                  <dt>{t("trading.offering.softCapLabel")}</dt>
                  <dd>
                    {o.soft_cap_reached
                      ? t("offering.softCapReached")
                      : `${t("offering.softCapRemaining")} ${t("trading.tokensCount", { count: n0(Math.max(0, o.soft_cap_tokens - o.sold_tokens)) })}`}
                  </dd>
                  <dt>{t("trading.offering.recordStatusLabel")}</dt>
                  <dd>{o.chain_status ?? "—"}</dd>
                </dl>
                <p className="text-xs ds-muted">{t("offering.readOnlyNote")}</p>
                {canSeeTimeline && (
                  <Link className="ds-btn ds-btn-quiet" href={`/dashboard/dossiers/${o.dossier_id}`}>
                    {t("offering.openDossier")}
                  </Link>
                )}
              </div>
            </>
          )}
        </aside>
      </div>
      {otp.modal}
    </>
  );
}

function OperatePanel({
  o,
  busy,
  act,
}: {
  o: OfferingView;
  busy: string | null;
  act: (key: string, fn: () => Promise<unknown>, msg: string) => void;
}) {
  const { role } = useShell();
  const { t } = useLanguage();
  const [reason, setReason] = useState("");
  const [held, setHeld] = useState("");
  const closesMs = o.closes_at
    ? new Date(/[zZ]$|[+-]\d{2}:\d{2}$/.test(o.closes_at) ? o.closes_at : `${o.closes_at}Z`).getTime()
    : 0;
  const closed = Date.now() >= closesMs;
  const canFinalize = o.state === "open" && (closed || o.sold_tokens >= o.hard_cap_tokens);
  const isCompliance = role === "compliance";
  const canCancel = role === "issuer" || role === "compliance";
  return (
    <>
      <div className="ds-panel-head">
        <h2 id="box">{t("trading.offering.opTitle")}</h2>
        <OfferingStateTag state={o.state} />
      </div>
      <div className="ds-panel-body ds-stack">
        <dl className="ds-dl">
          <dt>{t("trading.offering.softCapLabel")}</dt>
          <dd>
            {o.soft_cap_reached
              ? t("offering.softCapReached")
              : `${t("offering.softCapRemaining")} ${t("trading.tokensCount", { count: n0(Math.max(0, o.soft_cap_tokens - o.sold_tokens)) })}`}
          </dd>
          <dt>{t("trading.offering.recordStatusLabel")}</dt>
          <dd>{o.chain_status ?? "—"}</dd>
        </dl>
        {canFinalize && (
          <Button
            variant="primary"
            block
            disabled={busy === "finalize"}
            onClick={() => act("finalize", () => api.finalizeOffering(o.id), t("trading.offering.finalizeOk"))}
          >
            {busy === "finalize"
              ? t("trading.offering.finalizing")
              : o.soft_cap_reached
                ? t("trading.offering.finalizeSuccessBtn")
                : t("trading.offering.finalizeRefundBtn")}
          </Button>
        )}
        {o.state === "paused" && <p className="ds-faint">{t("trading.offering.pausedOperateNote")}</p>}
        {o.state === "open" && !canFinalize && (
          <p className="ds-faint">{t("trading.offering.waitFinalizeNote", { time: isoTime(o.closes_at) })}</p>
        )}
        {o.state === "succeeded" && !o.settled && (
          <Button
            variant="primary"
            block
            disabled={busy === "settle"}
            onClick={() => act("settle", () => api.settleOffering(o.id), t("trading.offering.settleOk"))}
          >
            {busy === "settle" ? t("trading.offering.settling") : t("trading.offering.settleBtn")}
          </Button>
        )}
        {o.state === "settled" && (
          <div className="ds-ok-box">{t("trading.offering.settledBox", { count: n0(o.investor_count) })}</div>
        )}

        {["scheduled", "open", "paused"].includes(o.state) && (isCompliance || canCancel) && (
          <>
            <hr className="ds-rule" />
            <Field id="op-reason" label={t("trading.offering.reasonLabel")} hint={t("trading.offering.reasonHint")}>
              <textarea
                id="op-reason"
                className="ds-textarea"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            </Field>
            {isCompliance && o.state === "open" && (
              <Button
                variant="secondary"
                block
                disabled={!reason.trim() || busy === "pause"}
                onClick={() =>
                  act("pause", () => api.moveOffering(o.id, { to: "paused", reason }), t("trading.offering.pauseOk"))
                }
              >
                {t("trading.offering.pauseBtn")}
              </Button>
            )}
            {isCompliance && o.state === "paused" && (
              <Button
                variant="secondary"
                block
                disabled={busy === "resume"}
                onClick={() =>
                  act("resume", () => api.moveOffering(o.id, { to: "open", reason }), t("trading.offering.resumeOk"))
                }
              >
                {t("trading.offering.resumeBtn")}
              </Button>
            )}
            {canCancel && (
              <>
                <Button
                  variant="danger"
                  block
                  disabled={!reason.trim() || busy === "cancelled"}
                  onClick={() =>
                    window.confirm(t("trading.offering.cancelConfirm")) &&
                    act(
                      "cancelled",
                      () => api.moveOffering(o.id, { to: "cancelled", reason }),
                      t("trading.offering.cancelOfferingOk"),
                    )
                  }
                >
                  {t("trading.offering.cancelOfferingBtn")}
                </Button>
                <p className="ds-faint">{t("trading.offering.cancelOfferingHint")}</p>
              </>
            )}
          </>
        )}

        {isCompliance && ["succeeded", "settled"].includes(o.state) && (
          <>
            <hr className="ds-rule" />
            <Field id="held" label={t("trading.offering.heldLabel")} hint={t("trading.offering.heldHint")}>
              <input
                id="held"
                className="ds-input ds-hash"
                value={held}
                onChange={(e) => setHeld(e.target.value.trim())}
                placeholder="0x1234…"
                spellCheck={false}
              />
            </Field>
            <div className="ds-row">
              <Button
                size="sm"
                disabled={!/^0x[0-9a-fA-F]{40}$/.test(held) || busy === "held"}
                onClick={() =>
                  act("held", () => api.resolveHeld(o.id, held, false), t("trading.offering.heldAllocateOk"))
                }
              >
                {t("trading.offering.heldAllocateBtn")}
              </Button>
              <Button
                size="sm"
                variant="danger"
                disabled={!/^0x[0-9a-fA-F]{40}$/.test(held) || busy === "held"}
                onClick={() =>
                  act("held", () => api.resolveHeld(o.id, held, true), t("trading.offering.heldRefundOk"))
                }
              >
                {t("trading.offering.heldRefundBtn")}
              </Button>
            </div>
          </>
        )}
        <Link className="ds-btn ds-btn-quiet" href={`/dashboard/dossiers/${o.dossier_id}`}>
          {t("offering.openDossier")}
        </Link>
      </div>
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["admin", "compliance", "issuer", "investor", "property_manager", "auditor"]}>
      <OfferingPage />
    </AppShell>
  );
}
