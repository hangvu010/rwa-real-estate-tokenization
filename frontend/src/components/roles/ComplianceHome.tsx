"use client";

import { useState } from "react";
import { useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader, Who } from "@/components/ui";
import { api } from "@/lib/api";
import { ROLE_LABEL } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

export function ComplianceHome() {
  const { notify, fail } = useShell();
  const pending = useData(api.pendingKyc, fail);
  const wallets = useData(api.labWallets, fail);
  const { busy, run } = useBusy();
  // Nationality picked before approving / whitelisting (key: "k<kycId>" or "w<userId>").
  const [foreign, setForeign] = useState<Record<string, boolean>>({});
  const pick = (key: string) => (
    <select
      className="input h-8 w-[7.5rem] py-0 text-xs"
      aria-label="Quốc tịch"
      value={foreign[key] ? "1" : "0"}
      onChange={(e) => setForeign((m) => ({ ...m, [key]: e.target.value === "1" }))}
    >
      <option value="0">Việt Nam</option>
      <option value="1">Nước ngoài</option>
    </select>
  );

  const reloadAll = async () => {
    await Promise.all([pending.reload(), wallets.reload()]);
  };

  const act = (key: string, fn: () => Promise<unknown>, ok: string) =>
    run(key, async () => {
      try {
        await fn();
        notify(ok);
        await reloadAll();
      } catch (e) {
        fail(e);
      }
    });

  const traders = (wallets.data ?? []).filter((w) => w.role_label === "issuer" || w.role_label === "investor");

  return (
    <>
      <PageHeader title="KYC & whitelist" />
      <div className="grid items-start gap-5 lg:grid-cols-5">
        <Card
          className="lg:col-span-2"
          title="Hồ sơ chờ duyệt"
          actions={pending.data && pending.data.length > 0 ? <Badge tone="warn">{pending.data.length}</Badge> : null}
          flush
        >
          {!pending.data ? (
            <Empty>Đang tải…</Empty>
          ) : pending.data.length === 0 ? (
            <Empty>Không có hồ sơ chờ</Empty>
          ) : (
            <ul className="divide-y divide-[var(--line)]">
              {pending.data.map((k) => (
                <li key={k.id} className="flex items-center justify-between gap-3 px-4 py-3">
                  <div className="min-w-0">
                    <div className="truncate font-medium">{k.full_name}</div>
                    <div className="text-xs text-[var(--muted)]">
                      {k.user?.username} · CCCD {k.id_number}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    {pick(`k${k.id}`)}
                    <button
                      className="btn btn-sm"
                      disabled={busy === `ok-${k.id}`}
                      onClick={() =>
                        void act(`ok-${k.id}`, () => api.approveKyc(k.id, !!foreign[`k${k.id}`]), `Đã duyệt ${k.full_name}`)
                      }
                    >
                      Duyệt
                    </button>
                    <button
                      className="btn btn-danger btn-sm"
                      disabled={busy === `no-${k.id}`}
                      onClick={() => void act(`no-${k.id}`, () => api.rejectKyc(k.id), `Đã từ chối ${k.full_name}`)}
                    >
                      Từ chối
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card className="lg:col-span-3" title="Whitelist on-chain" flush>
          {!wallets.data ? (
            <Empty>Đang tải…</Empty>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Ví</th>
                  <th>Vai trò</th>
                  <th>Quốc tịch</th>
                  <th>Trạng thái</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {traders.map((w) => (
                  <tr key={w.id}>
                    <td>
                      <Who name={w.display_name} address={w.address} />
                    </td>
                    <td>{ROLE_LABEL[w.role_label] ?? w.role_label}</td>
                    <td>{w.verified ? (w.foreign ? <Badge tone="warn">Nước ngoài</Badge> : "Việt Nam") : pick(`w${w.id}`)}</td>
                    <td>{w.verified ? <Badge tone="ok">Đã whitelist</Badge> : <Badge>Chưa</Badge>}</td>
                    <td className="text-right">
                      {w.verified ? (
                        <button
                          className="btn btn-danger btn-sm"
                          disabled={busy === `rm-${w.id}`}
                          onClick={() =>
                            void act(`rm-${w.id}`, () => api.unwhitelistLabWallet(w.id), `Đã gỡ ${w.display_name}`)
                          }
                        >
                          Gỡ
                        </button>
                      ) : (
                        <button
                          className="btn btn-sm"
                          disabled={busy === `wl-${w.id}`}
                          onClick={() =>
                            void act(`wl-${w.id}`, () => api.whitelistLabWallet(w.id, !!foreign[`w${w.id}`]), `Đã whitelist ${w.display_name}`)
                          }
                        >
                          Whitelist
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      </div>
    </>
  );
}
