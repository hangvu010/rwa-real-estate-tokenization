"use client";

import { FormEvent, useState } from "react";
import { useLanguage } from "@/context/LanguageContext";
import { api, type CorporateActionItem } from "@/lib/api";
import { TOKEN_DECIMALS, friendlyError, toRaw, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

export function InvestorCorporateBlock({ assetId }: { assetId?: number }) {
  const { t } = useLanguage();
  const { busy, run } = useBusy();
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const mineQ = useData(() => api.myCorporateActions(), (e) => setErr(friendlyError(e)));
  const assetQ = useData(
    () => (assetId == null ? Promise.resolve([] as CorporateActionItem[]) : api.listCorporateActions(assetId)),
    (e) => setErr(friendlyError(e)),
    assetId ?? 0,
  );

  const actions = assetId != null ? (assetQ.data ?? []) : (mineQ.data ?? []);
  const buybacks = actions.filter((a) => a.kind === "buyback" && ["open", "funding", "finalized"].includes(a.status));
  const liqs = actions.filter((a) => a.kind === "liquidation" && ["open", "funding"].includes(a.status));

  async function onTender(e: FormEvent<HTMLFormElement>, id: number) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    const amountRaw = toRaw(String(fd.get("amount") || "0"), TOKEN_DECIMALS);
    setErr("");
    setMsg("");
    await run("tender", async () => {
      try {
        await api.tenderBuyback(id, amountRaw);
        setMsg(t("ca.tenderedOk", "Đã chào bán token vào đợt mua lại"));
        await Promise.all([mineQ.reload(), assetQ.reload()]);
      } catch (ex) {
        setErr(friendlyError(ex));
      }
    });
  }

  async function onClaim(id: number) {
    setErr("");
    await run("claim", async () => {
      try {
        await api.claimBuyback(id);
        setMsg(t("ca.claimedOk", "Đã nhận mUSDC từ mua lại"));
        await Promise.all([mineQ.reload(), assetQ.reload()]);
      } catch (ex) {
        setErr(friendlyError(ex));
      }
    });
  }

  async function onRedeem(e: FormEvent<HTMLFormElement>, id: number) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    const amountRaw = toRaw(String(fd.get("amount") || "0"), TOKEN_DECIMALS);
    setErr("");
    setMsg("");
    await run("redeem", async () => {
      try {
        await api.redeemLiquidation(id, amountRaw);
        setMsg(t("ca.redeemedOk", "Đã đổi token lấy tiền thanh lý"));
        await Promise.all([mineQ.reload(), assetQ.reload()]);
      } catch (ex) {
        setErr(friendlyError(ex));
      }
    });
  }

  return (
    <section className="ds-panel" aria-labelledby="ca-investor">
      <div className="ds-panel-head">
        <h2 id="ca-investor" className="text-base font-medium">
          {t("ca.investorTitle", "Chào bán lại / thanh lý")}
        </h2>
      </div>
      <div className="ds-panel-body ds-stack">
        <p className="ds-muted text-sm">
          {t(
            "ca.investorHint",
            "Chào bán token cho đề nghị mua lại của Issuer, hoặc đổi token lấy mUSDC khi tài sản thanh lý.",
          )}
        </p>
        {msg ? <p className="ds-ok text-sm">{msg}</p> : null}
        {err ? <p className="ds-bad text-sm">{err}</p> : null}

        <div>
          <h3 className="mb-2 text-sm font-medium">{t("ca.tenderTitle", "Chào bán lại cho Issuer")}</h3>
          {buybacks.length === 0 ? (
            <p className="ds-faint text-sm">{t("ca.noBuyback", "Không có đợt mua lại đang mở.")}</p>
          ) : (
            <ul className="ds-stack" style={{ gap: 10 }}>
              {buybacks.map((a) => (
                <li key={a.id} className="ds-stack rounded border border-[var(--ds-line)] p-3" style={{ gap: 8 }}>
                  <div className="text-sm">
                    #{a.id} · {usdc(a.price_per_token_raw)}/token · {t("ca.status", "Trạng thái")}: {a.status}
                    {a.my_position ? (
                      <>
                        {" "}
                        · {t("ca.myTendered", "Đã chào")}: {tokens(a.my_position.tendered_raw)} ·{" "}
                        {t("ca.myPaid", "Đã nhận")}: {usdc(a.my_position.paid_raw)}
                      </>
                    ) : null}
                  </div>
                  {a.status === "open" || a.status === "funding" ? (
                    <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => void onTender(e, a.id)}>
                      <label className="ds-field">
                        <span>{t("ca.amountTokens", "Số token")}</span>
                        <input className="ds-input num" name="amount" required inputMode="decimal" min={1} />
                      </label>
                      <button type="submit" className="ds-btn ds-btn-primary ds-btn-sm" disabled={!!busy}>
                        {t("ca.tenderBtn", "Chào bán")}
                      </button>
                    </form>
                  ) : null}
                  {a.status === "finalized" && !a.my_position?.claimed ? (
                    <button type="button" className="ds-btn ds-btn-secondary ds-btn-sm" disabled={!!busy} onClick={() => void onClaim(a.id)}>
                      {t("ca.claimBtn", "Nhận mUSDC")}
                    </button>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </div>

        <div>
          <h3 className="mb-2 text-sm font-medium">{t("ca.redeemTitle", "Đổi token lấy tiền thanh lý")}</h3>
          {liqs.length === 0 ? (
            <p className="ds-faint text-sm">{t("ca.noLiq", "Không có đợt thanh lý đang mở.")}</p>
          ) : (
            <ul className="ds-stack" style={{ gap: 10 }}>
              {liqs.map((a) => (
                <li key={a.id} className="ds-stack rounded border border-[var(--ds-line)] p-3" style={{ gap: 8 }}>
                  <div className="text-sm">
                    #{a.id} · {t("ca.funded", "Đã nạp")}: {usdc(a.funded_raw)}
                    {a.my_position?.paid_raw ? (
                      <>
                        {" "}
                        · {t("ca.myPaid", "Đã nhận")}: {usdc(a.my_position.paid_raw)}
                      </>
                    ) : null}
                  </div>
                  <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => void onRedeem(e, a.id)}>
                    <label className="ds-field">
                      <span>{t("ca.amountTokens", "Số token")}</span>
                      <input className="ds-input num" name="amount" required inputMode="decimal" min={1} />
                    </label>
                    <button type="submit" className="ds-btn ds-btn-primary ds-btn-sm" disabled={!!busy}>
                      {t("ca.redeemBtn", "Redeem")}
                    </button>
                  </form>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </section>
  );
}
