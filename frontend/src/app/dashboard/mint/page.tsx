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
        notify(`Đã phát hành thêm ${qty} ${asset?.symbol ?? ""}`);
        form.reset();
        await holdings.reload();
      } catch (err) {
        fail(err);
      }
    });
  }

  return (
    <>
      <PageHeader
        title="Phát hành thêm cổ phần"
        subtitle="Phát hành bổ sung cổ phần cho bất động sản vào tài khoản nhận (dành riêng cho Đơn vị phát hành)."
      />
      <div className="grid items-start gap-5 lg:grid-cols-3">
        <Card title="Tạo đợt phát hành" className="lg:col-span-1">
          <form className="grid gap-3" onSubmit={onMint}>
            <Field label="Bất động sản">
              <select className="input" name="asset_id" required defaultValue="">
                <option value="" disabled>
                  Chọn bất động sản
                </option>
                {(holdings.data ?? []).map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.title} ({a.symbol})
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Tài khoản nhận">
              <select className="input" name="to" required defaultValue="">
                <option value="" disabled>
                  Chọn tài khoản nhận
                </option>
                {receivers.map((a) => (
                  <option key={a.id} value={a.address}>
                    {a.display_name} · {ROLE_LABEL[a.role_label]}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Số lượng cổ phần">
              <input className="input" name="amount" required inputMode="decimal" placeholder="1000" />
            </Field>
            <button className="btn" type="submit" disabled={busy === "mint"}>
              {busy === "mint" ? "Đang phát hành…" : "Phát hành thêm"}
            </button>
          </form>
        </Card>
        <Card title="Cổ phần đang nắm giữ" className="lg:col-span-2" flush>
          <table className="table">
            <thead>
              <tr>
                <th>Bất động sản</th>
                <th>Mã cổ phần</th>
                <th className="text-right">Số cổ phần</th>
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
