"use client";

import { useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { SUBTYPE_LABEL, shortAddr, tokens } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

export function AdminHome() {
  const { notify, fail } = useShell();
  const { data, reload } = useData(api.adminOverview, fail);
  const { busy, run } = useBusy();

  const togglePause = (id: number, paused: boolean, title: string) =>
    run(`pause-${id}`, async () => {
      try {
        await api.setPaused(id, paused);
        notify(paused ? `Đã tạm dừng ${title}` : `Đã mở lại ${title}`);
        await reload();
      } catch (e) {
        fail(e);
      }
    });

  const c = data?.counts;
  return (
    <>
      <PageHeader title="Tổng quan hệ thống" />
      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-5">
        <Stat label="Bất động sản" value={c?.assets ?? "…"} />
        <Stat label="Đợt bán đang mở" value={c?.open_sales ?? "…"} />
        <Stat label="Lệnh thị trường" value={c?.active_listings ?? "…"} />
        <Stat label="KYC chờ duyệt" value={c?.pending_kyc ?? "…"} />
        <Stat
          label="Mạng"
          value={data ? (data.chain.connected ? `#${data.chain.block}` : "Mất kết nối") : "…"}
          hint={data?.chain.connected ? `Chain ${data.chain.chain_id}` : undefined}
        />
      </div>

      <Card title="Token bất động sản" flush>
        {!data ? (
          <Empty>Đang tải…</Empty>
        ) : data.assets.length === 0 ? (
          <Empty>Chưa có tài sản</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Tài sản</th>
                <th>Loại</th>
                <th>Token</th>
                <th className="text-right">Tổng cung</th>
                <th>Trạng thái</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {data.assets.map((a) => (
                <tr key={a.id}>
                  <td className="font-medium">{a.title}</td>
                  <td>{SUBTYPE_LABEL[a.subtype] ?? a.subtype}</td>
                  <td className="mono">
                    {a.symbol} · {shortAddr(a.token_address)}
                  </td>
                  <td className="text-right tabular-nums">{tokens(a.total_supply)}</td>
                  <td>{a.paused ? <Badge tone="warn">Tạm dừng</Badge> : <Badge tone="ok">Hoạt động</Badge>}</td>
                  <td className="text-right">
                    {a.token_address && (
                      <button
                        className={a.paused ? "btn btn-sm" : "btn btn-danger btn-sm"}
                        disabled={busy === `pause-${a.id}`}
                        onClick={() => void togglePause(a.id, !a.paused, a.title)}
                      >
                        {busy === `pause-${a.id}` ? "…" : a.paused ? "Mở lại" : "Tạm dừng"}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </>
  );
}
