"use client";

import Link from "next/link";
import { FormEvent } from "react";
import { useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field, PageHeader, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { SUBTYPE_LABEL, USDC_DECIMALS, toRaw, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { useHoldings } from "@/lib/useHoldings";

export function InvestorHome() {
  const { notify, fail, usdcRaw, refreshUsdc } = useShell();
  const holdings = useHoldings(fail);
  const kyc = useData(api.kycStatus, fail);
  const { busy, run } = useBusy();

  const owned = (holdings.data ?? []).filter((h) => BigInt(h.balance) > BigInt(0));

  const faucet = () =>
    run("faucet", async () => {
      try {
        await api.faucet(toRaw("10000", USDC_DECIMALS));
        await refreshUsdc();
        notify("Đã nhận 10.000 mUSDC");
      } catch (e) {
        fail(e);
      }
    });

  function onKyc(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const fd = new FormData(form);
    void run("kyc", async () => {
      try {
        await api.submitKyc({
          full_name: String(fd.get("full_name") || ""),
          id_number: String(fd.get("id_number") || ""),
        });
        notify("Đã gửi hồ sơ KYC");
        form.reset();
        await kyc.reload();
      } catch (err) {
        fail(err);
      }
    });
  }

  const k = kyc.data;
  const kycBadge = !k ? (
    <Badge>…</Badge>
  ) : k.verified ? (
    <Badge tone="ok">Đã xác minh</Badge>
  ) : k.kyc_status === "pending" ? (
    <Badge tone="warn">Chờ duyệt</Badge>
  ) : k.kyc_status === "rejected" ? (
    <Badge tone="bad">Bị từ chối</Badge>
  ) : (
    <Badge>Chưa KYC</Badge>
  );

  return (
    <>
      <PageHeader
        title="Danh mục đầu tư"
        actions={
          <button className="btn" disabled={busy === "faucet"} onClick={() => void faucet()}>
            {busy === "faucet" ? "…" : "Nhận 10.000 mUSDC"}
          </button>
        }
      />
      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-3">
        <Stat label="Số dư mUSDC" value={usdcRaw == null ? "…" : usdc(usdcRaw, false)} />
        <Stat label="Tài sản nắm giữ" value={holdings.data ? owned.length : "…"} />
        <Stat label="KYC" value={kycBadge} />
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-3">
        <Card title="Token đang giữ" className={k && !k.verified && k.kyc_status !== "pending" ? "lg:col-span-2" : "lg:col-span-3"} flush>
          {!holdings.data ? (
            <Empty>Đang tải…</Empty>
          ) : owned.length === 0 ? (
            <Empty>
              Chưa có token ·{" "}
              <Link className="font-medium text-[var(--accent)]" href="/dashboard/sale">
                Mua sơ cấp
              </Link>
            </Empty>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Tài sản</th>
                  <th>Loại</th>
                  <th className="text-right">Số lượng</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {owned.map((h) => (
                  <tr key={h.id}>
                    <td>
                      <div className="font-medium">{h.title}</div>
                      <div className="text-xs text-[var(--muted)]">{h.location}</div>
                    </td>
                    <td>{SUBTYPE_LABEL[h.subtype] ?? h.subtype}</td>
                    <td className="text-right tabular-nums">{tokens(h.balance, h.symbol)}</td>
                    <td className="text-right">
                      <Link className="btn btn-ghost btn-sm" href={`/dashboard/assets/${h.id}`}>
                        Hồ sơ
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>

        {k && !k.verified && k.kyc_status !== "pending" && (
          <Card title="Xác minh danh tính">
            <form className="grid gap-3" onSubmit={onKyc}>
              <Field label="Họ tên">
                <input className="input" name="full_name" required />
              </Field>
              <Field label="Số CCCD">
                <input className="input" name="id_number" required inputMode="numeric" />
              </Field>
              <button className="btn" type="submit" disabled={busy === "kyc"}>
                Gửi KYC
              </button>
            </form>
          </Card>
        )}
      </div>
    </>
  );
}
