"use client";

/*
 * Chuyển token. Question: what can I move right now, and to whom? The left pane is the wallet ledger
 * (balance, transferable, locked); picking a row fills the transfer form on the right.
 */
import Link from "next/link";
import { FormEvent, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Field } from "@/components/ds/primitives";
import { PageHead } from "@/components/ds/workflow";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ROLE_LABEL, TOKEN_DECIMALS, toRaw, tokens } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { useHoldings } from "@/lib/useHoldings";

function TransferPage() {
  const { user } = useAuth();
  const { notify, fail, config } = useShell();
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
        notify(`Đã chuyển ${qty} ${picked?.symbol ?? ""} cho ${to?.display_name ?? ""}`);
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
        <PageHead title="Chuyển token" sub="Đang tải cấu hình…" />
        <p className="ds-empty">Đang tải…</p>
      </>
    );
  }

  if (!p2pOn) {
    return (
      <>
        <PageHead
          title="Chuyển token"
          sub="Chuyển P2P ngoài sàn đang tắt. Dùng kênh Giao dịch (sổ lệnh / Marketplace)."
        />
        <section className="ds-panel" style={{ padding: 20 }}>
          <p className="ds-empty" style={{ marginBottom: 16 }}>
            Chuyển token P2P đã tắt mặc định (P2P_TRANSFER_ENABLED). Mở lại bằng cấu hình backend khi cần.
          </p>
          <Link href="/dashboard/trading" className="ds-btn ds-btn-primary">
            Đến Giao dịch
          </Link>
        </section>
      </>
    );
  }

  return (
    <>
      <PageHead
        title="Chuyển token"
        sub="Chuyển P2P. Token tự kiểm tra KYC, đóng băng, trần sở hữu nước ngoài, số người nắm giữ và thời gian khóa sau mua."
      />
      <div className="ds-split">
        <section className="ds-panel" aria-labelledby="wallet-h">
          <div className="ds-panel-head">
            <h2 id="wallet-h">Token trong ví</h2>
          </div>
          {holdings.data == null ? (
            <p className="ds-empty">Đang tải số dư…</p>
          ) : owned.length === 0 ? (
            <p className="ds-empty">Ví chưa có token nào.</p>
          ) : (
            <table className="ds-table">
              <thead>
                <tr>
                  <th>Tài sản</th>
                  <th className="r">Số dư</th>
                  <th className="r">Chuyển được</th>
                  <th className="r">Đang khóa</th>
                  <th>
                    <span className="sr-only">Chọn</span>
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
                      <td className="r num">{locked > BigInt(0) ? tokens(locked.toString()) : <span className="ds-faint">0</span>}</td>
                      <td className="r">
                        <button
                          type="button"
                          className="ds-btn ds-btn-secondary ds-btn-sm"
                          aria-pressed={String(a.id) === assetId}
                          onClick={() => setAssetId(String(a.id))}
                        >
                          Chuyển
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
            <h2 id="send-h">Lệnh chuyển</h2>
          </div>
          <form className="ds-stack" style={{ padding: 20 }} onSubmit={onSend}>
            <Field id="t-asset" label="Tài sản">
              <select id="t-asset" className="ds-input" name="asset_id" required value={assetId} onChange={(e) => setAssetId(e.target.value)}>
                <option value="" disabled>
                  {owned.length ? "Chọn tài sản" : "Chưa có token"}
                </option>
                {owned.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.title} · {a.symbol}
                  </option>
                ))}
              </select>
            </Field>
            <Field id="t-to" label="Người nhận" hint="Chỉ ví đã KYC và không bị đóng băng nhận được token.">
              <select id="t-to" className="ds-input" name="to" required defaultValue="">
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
            <Field id="t-amount" label="Số lượng" hint={picked ? `Chuyển được tối đa ${tokens(picked.transferable)} ${picked.symbol}` : undefined}>
              <input id="t-amount" className="ds-input num" name="amount" required inputMode="decimal" placeholder="10" />
            </Field>
            <button className="ds-btn ds-btn-primary ds-block" type="submit" disabled={busy === "send" || !picked}>
              {busy === "send" ? "Đang chuyển…" : "Chuyển token"}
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
