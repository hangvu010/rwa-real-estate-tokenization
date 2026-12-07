"use client";

import Link from "next/link";
import { FormEvent } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field, PageHeader } from "@/components/ui";
import { api, type PrimarySale } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { TOKEN_DECIMALS, USDC_DECIMALS, toRaw, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { useHoldings } from "@/lib/useHoldings";
import { usePaymentOtp } from "@/components/ui/PaymentOtpModal";
import { usePurchaseAck } from "@/components/ui/PurchaseAckModal";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";

function SalePage() {
  const { user } = useAuth();
  const { role, notify, fail, refreshUsdc } = useShell();
  const sales = useData(api.listSales, fail);
  const holdings = useHoldings(fail);
  // Assets issued through a P0 dossier sell only through their offering (OfferingEscrow); the backend refuses
  // them here too. Only tokens issued before the dossier flow can be sold directly from this page.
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
        notify("Đã mở đợt bán");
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
    // Step 1: EIP-712 PurchaseAck (read the signed deed). Step 2: OTP + payment.
    ack.guard({ assetId: s.asset_id, amount: raw, symbol: s.symbol }, () =>
      run(`buy-${s.asset_id}`, async () => {
        try {
          await otp.guard({ tx_type: "PRIMARY_BUY", target_id: s.asset_id, amount: raw }, async (code) => {
            const res = await api.buySale(s.asset_id, raw, code);
            notify(`Đã mua ${qty} ${s.symbol} · ${usdc(res.cost)}`);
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
        notify(`Đã đóng đợt bán ${s.symbol}`);
        await sales.reload();
      } catch (err) {
        fail(err);
      }
    });

  const table = (
    <Card title={isIssuer ? "Đợt bán của bạn" : "Đang mở bán"} className={isIssuer ? "lg:col-span-2" : ""} flush>
      {!sales.data ? (
        <Empty>Đang tải…</Empty>
      ) : rows.length === 0 ? (
        <Empty>Chưa có đợt bán</Empty>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Tài sản</th>
              <th className="text-right">Giá / token</th>
              <th className="text-right">Còn lại</th>
              {isIssuer && <th>Trạng thái</th>}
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
                        ? "Ví của bạn đang bị đóng băng với tài sản này: nhà đầu tư không mua được cho đến khi bộ phận tuân thủ mở băng."
                        : "Ví bên bán đang bị đóng băng: tạm thời không mua được đợt bán này."}
                    </div>
                  )}
                </td>
                <td className="text-right tabular-nums">{usdc(s.price_per_token)}</td>
                <td className="text-right tabular-nums">{tokens(s.inventory)}</td>
                {isIssuer && <td>{s.open ? <Badge tone="ok">Đang mở</Badge> : <Badge>Đã đóng</Badge>}</td>}
                <td className="text-right">
                  {isIssuer ? (
                    s.open && (
                      <button
                        className="btn btn-danger btn-sm"
                        disabled={busy === `close-${s.asset_id}`}
                        onClick={() => void close(s)}
                      >
                        Đóng
                      </button>
                    )
                  ) : (
                    <form className="flex justify-end gap-2" onSubmit={(e) => onBuy(s, e)}>
                      <input
                        className="input w-24"
                        name="amount"
                        required
                        inputMode="decimal"
                        placeholder="Số lượng"
                        aria-label="Số lượng mua"
                      />
                      <button
                        className="btn btn-sm h-9"
                        type="submit"
                        disabled={busy === `buy-${s.asset_id}` || !!s.seller_frozen}
                      >
                        {busy === `buy-${s.asset_id}` ? "…" : "Mua"}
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
        <PageHeader title="Mua sơ cấp" subtitle="Mua token trực tiếp từ đơn vị phát hành bằng mUSDC (allowance, không escrow)." />
        {table}
        {ack.modal}
        {otp.modal}
      </>
    );

  return (
    <>
      <PageHeader
        title="Bán sơ cấp (tài sản cũ)"
        subtitle="Chỉ cho token phát hành trước quy trình hồ sơ: nhà đầu tư trả mUSDC, token chuyển thẳng từ ví phát hành. Tài sản mới bán qua Đợt chào bán có ký quỹ."
        actions={<ExportCsvButton path="/export/sales.csv" filename="sales.csv" onError={(m) => notify(m, "err")} />}
      />
      <div className="grid items-start gap-5 lg:grid-cols-3">
        {table}
        <Card title="Mở đợt bán">
          {dossiers.data && holdings.data && legacy.length === 0 ? (
            <div className="grid gap-3 text-[13px] text-[var(--muted)]">
              <p>Bạn không có token cũ nào để bán trực tiếp. Tài sản phát hành qua hồ sơ được bán qua đợt chào bán có soft cap và hoàn tiền.</p>
              <Link className="btn" href="/dashboard/offerings">
                Mở Đợt chào bán
              </Link>
            </div>
          ) : (
          <form className="grid gap-3" onSubmit={onOpen}>
            <Field label="Tài sản">
              <select className="input" name="asset_id" required defaultValue="">
                <option value="" disabled>
                  Chọn tài sản
                </option>
                {legacy.map((a) => {
                  // One running sale per asset: close it before opening a new one.
                  const running = (sales.data ?? []).some((s) => s.asset_id === a.id && s.open);
                  return (
                    <option key={a.id} value={a.id} disabled={running}>
                      {a.title} · có {tokens(a.balance)}
                      {running ? " · đang mở bán" : ""}
                    </option>
                  );
                })}
              </select>
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Số token">
                <input className="input" name="amount" required inputMode="decimal" placeholder="1000" />
              </Field>
              <Field label="Giá (mUSDC)">
                <input className="input" name="price" required inputMode="decimal" placeholder="50" />
              </Field>
            </div>
            <button className="btn" type="submit" disabled={busy === "open"}>
              {busy === "open" ? "Đang mở…" : "Mở bán"}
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
