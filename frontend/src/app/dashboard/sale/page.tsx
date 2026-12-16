"use client";

import Link from "next/link";
import { FormEvent } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field, PageHeader } from "@/components/ui";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { usePaymentOtp } from "@/components/ui/PaymentOtpModal";
import { usePurchaseAck } from "@/components/ui/PurchaseAckModal";
import { useLanguage } from "@/context/LanguageContext";
import { api, type PrimarySale } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { TOKEN_DECIMALS, USDC_DECIMALS, toRaw, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { useHoldings } from "@/lib/useHoldings";

function SalePage() {
  const { user } = useAuth();
  const { role, notify, fail, refreshUsdc } = useShell();
  const { t } = useLanguage();
  const sales = useData(api.listSales, fail);
  const holdings = useHoldings(fail);
  const dossiers = useData(() => (role === "issuer" ? api.dossiers() : Promise.resolve([])), fail);
  const viaDossier = new Set((dossiers.data ?? []).map((d) => d.real_estate_id));
  const legacy = (holdings.data ?? []).filter((a) => !viaDossier.has(a.id));
  const { busy, run } = useBusy();
  const otp = usePaymentOtp();
  const ack = usePurchaseAck();
  const isIssuer = role === "issuer";
  const me = user?.address.toLowerCase();

  const rows = (sales.data ?? []).filter((s) => (isIssuer ? s.seller.toLowerCase() === me : s.open));

  function onOpen(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const fd = new FormData(form);
    void run("open", async () => {
      try {
        await api.openSale({
          asset_id: Number(fd.get("asset_id")),
          amount: toRaw(String(fd.get("amount") || ""), TOKEN_DECIMALS),
          price_per_token: toRaw(String(fd.get("price") || ""), USDC_DECIMALS),
        });
        notify(t("trading.sale.openOk"));
        form.reset();
        await Promise.all([sales.reload(), holdings.reload()]);
      } catch (err) {
        fail(err);
      }
    });
  }

  function onBuy(s: PrimarySale, e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const qty = String(new FormData(form).get("amount") || "");
    let raw: string;
    try {
      raw = toRaw(qty, TOKEN_DECIMALS);
    } catch (err) {
      fail(err);
      return;
    }
    ack.guard({ assetId: s.asset_id, amount: raw, symbol: s.symbol }, () =>
      run(`buy-${s.asset_id}`, async () => {
        try {
          await otp.guard({ tx_type: "PRIMARY_BUY", target_id: s.asset_id, amount: raw }, async (code) => {
            const res = await api.buySale(s.asset_id, raw, code);
            notify(t("trading.sale.buyOk", { qty, symbol: s.symbol, cost: usdc(res.cost) }));
            form.reset();
            await Promise.all([sales.reload(), refreshUsdc()]);
          });
        } catch (err) {
          fail(err);
        }
      })
    );
  }

  const close = (s: PrimarySale) =>
    run(`close-${s.asset_id}`, async () => {
      try {
        await api.closeSale(s.asset_id);
        notify(t("trading.sale.closeOk", { symbol: s.symbol }));
        await sales.reload();
      } catch (err) {
        fail(err);
      }
    });

  const table = (
    <Card
      title={isIssuer ? t("trading.sale.mySalesTitle") : t("trading.sale.openSalesTitle")}
      className={isIssuer ? "lg:col-span-2" : ""}
      flush
    >
      {!sales.data ? (
        <Empty>{t("trading.loading")}</Empty>
      ) : rows.length === 0 ? (
        <Empty>{t("trading.sale.empty")}</Empty>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>{t("trading.sale.colAsset")}</th>
              <th className="text-right">{t("trading.sale.colPrice")}</th>
              <th className="text-right">{t("trading.sale.colRemaining")}</th>
              {isIssuer && <th>{t("trading.sale.colStatus")}</th>}
              <th />
            </tr>
          </thead>
          <tbody>
            {rows.map((s) => (
              <tr key={s.id}>
                <td>
                  <Link className="font-medium hover:text-[var(--accent)]" href={`/dashboard/assets/${s.asset_id}`}>
                    {s.title}
                  </Link>
                  <div className="mono text-[var(--muted)]">{s.symbol}</div>
                  {s.open && s.seller_frozen && (
                    <div className="mt-1 text-xs font-medium text-[var(--danger)]">
                      {isIssuer
                        ? t("trading.sale.sellerFrozenIssuer")
                        : t("trading.sale.sellerFrozenInvestor")}
                    </div>
                  )}
                </td>
                <td className="text-right tabular-nums">{usdc(s.price_per_token)}</td>
                <td className="text-right tabular-nums">{tokens(s.inventory)}</td>
                {isIssuer && (
                  <td>
                    {s.open ? (
                      <Badge tone="ok">{t("trading.sale.statusOpen")}</Badge>
                    ) : (
                      <Badge>{t("trading.sale.statusClosed")}</Badge>
                    )}
                  </td>
                )}
                <td className="text-right">
                  {isIssuer ? (
                    s.open && (
                      <button
                        className="btn btn-danger btn-sm"
                        disabled={busy === `close-${s.asset_id}`}
                        onClick={() => void close(s)}
                      >
                        {t("trading.sale.closeBtn")}
                      </button>
                    )
                  ) : (
                    <form className="flex justify-end gap-2" onSubmit={(e) => onBuy(s, e)}>
                      <input
                        className="input w-24"
                        name="amount"
                        required
                        inputMode="decimal"
                        placeholder={t("trading.sale.qtyPlaceholder")}
                        aria-label={t("trading.sale.qtyAria")}
                      />
                      <button
                        className="btn btn-sm h-9"
                        type="submit"
                        disabled={busy === `buy-${s.asset_id}` || !!s.seller_frozen}
                      >
                        {busy === `buy-${s.asset_id}` ? "…" : t("trading.sale.buyBtn")}
                      </button>
                    </form>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );

  if (!isIssuer)
    return (
      <>
        <PageHeader title={t("trading.sale.investorTitle")} subtitle={t("trading.sale.investorSub")} />
        {table}
        {ack.modal}
        {otp.modal}
      </>
    );

  return (
    <>
      <PageHeader
        title={t("trading.sale.issuerTitle")}
        subtitle={t("trading.sale.issuerSub")}
        actions={
          <ExportCsvButton
            path="/export/sales.csv"
            filename="sales.csv"
            label={t("trading.exportCsv")}
            onError={(m) => notify(m, "err")}
          />
        }
      />
      <div className="grid items-start gap-5 lg:grid-cols-3">
        {table}
        <Card title={t("trading.sale.openCardTitle")}>
          {dossiers.data && holdings.data && legacy.length === 0 ? (
            <div className="grid gap-3 text-[13px] text-[var(--muted)]">
              <p>{t("trading.sale.noLegacyNotice")}</p>
              <Link className="btn" href="/dashboard/offerings">
                {t("trading.sale.goOfferingsBtn")}
              </Link>
            </div>
          ) : (
            <form className="grid gap-3" onSubmit={onOpen}>
              <Field label={t("trading.sale.colAsset")}>
                <select className="input" name="asset_id" required defaultValue="">
                  <option value="" disabled>
                    {t("trading.sale.selectAsset")}
                  </option>
                  {legacy.map((a) => {
                    const running = (sales.data ?? []).some((s) => s.asset_id === a.id && s.open);
                    return (
                      <option key={a.id} value={a.id} disabled={running}>
                        {running
                          ? t("trading.sale.assetOptionRunning", { title: a.title, balance: tokens(a.balance) })
                          : t("trading.sale.assetOption", { title: a.title, balance: tokens(a.balance) })}
                      </option>
                    );
                  })}
                </select>
              </Field>
              <div className="grid grid-cols-2 gap-3">
                <Field label={t("trading.asset.tokenAmountLabel")}>
                  <input className="input" name="amount" required inputMode="decimal" placeholder="1000" />
                </Field>
                <Field label={t("trading.asset.priceMusdcLabel")}>
                  <input className="input" name="price" required inputMode="decimal" placeholder="50" />
                </Field>
              </div>
              <button className="btn" type="submit" disabled={busy === "open"}>
                {busy === "open" ? t("trading.sale.opening") : t("trading.sale.openBtn")}
              </button>
            </form>
          )}
        </Card>
      </div>
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["issuer", "investor"]}>
      <SalePage />
    </AppShell>
  );
}
