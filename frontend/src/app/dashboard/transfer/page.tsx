"use client";

import { FormEvent } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Card, Field, PageHeader } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ROLE_LABEL, TOKEN_DECIMALS, toRaw, tokens } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { useHoldings } from "@/lib/useHoldings";

function TransferPage() {
  const { user } = useAuth();
  const { notify, fail } = useShell();
  const holdings = useHoldings(fail);
  const accounts = useData(api.accounts, fail);
  const { busy, run } = useBusy();
  const owned = (holdings.data ?? []).filter((h) => BigInt(h.balance) > BigInt(0));
  const receivers = (accounts.data ?? []).filter(
    (a) =>
      (a.role_label === "issuer" || a.role_label === "investor") &&
      a.address.toLowerCase() !== user?.address.toLowerCase()
  );

  function onSend(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const fd = new FormData(form);
    const assetId = Number(fd.get("asset_id"));
    const qty = String(fd.get("amount") || "");
    const asset = owned.find((a) => a.id === assetId);
    const to = receivers.find((r) => r.address === fd.get("to"));
    void run("send", async () => {
      try {
        await api.transfer(assetId, { to: String(fd.get("to")), amount: toRaw(qty, TOKEN_DECIMALS) });
        notify(`Đã chuyển ${qty} ${asset?.symbol ?? ""} cho ${to?.display_name ?? ""}`);
        form.reset();
        await holdings.reload();
      } catch (err) {
        fail(err);
      }
    });
  }

  return (
    <>
      <PageHeader title="Chuyển token" subtitle="Chuyển P2P; token kiểm tra KYC, đóng băng, trần nước ngoài, số người nắm giữ và khóa sau mua." />
      <Card className="max-w-lg">
        <form className="grid gap-3" onSubmit={onSend}>
          <Field label="Tài sản">
            <select className="input" name="asset_id" required defaultValue="">
              <option value="" disabled>
                {owned.length ? "Chọn tài sản" : "Chưa có token"}
              </option>
              {owned.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.title} · có {tokens(a.balance, a.symbol)}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Người nhận">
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
            <input className="input" name="amount" required inputMode="decimal" placeholder="10" />
          </Field>
          <button className="btn" type="submit" disabled={busy === "send" || owned.length === 0}>
            {busy === "send" ? "Đang chuyển…" : "Chuyển"}
          </button>
        </form>
      </Card>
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
