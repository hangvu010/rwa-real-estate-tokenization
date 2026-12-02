"use client";
/* eslint-disable @next/next/no-img-element */

import { useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader, Stat } from "@/components/ui";
import { DemoSeedButton } from "@/components/ui/DemoSeedButton";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { api, resolveCoverUrl } from "@/lib/api";
import { SUBTYPE_LABEL, shortAddr, tokens, usdc } from "@/lib/format";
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
      <PageHeader
        title="Tổng quan hệ thống"
        subtitle="Quản trị viên phụ trách phân quyền tài khoản và tạm dừng giao dịch tài sản; việc tạm khóa tài khoản và thu hồi thuộc Bộ phận tuân thủ."
        actions={<ExportCsvButton path="/export/assets.csv" filename="assets.csv" onError={(m) => notify(m, "err")} />}
      />
      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-5">
        <Stat label="Dự án bất động sản" value={c?.assets ?? "…"} />
        <Stat label="Đợt mở bán" value={c?.open_sales ?? "…"} />
        <Stat label="Lệnh chuyển nhượng" value={c?.active_listings ?? "…"} />
        <Stat label="Hồ sơ chờ xác minh" value={c?.pending_kyc ?? "…"} />
        <Stat
          label="Hệ thống"
          value={data ? (data.chain.connected ? "Đang hoạt động" : "Mất kết nối") : "…"}
          hint={data?.chain.connected ? "Kết nối ổn định" : "Vui lòng kiểm tra dịch vụ"}
        />
      </div>

      <Card title="Danh sách bất động sản" flush>
        {!data ? (
          <Empty>Đang tải…</Empty>
        ) : data.assets.length === 0 ? (
          <div className="space-y-4 p-6">
            <Empty>Chưa có bất động sản nào</Empty>
            <div className="mx-auto max-w-xl">
              <DemoSeedButton onSeeded={() => void reload()} />
            </div>
          </div>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Bất động sản</th>
                <th>Loại</th>
                <th>Mã cổ phần</th>
                <th className="text-right">Tổng cổ phần</th>
                <th className="text-right">Định giá</th>
                <th>Trạng thái</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {data.assets.map((a) => (
                <tr key={a.id}>
                  <td>
                    <div className="flex items-center gap-3">
                      <img
                        src={resolveCoverUrl(a.cover_url, a.subtype)}
                        alt={a.title}
                        className="h-9 w-12 shrink-0 rounded-lg object-cover border border-[#1B2A24]/10"
                      />
                      <span className="font-medium">{a.title}</span>
                    </div>
                  </td>
                  <td>{SUBTYPE_LABEL[a.subtype] ?? a.subtype}</td>
                  <td className="mono">
                    {a.symbol} · {shortAddr(a.token_address)}
                  </td>
                  <td className="text-right tabular-nums">{tokens(a.total_supply)}</td>
                  <td className="text-right tabular-nums">
                    {a.valuation && a.valuation !== "0" ? usdc(a.valuation) : "—"}
                  </td>
                  <td>{a.status === "draft" ? <Badge tone="warn">Bản nháp</Badge> : a.paused ? <Badge tone="warn">Đang tạm dừng</Badge> : <Badge tone="ok">Hoạt động</Badge>}</td>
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
