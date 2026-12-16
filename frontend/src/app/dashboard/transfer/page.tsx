"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Field } from "@/components/ds/primitives";
import { PageHead } from "@/components/ds/workflow";
import { useLanguage } from "@/context/LanguageContext";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { TOKEN_DECIMALS, toRaw, tokens } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { useHoldings } from "@/lib/useHoldings";

function TransferPage() {
  const { user } = useAuth();
  const { notify, fail, config } = useShell();
  const { t } = useLanguage();
  const holdings = useHoldings(fail);
  const accounts = useData(api.accounts, fail);
  const { busy, run } = useBusy();
  const [assetId, setAssetId] = useState("");
  const owned = (holdings.data ?? []).filter((h) => BigInt(h.balance) > BigInt(0));
  const receivers = (accounts.data ?? []).filter(
    (a) =>
      (a.role_label === "issuer" || a.role_label === "investor") &&
      a.address.toLowerCase() !== user?.address.toLowerCase()
  );
  const picked = owned.find((a) => String(a.id) === assetId);
  const p2pOn = config?.p2p_transfer_enabled === true;

  function onSend(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!p2pOn) return;
    const form = e.currentTarget;
    const fd = new FormData(form);
    const qty = String(fd.get("amount") || "");
    const to = receivers.find((r) => r.address === fd.get("to"));
    void run("send", async () => {
      try {
        await api.transfer(Number(assetId), { to: String(fd.get("to")), amount: toRaw(qty, TOKEN_DECIMALS) });
        notify(
          t("trading.transfer.sentOk", {
            qty,
            symbol: picked?.symbol ?? "",
            recipient: to?.display_name ?? "",
          })
        );
        form.reset();
        await holdings.reload();
      } catch (err) {
        fail(err);
      }
    });
  }

  if (config == null) {
    return (
      <>
        <PageHead title={t("trading.transfer.title")} sub={t("trading.transfer.loadingConfig")} />
        <p className="ds-empty">{t("trading.loading")}</p>
      </>
    );
  }

  if (!p2pOn) {
    return (
      <>
        <PageHead title={t("trading.transfer.title")} sub={t("trading.transfer.disabledSub")} />
        <section className="ds-panel" style={{ padding: 20 }}>
          <p className="ds-empty" style={{ marginBottom: 16 }}>
            {t("trading.transfer.disabledNotice")}
          </p>
          <Link href="/dashboard/trading" className="ds-btn ds-btn-primary">
            {t("trading.transfer.goTrading")}
          </Link>
        </section>
      </>
    );
  }

  return (
    <>
      <PageHead title={t("trading.transfer.title")} sub={t("trading.transfer.enabledSub")} />
      <div className="ds-split">
        <section className="ds-panel" aria-labelledby="wallet-h">
          <div className="ds-panel-head">
            <h2 id="wallet-h">{t("trading.transfer.walletTokensTitle")}</h2>
          </div>
          {holdings.data == null ? (
            <p className="ds-empty">{t("trading.transfer.loadingBalances")}</p>
          ) : owned.length === 0 ? (
            <p className="ds-empty">{t("trading.transfer.emptyWallet")}</p>
          ) : (
            <table className="ds-table">
              <thead>
                <tr>
                  <th>{t("trading.transfer.colAsset")}</th>
                  <th className="r">{t("trading.transfer.colBalance")}</th>
                  <th className="r">{t("trading.transfer.colTransferable")}</th>
                  <th className="r">{t("trading.transfer.colLocked")}</th>
                  <th>
                    <span className="sr-only">{t("trading.transfer.colSelectSr")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {owned.map((a) => {
                  const locked = BigInt(a.balance) - BigInt(a.transferable);
                  return (
                    <tr key={a.id} aria-selected={String(a.id) === assetId}>
                      <td>
                        <div className="ds-asset-name">{a.title}</div>
                        <div className="ds-parcel">{a.symbol}</div>
                      </td>
                      <td className="r num">{tokens(a.balance)}</td>
                      <td className="r num">{tokens(a.transferable)}</td>
                      <td className="r num">
                        {locked > BigInt(0) ? tokens(locked.toString()) : <span className="ds-faint">0</span>}
                      </td>
                      <td className="r">
                        <button
                          type="button"
                          className="ds-btn ds-btn-secondary ds-btn-sm"
                          aria-pressed={String(a.id) === assetId}
                          onClick={() => setAssetId(String(a.id))}
                        >
                          {t("trading.transfer.selectBtn")}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </section>

        <aside className="ds-panel ds-sticky" aria-labelledby="send-h">
          <div className="ds-panel-head">
            <h2 id="send-h">{t("trading.transfer.formTitle")}</h2>
          </div>
          <form className="ds-stack" style={{ padding: 20 }} onSubmit={onSend}>
            <Field id="t-asset" label={t("trading.transfer.assetField")}>
              <select
                id="t-asset"
                className="ds-input"
                name="asset_id"
                required
                value={assetId}
                onChange={(e) => setAssetId(e.target.value)}
              >
                <option value="" disabled>
                  {owned.length ? t("trading.transfer.pickAsset") : t("trading.transfer.noTokens")}
                </option>
                {owned.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.title} · {a.symbol}
                  </option>
                ))}
              </select>
            </Field>
            <Field id="t-to" label={t("trading.transfer.recipientField")} hint={t("trading.transfer.recipientHint")}>
              <select id="t-to" className="ds-input" name="to" required defaultValue="">
                <option value="" disabled>
                  {t("trading.transfer.pickWallet")}
                </option>
                {receivers.map((a) => (
                  <option key={a.id} value={a.address}>
                    {a.display_name} · {t(`trading.role.${a.role_label}`, a.role_label)}
                  </option>
                ))}
              </select>
            </Field>
            <Field
              id="t-amount"
              label={t("trading.transfer.amountField")}
              hint={
                picked
                  ? t("trading.transfer.maxHint", {
                      amount: tokens(picked.transferable),
                      symbol: picked.symbol,
                    })
                  : undefined
              }
            >
              <input id="t-amount" className="ds-input num" name="amount" required inputMode="decimal" placeholder="10" />
            </Field>
            <button className="ds-btn ds-btn-primary ds-block" type="submit" disabled={busy === "send" || !picked}>
              {busy === "send" ? t("trading.transfer.sending") : t("trading.transfer.submitBtn")}
            </button>
          </form>
        </aside>
      </div>
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["issuer", "investor"]}>
      <TransferPage />
    </AppShell>
  );
}
