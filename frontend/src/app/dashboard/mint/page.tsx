"use client";

import { FormEvent } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Card, Field, PageHeader } from "@/components/ui";
import { api } from "@/lib/api";
import { TOKEN_DECIMALS, ROLE_LABEL, toRaw, tokens } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { useHoldings } from "@/lib/useHoldings";

function MintPage() {
  const { notify, fail } = useShell();
  const holdings = useHoldings(fail);
  const accounts = useData(api.accounts, fail);
  const { busy, run } = useBusy();
  const receivers = (accounts.data ?? []).filter((a) => a.role_label === "issuer" || a.role_label === "investor");

  function onMint(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const fd = new FormData(form);
    const assetId = Number(fd.get("asset_id"));
    const qty = String(fd.get("amount") || "");
    const asset = holdings.data?.find((a) => a.id === assetId);
    void run("mint", async () => {
      try {
        await api.mint(assetId, { to: String(fd.get("to")), amount: toRaw(qty, TOKEN_DECIMALS) });
        notify(`Đã mint ${qty} ${asset?.symbol ?? ""}`);
        form.reset();
        await holdings.reload();
      } catch (err) {
        fail(err);
      }
    });
  }

  return (
    <>
      <PageHeader title="Mint token" subtitle="Phát hành thêm token về ví đơn vị phát hành (chỉ ISSUER_ROLE)." />
      <div className="grid items-start gap-5 lg:grid-cols-3">
        <Card title="Phát hành thêm" className="lg:col-span-1">
          <form className="grid gap-3" onSubmit={onMint}>
            <Field label="Tài sản">
              <select className="input" name="asset_id" required defaultValue="">
                <option value="" disabled>
                  Chọn tài sản
                </option>
                {(holdings.data ?? []).map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.title} ({a.symbol})
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Ví nhận">
              <select className="input" name="to" required defaultValue="">
                <option value="" disabled>
                  Chọn ví
                </option>
                {receivers.map((a) => (
                  <option key={a.id} value={a.address}>
                    {a.display_name} · {ROLE_LABEL[a.role_label]}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Số lượng">
              <input className="input" name="amount" required inputMode="decimal" placeholder="1000" />
            </Field>
            <button className="btn" type="submit" disabled={busy === "mint"}>
              {busy === "mint" ? "Đang mint…" : "Mint"}
            </button>
          </form>
        </Card>
        <Card title="Số dư ví phát hành" className="lg:col-span-2" flush>
          <table className="table">
            <thead>
              <tr>
                <th>Tài sản</th>
                <th>Mã</th>
                <th className="text-right">Số dư</th>
              </tr>
            </thead>
            <tbody>
              {(holdings.data ?? []).map((a) => (
                <tr key={a.id}>
                  <td className="font-medium">{a.title}</td>
                  <td className="mono">{a.symbol}</td>
                  <td className="text-right tabular-nums">{tokens(a.balance)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      </div>
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["issuer"]}>
      <MintPage />
    </AppShell>
  );
}
