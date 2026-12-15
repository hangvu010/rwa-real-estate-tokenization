"use client";

/*
 * Trang tài sản cho nhà đầu tư (bố cục từ bản xem trước thiết kế, dữ liệu thật từ /offerings/{id}).
 * Cột phải là khung đăng ký: điều kiện của chính người xem, chi phí, OTP và ví. Issuer / Compliance thấy
 * khung điều hành đợt (chốt, phân bổ, tạm dừng, hủy) ở cùng vị trí.
 */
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
  SUBTYPES,
  Timeline,
  musdc,
  n0,
} from "@/components/ds/workflow";
import { usePaymentOtp } from "@/components/ui/PaymentOtpModal";
import { useLanguage } from "@/context/LanguageContext";
import { api, type OfferingView, type TransitionRow } from "@/lib/api";
import { isoTime, shortAddr } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

const POSITION_LABEL: Record<string, { label: string; tone: "neutral" | "review" | "good" | "action" | "legal" }> = {
  Escrowed: { label: "Đang ký quỹ", tone: "review" },
  Held: { label: "Tạm giữ, chờ Compliance", tone: "action" },
  Allocated: { label: "Đã nhận token", tone: "good" },
  Refunded: { label: "Đã hoàn tiền", tone: "neutral" },
};

function OfferingPage() {
  const { id } = useParams<{ id: string }>();
  const oid = Number(id);
  const validOid = Number.isInteger(oid) && oid > 0;
  const { role, notify, fail, refreshUsdc } = useShell();
  const { t } = useLanguage();
  const { busy, run } = useBusy();
  const otp = usePaymentOtp();
  const view = useData(
    () => (validOid ? api.offering(oid) : Promise.reject(new Error("Mã đợt chào bán không hợp lệ"))),
    fail,
    id,
  );
  const canSeeTimeline = ["issuer", "compliance", "admin", "auditor"].includes(role);
  const canOperate = ["issuer", "compliance", "admin"].includes(role);
  const timeline = useData<(TransitionRow[]) | null>(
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

  if (!validOid) return <p className="ds-empty">Mã đợt chào bán không hợp lệ.</p>;
  if (!o) return <p className="ds-empty">Đang tải đợt chào bán…</p>;

  const price = Number(o.price_raw) / 1e6;
  const tokensWanted = Math.max(0, Math.floor(Number(qty) || 0));
  const cost = tokensWanted * price;
  const fee = (cost * o.fee_bps) / 10000;
  const remainingHardCap = Math.max(0, o.hard_cap_tokens - o.sold_tokens);
  const soldOut = remainingHardCap <= 0;
  const maxBuy = o.eligibility ? Math.min(o.eligibility.remaining_tokens, remainingHardCap) : remainingHardCap;
  const minRequired = remainingHardCap > 0 && remainingHardCap < o.min_purchase_tokens ? remainingHardCap : o.min_purchase_tokens;
  const raised = (o.sold_tokens * Number(o.price_raw)) / 1e6;
  const pos = o.position;
  const elig = o.eligibility;
  const hasAllocated = pos?.state === "Allocated" || Boolean(o.positions_by_wallet?.some((p) => p.state === "Allocated"));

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
          await after(`Đã ký quỹ đăng ký ${n0(tokensWanted)} token`);
        });
      } catch (err) {
        fail(err);
      }
    });
  }

  const checklist = LEGAL_ITEMS.map((i) => ({ ...i, passed: !!o.legal_checklist?.[i.key]?.passed, note: o.legal_checklist?.[i.key]?.note }));
  const subtype = SUBTYPES.find((s) => s.value === o.subtype)?.label ?? o.subtype;

  return (
    <>
      <PageHead
        crumbs={
          <>
            <Link href="/dashboard/offerings">Đợt chào bán</Link> / {o.title}
          </>
        }
        tags={
          <>
            <AssetStateTag state={o.state === "settled" ? "operating" : "offering"} />
            <OfferingStateTag state={o.state} />
            {o.foreign_only && <Tag tone="review">Chỉ nhà đầu tư nước ngoài</Tag>}
          </>
        }
        title={o.title}
        sub={`${o.address}. ${subtype}${o.area_m2 ? ` ${n0(o.area_m2)} m²` : ""}${o.spv_name ? `, do ${o.spv_name} đứng tên` : ""}.`}
      />

      <div className="ds-split">
        <div className="ds-stack" style={{ gap: 28 }}>
          <dl className="ds-figures" style={{ margin: 0 }}>
            <div>
              <dt>Định giá độc lập</dt>
              <dd>
                {musdc(o.valuation_raw)}
                <small>mUSDC</small>
              </dd>
            </div>
            <div>
              <dt>Giá chào bán</dt>
              <dd>
                {musdc(o.price_raw)}
                <small>mUSDC / token</small>
              </dd>
            </div>
            <div>
              <dt>Tổng cung tối đa</dt>
              <dd>
                {n0(o.max_supply_tokens)}
                <small>token</small>
              </dd>
            </div>
            <div>
              <dt>Nhà đầu tư</dt>
              <dd>{n0(o.investor_count)}</dd>
            </div>
          </dl>

          <section aria-labelledby="cap" className="ds-stack">
            <h2 id="cap">Tiến độ đăng ký</h2>
            <CapBar raised={raised} softCap={(o.soft_cap_tokens * Number(o.price_raw)) / 1e6} hardCap={(o.hard_cap_tokens * Number(o.price_raw)) / 1e6} />
            <p className="ds-faint">
              {n0(o.sold_tokens)} trên {n0(o.hard_cap_tokens)} token. Mở {isoTime(o.opens_at)}, đóng {isoTime(o.closes_at)}.
            </p>
          </section>

          {o.description && (
            <section aria-labelledby="about">
              <h2 id="about" style={{ marginBottom: 8 }}>
                Về tài sản
              </h2>
              <p className="ds-muted" style={{ whiteSpace: "pre-line" }}>
                {o.description}
              </p>
            </section>
          )}

          <section aria-labelledby="legal" className="ds-stack">
            <h2 id="legal">Pháp lý</h2>
            <div className="ds-seal">
              <div className="ds-seal-mark" aria-hidden="true">
                GCN
                <br />
                đã đối chiếu
              </div>
              <dl className="ds-dl">
                <dt>Giấy chứng nhận</dt>
                <dd className="num">{o.certificate_no || "—"}</dd>
                <dt>Mã băm bản scan</dt>
                <dd className="ds-hash">{o.certificate_sha256 || "—"}</dd>
                <dt>Người sở hữu</dt>
                <dd>{o.spv_name ?? "—"}</dd>
                <dt>Định giá còn hạn đến</dt>
                <dd>{isoTime(o.valuation_valid_until)}</dd>
              </dl>
            </div>
            <ul className="ds-check" aria-label="Kết quả thẩm định pháp lý của Compliance">
              {checklist.map((c) => (
                <li key={c.key}>
                  <Tag tone={c.passed ? "good" : "action"}>{c.passed ? "Đạt" : "Chưa xác nhận"}</Tag>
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
              Điều khoản
            </h2>
            <div className="ds-panel">
              <table className="ds-table">
                <tbody>
                  <tr>
                    <td>Soft cap, không đạt thì hoàn 100%</td>
                    <td className="r num">{n0(o.soft_cap_tokens)} token</td>
                  </tr>
                  <tr>
                    <td>Hard cap</td>
                    <td className="r num">{n0(o.hard_cap_tokens)} token</td>
                  </tr>
                  <tr>
                    <td>Mua tối thiểu</td>
                    <td className="r num">{n0(o.min_purchase_tokens)} token</td>
                  </tr>
                  <tr>
                    <td>Hạn mức KYC cấp 1, cấp 2</td>
                    <td className="r num">
                      {n0(o.tier1_max_tokens)} / {n0(o.tier2_max_tokens)} token
                    </td>
                  </tr>
                  <tr>
                    <td>Phí nền tảng, trừ vào tiền issuer nhận</td>
                    <td className="r num">{(o.fee_bps / 100).toLocaleString("vi-VN")}%</td>
                  </tr>
                  <tr>
                    <td>Issuer giữ lại, khóa chuyển nhượng</td>
                    <td className="r num">
                      {n0(o.retained_tokens)} token, {n0(o.retained_lockup_days)} ngày
                    </td>
                  </tr>
                  <tr>
                    <td>Token</td>
                    <td className="r ds-hash">
                      {o.symbol ?? "—"} {o.token_address && <span title={o.token_address}>{shortAddr(o.token_address)}</span>}
                    </td>
                  </tr>
                  <tr>
                    <td>Mã đợt trên OfferingEscrow</td>
                    <td className="r num">#{o.chain_offering_id}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>

          {canSeeTimeline && timeline.data && (
            <section aria-labelledby="tl" className="ds-panel">
              <div className="ds-panel-head">
                <h2 id="tl">Nhật ký đợt chào bán</h2>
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
                <h2 id="box">Đăng ký mua</h2>
                <OfferingStateTag state={o.state} />
              </div>
              <div className="ds-panel-body ds-stack">
                {o.positions_by_wallet && o.positions_by_wallet.length > 0 ? (
                  <div className="ds-stack" style={{ gap: 8 }}>
                    <strong style={{ fontSize: 13 }}>{t("offering.positionsByWallet", "Vị thế theo từng ví")}</strong>
                    {o.positions_by_wallet.map((wp) => (
                      <div key={wp.address} className="ds-ok-box" style={{ display: "grid", gap: 6 }}>
                        <div className="ds-row" style={{ justifyContent: "space-between", gap: 8 }}>
                          <span className="mono" style={{ fontSize: 12 }}>
                            {shortAddr(wp.address)}
                            {wp.label ? ` (${wp.label})` : ""}
                          </span>
                          <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                            {wp.status === "unlinked" && (
                              <Tag tone="closed">{t("offering.wallet.unlinked", "Đã gỡ liên kết")}</Tag>
                            )}
                            <Tag tone={POSITION_LABEL[wp.state]?.tone ?? "neutral"}>
                              {POSITION_LABEL[wp.state]?.label ?? wp.state}
                            </Tag>
                          </div>
                        </div>
                        <span className="num">
                          {n0(wp.amount_tokens)} token, {musdc(wp.paid_raw)} mUSDC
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
                                "Đã rút đăng ký, tiền đã hoàn về ví"
                              )
                            }
                          >
                            {busy === `cancel-${wp.address}` ? "Đang rút…" : "Rút đăng ký"}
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
                                "Đã nhận lại tiền ký quỹ"
                              )
                            }
                          >
                            {busy === `refund-${wp.address}` ? "Đang hoàn…" : "Nhận lại tiền ký quỹ"}
                          </Button>
                        )}
                      </div>
                    ))}
                  </div>
                ) : pos ? (
                  <div className="ds-ok-box" style={{ display: "grid", gap: 6 }}>
                    <div className="ds-row" style={{ justifyContent: "space-between" }}>
                      <strong>Vị thế của bạn</strong>
                      <Tag tone={POSITION_LABEL[pos.state]?.tone ?? "neutral"}>{POSITION_LABEL[pos.state]?.label ?? pos.state}</Tag>
                    </div>
                    <span className="num">
                      {n0(pos.amount_tokens)} token, {musdc(pos.paid_raw)} mUSDC
                    </span>
                  </div>
                ) : null}
                {elig && (
                  <dl className="ds-dl">
                    <dt>KYC</dt>
                    <dd>
                      Cấp {elig.tier}
                      {elig.foreign ? ", nước ngoài" : ""}
                    </dd>
                    {elig.identity_subscribed_tokens != null && (
                      <>
                        <dt>{t("offering.identitySubscribed", "Danh tính đã đăng ký")}</dt>
                        <dd className="num">
                          {n0(elig.identity_subscribed_tokens)} / {n0(elig.limit_tokens)} token
                        </dd>
                      </>
                    )}
                    <dt>Còn được mua</dt>
                    <dd className="num">{n0(elig.remaining_tokens)} token</dd>
                  </dl>
                )}
                {elig && !elig.eligible && (
                  <Notice tone="action">
                    {elig.reasons.join("; ")}. <Link href="/dashboard/kyc">Cập nhật KYC</Link>
                  </Notice>
                )}

                {o.state === "open" && elig?.eligible && !soldOut && (
                  <>
                    {o.linked_wallets && o.linked_wallets.length > 1 && (
                      <Field id="sub-wallet" label={t("offering.wallet.select", "Ví thực hiện đăng ký")}>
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
                    <Field id="qty" label="Số token" hint={`Tối thiểu ${n0(minRequired)}, tối đa ${n0(maxBuy)}`}>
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
                      <span className="ds-muted">Ký quỹ</span>
                      <strong>{cost.toLocaleString("vi-VN", { maximumFractionDigits: 2 })} mUSDC</strong>
                    </div>
                    <p className="ds-faint">
                      Phí nền tảng {fee.toLocaleString("vi-VN", { maximumFractionDigits: 2 })} mUSDC do issuer chịu. Rút đăng ký được tới 48 giờ trước khi đóng.
                    </p>
                    <Button
                      variant="primary"
                      block
                      size="lg"
                      onClick={subscribe}
                      disabled={busy === "subscribe" || tokensWanted < minRequired || tokensWanted > maxBuy}
                    >
                      {busy === "subscribe" ? "Đang ký quỹ…" : "Đăng ký và ký quỹ"}
                    </Button>
                  </>
                )}
                {o.state === "scheduled" && <p className="ds-muted">Nhận đăng ký từ {isoTime(o.opens_at)}.</p>}
                {o.state === "paused" && <Notice tone="action">Compliance đang tạm dừng đợt này.</Notice>}
                {o.state === "open" && soldOut && <p className="ds-muted">Đã đủ hard cap, chờ chốt đợt.</p>}

                {!(o.positions_by_wallet && o.positions_by_wallet.length > 0) && pos?.state === "Escrowed" && ["open", "paused"].includes(o.state) && (
                  <Button
                    variant="secondary"
                    block
                    disabled={busy === "cancel"}
                    onClick={() => act("cancel", () => api.cancelSubscription(oid), "Đã rút đăng ký, tiền đã hoàn về ví")}
                  >
                    {busy === "cancel" ? "Đang rút…" : "Rút đăng ký"}
                  </Button>
                )}
                {!(o.positions_by_wallet && o.positions_by_wallet.length > 0) && pos?.state === "Escrowed" && ["failed", "cancelled"].includes(o.state) && (
                  <Button
                    variant="primary"
                    block
                    disabled={busy === "refund"}
                    onClick={() => act("refund", () => api.claimRefund(oid), "Đã nhận lại tiền ký quỹ")}
                  >
                    {busy === "refund" ? "Đang hoàn…" : "Nhận lại tiền ký quỹ"}
                  </Button>
                )}
                {hasAllocated && o.real_estate_id && (
                  <Link className="ds-btn ds-btn-secondary ds-block" href={`/dashboard/assets/${o.real_estate_id}`}>
                    Xem tài sản đang nắm giữ
                  </Link>
                )}
              </div>
            </>
          ) : canOperate ? (
            <OperatePanel o={o} busy={busy} act={act} />
          ) : (
            <>
              <div className="ds-panel-head">
                <h2 id="box">{t("offering.readOnlyTitle", "Thông tin đợt chào bán")}</h2>
                <OfferingStateTag state={o.state} />
              </div>
              <div className="ds-panel-body ds-stack">
                <dl className="ds-dl">
                  <dt>Soft cap</dt>
                  <dd>
                    {o.soft_cap_reached
                      ? t("offering.softCapReached", "Đã đạt")
                      : `${t("offering.softCapRemaining", "Còn thiếu")} ${n0(Math.max(0, o.soft_cap_tokens - o.sold_tokens))} token`}
                  </dd>
                  <dt>Chain</dt>
                  <dd>{o.chain_status ?? "—"}</dd>
                </dl>
                <p className="text-xs ds-muted">
                  {t("offering.readOnlyNote", "Chế độ chỉ đọc — vai trò của bạn không có quyền điều hành hoặc đăng ký đợt chào bán.")}
                </p>
                {canSeeTimeline && (
                  <Link className="ds-btn ds-btn-quiet" href={`/dashboard/dossiers/${o.dossier_id}`}>
                    {t("offering.openDossier", "Mở hồ sơ phát hành")}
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

function OperatePanel({ o, busy, act }: {
  o: OfferingView;
  busy: string | null;
  act: (key: string, fn: () => Promise<unknown>, msg: string) => void;
}) {
  const { role } = useShell();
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
        <h2 id="box">Điều hành đợt</h2>
        <OfferingStateTag state={o.state} />
      </div>
      <div className="ds-panel-body ds-stack">
        <dl className="ds-dl">
          <dt>Soft cap</dt>
          <dd>{o.soft_cap_reached ? "Đã đạt" : `Còn thiếu ${n0(Math.max(0, o.soft_cap_tokens - o.sold_tokens))} token`}</dd>
          <dt>Chain</dt>
          <dd>{o.chain_status ?? "—"}</dd>
        </dl>
        {canFinalize && (
          <Button variant="primary" block disabled={busy === "finalize"} onClick={() => act("finalize", () => api.finalizeOffering(o.id), "Đã chốt đợt chào bán")}>
            {busy === "finalize" ? "Đang chốt…" : o.soft_cap_reached ? "Chốt đợt, đạt soft cap" : "Chốt đợt, hoàn tiền"}
          </Button>
        )}
        {o.state === "paused" && (
          <p className="ds-faint">Đợt đang tạm dừng — Compliance cần mở lại đợt trước khi chốt trên chain.</p>
        )}
        {o.state === "open" && !canFinalize && <p className="ds-faint">Chốt được sau {isoTime(o.closes_at)} hoặc khi đủ hard cap.</p>}
        {o.state === "succeeded" && !o.settled && (
          <Button variant="primary" block disabled={busy === "settle"} onClick={() => act("settle", () => api.settleOffering(o.id), "Đã phân bổ token và chuyển tiền")}>
            {busy === "settle" ? "Đang phân bổ…" : "Phân bổ token, chuyển tiền cho SPV"}
          </Button>
        )}
        {o.state === "settled" && <div className="ds-ok-box">Đã phân bổ token cho {n0(o.investor_count)} nhà đầu tư; tài sản chuyển sang vận hành.</div>}

        {["scheduled", "open", "paused"].includes(o.state) && (isCompliance || canCancel) && (
          <>
            <hr className="ds-rule" />
            <Field id="op-reason" label="Lý do" hint="Bắt buộc khi tạm dừng hoặc hủy">
              <textarea id="op-reason" className="ds-textarea" value={reason} onChange={(e) => setReason(e.target.value)} />
            </Field>
            {isCompliance && o.state === "open" && (
              <Button variant="secondary" block disabled={!reason.trim() || busy === "pause"} onClick={() => act("pause", () => api.moveOffering(o.id, { to: "paused", reason }), "Đã tạm dừng đợt")}>
                Tạm dừng đợt
              </Button>
            )}
            {isCompliance && o.state === "paused" && (
              <Button variant="secondary" block disabled={busy === "resume"} onClick={() => act("resume", () => api.moveOffering(o.id, { to: "open", reason }), "Đã mở lại đợt")}>
                Mở lại đợt
              </Button>
            )}
            {canCancel && (
              <>
                <Button variant="danger" block disabled={!reason.trim() || busy === "cancelled"} onClick={() => window.confirm("Hủy đợt chào bán? Nhà đầu tư sẽ nhận lại toàn bộ tiền ký quỹ; không hoàn tác được.") && act("cancelled", () => api.moveOffering(o.id, { to: "cancelled", reason }), "Đã hủy đợt, nhà đầu tư nhận lại tiền")}>
                  Hủy đợt chào bán
                </Button>
                <p className="ds-faint">Hủy được tới 48 giờ trước khi đóng; nhà đầu tư tự nhận lại tiền.</p>
              </>
            )}
          </>
        )}

        {isCompliance && ["succeeded", "settled"].includes(o.state) && (
          <>
            <hr className="ds-rule" />
            <Field id="held" label="Vị thế tạm giữ" hint="Ví của nhà đầu tư mất điều kiện trước khi phân bổ">
              <input id="held" className="ds-input ds-hash" value={held} onChange={(e) => setHeld(e.target.value.trim())} placeholder="0x1234…" spellCheck={false} />
            </Field>
            <div className="ds-row">
              <Button size="sm" disabled={!/^0x[0-9a-fA-F]{40}$/.test(held) || busy === "held"} onClick={() => act("held", () => api.resolveHeld(o.id, held, false), "Đã phân bổ vị thế tạm giữ")}>
                Phân bổ
              </Button>
              <Button size="sm" variant="danger" disabled={!/^0x[0-9a-fA-F]{40}$/.test(held) || busy === "held"} onClick={() => act("held", () => api.resolveHeld(o.id, held, true), "Đã hoàn tiền vị thế tạm giữ")}>
                Hoàn tiền
              </Button>
            </div>
          </>
        )}
        <Link className="ds-btn ds-btn-quiet" href={`/dashboard/dossiers/${o.dossier_id}`}>
          Mở hồ sơ phát hành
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
