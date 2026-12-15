"use client";

import { useEffect, useState } from "react";
import { RefreshCcw } from "lucide-react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader, Stat } from "@/components/ui";
import { api, type NetworkStatus } from "@/lib/api";
import { shortAddr } from "@/lib/format";
import { useData } from "@/lib/useData";

const REFRESH_MS = 3000;

const STATUS: Record<NetworkStatus["status"], { label: string; tone: "ok" | "warn" | "bad" | "plain" }> = {
  ok: { label: "Đang ra khối", tone: "ok" },
  degraded: { label: "Thiếu node, vẫn ra khối", tone: "warn" },
  halted: { label: "Dừng ra khối", tone: "bad" },
  offline: { label: "Mất kết nối RPC", tone: "bad" },
};

function clock(ts: number) {
  return new Date(ts * 1000).toLocaleTimeString("vi-VN", { hour12: false });
}

function age(s: number | null) {
  if (s == null) return "—";
  if (s < 60) return `${Math.round(s)} giây trước`;
  if (s < 3600) return `${Math.floor(s / 60)} phút trước`;
  return `${Math.floor(s / 3600)} giờ trước`;
}

/** Why the chain is in this state, in one sentence a lecturer can read off the screen. */
function explain(r: NetworkStatus): string | null {
  const { n, quorum, alive } = r.bft;
  if (r.status === "offline") return `Backend không gọi được RPC ${r.rpc_url}.`;
  if (!n) return null;
  if (r.status === "halted" && alive != null && alive < quorum)
    return `Chỉ còn ${alive}/${n} validator chạy, ít hơn quorum ${quorum}: không đủ chữ ký để chốt khối, mạng đứng yên thay vì chia nhánh.`;
  if (r.status === "halted")
    return `Khối mới nhất đã cũ ${age(r.last_block_age_s)}. Nếu vừa bật lại node sau khi mạng dừng lâu, các validator đang chờ hết round (thời gian chờ nhân đôi mỗi round) rồi mới chạy tiếp.`;
  if (r.status === "degraded" && alive != null)
    return `${alive}/${n} validator đang chạy, vẫn đủ quorum ${quorum}. Mất thêm ${alive - quorum + 1} validator nữa thì mạng dừng.`;
  return null;
}

function NetworkPage() {
  const { fail } = useShell();
  const { data: r, reload } = useData(api.network, fail);
  const [live, setLive] = useState(true);

  useEffect(() => {
    if (!live) return;
    const id = window.setInterval(() => void reload(), REFRESH_MS);
    return () => window.clearInterval(id);
  }, [live, reload]);

  const qbft = !!r && r.bft.n > 0;
  const note = r ? explain(r) : null;

  return (
    <>
      <PageHeader
        title="Mạng blockchain"
        subtitle="Chỉ đọc. Số liệu lấy thẳng từ RPC của từng node và từ header khối (qbft_getValidatorsByBlockNumber), không qua cơ sở dữ liệu."
        actions={
          <>
            <label className="btn btn-ghost cursor-pointer select-none">
              <input type="checkbox" className="accent-[#0D6A5B]" checked={live} onChange={(e) => setLive(e.target.checked)} />
              Tự làm mới mỗi 3 giây
            </label>
            <button className="btn btn-ghost" onClick={() => void reload()}>
              <RefreshCcw className="h-3.5 w-3.5" strokeWidth={1.75} /> Làm mới
            </button>
          </>
        }
      />

      {!r ? (
        <Card>
          <Empty>Đang hỏi các node…</Empty>
        </Card>
      ) : (
        <>
          <div className="mb-5 grid gap-3 sm:grid-cols-4">
            <Stat
              label="Trạng thái"
              value={<Badge tone={STATUS[r.status].tone}>{STATUS[r.status].label}</Badge>}
              hint={r.consensus ? `${r.consensus} · chainId ${r.chain_id ?? "—"}` : r.rpc_url}
            />
            <Stat
              label="Khối mới nhất"
              value={r.block_number != null ? `#${r.block_number}` : "—"}
              hint={r.last_block_time ? `${clock(r.last_block_time)} · ${age(r.last_block_age_s)}` : undefined}
            />
            <Stat
              label="Chịu lỗi"
              value={qbft ? `f = ${r.bft.f}` : "—"}
              hint={qbft ? `n = ${r.bft.n} validator, quorum = ${r.bft.quorum} chữ ký/khối` : "Anvil: 1 node, không có validator"}
            />
            <Stat
              label="Peer của node RPC"
              value={r.peer_count ?? "—"}
              hint={r.block_period_s ? `Mỗi khối ${r.block_period_s} giây` : undefined}
            />
          </div>

          {note && (
            <p
              className={`mb-5 rounded-md border px-4 py-3 text-[13px] ${
                r.status === "degraded" ? "border-[#8A5300]/30 bg-[#8A5300]/[0.06]" : "border-[#AD2417]/30 bg-[#AD2417]/[0.05]"
              }`}
            >
              {note}
            </p>
          )}

          {!qbft && r.connected && (
            <Card className="mb-5">
              <p className="text-[13px] text-[#142030]/70">
                Lab đang chạy trên Anvil (một node, khối chỉ sinh khi có giao dịch). Để xem mạng 4 validator, chạy{" "}
                <span className="mono" data-no-i18n="true">
                  make demo-up CHAIN=besu
                </span>
                .
              </p>
            </Card>
          )}

          {r.nodes.length > 0 && (
            <Card title={`Các node (${r.nodes.filter((n) => n.up).length}/${r.nodes.length} đang chạy)`} flush className="mb-5">
              <table className="table">
                <thead>
                  <tr>
                    <th>Node</th>
                    <th>Trạng thái</th>
                    <th className="text-right">Độ cao</th>
                    <th className="text-right">Peer</th>
                    <th>Vai trò</th>
                    <th>RPC</th>
                  </tr>
                </thead>
                <tbody>
                  {r.nodes.map((n) => (
                    <tr key={n.name}>
                      <td>
                        <div className="font-medium">{n.name}</div>
                        <div className="mono text-[#142030]/55" title={n.address ?? ""}>
                          {shortAddr(n.address)}
                        </div>
                      </td>
                      <td>{n.up ? <Badge tone="ok">Chạy</Badge> : <Badge tone="bad">Tắt</Badge>}</td>
                      <td className="text-right tabular-nums">
                        {n.block_number != null ? `#${n.block_number}` : "—"}
                        {n.up && r.block_number != null && n.block_number != null && n.block_number < r.block_number - 1 && (
                          <div className="text-xs text-[#8A5300]">chậm {r.block_number - n.block_number} khối</div>
                        )}
                      </td>
                      <td className="text-right tabular-nums">{n.peer_count ?? "—"}</td>
                      <td>{n.is_validator ? "Validator" : "Full node"}</td>
                      <td className="mono text-[#142030]/55" data-no-i18n="true">
                        {n.rpc_url.replace("http://", "")}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          )}

          <div className="grid gap-5 xl:grid-cols-2">
            {qbft && (
              <Card title={`Tập validator tại khối #${r.block_number}`} flush>
                <table className="table">
                  <thead>
                    <tr>
                      <th>Validator</th>
                      <th className="text-right">Đề xuất (100 khối gần nhất)</th>
                      <th className="text-right">Lần gần nhất</th>
                    </tr>
                  </thead>
                  <tbody>
                    {r.validators.map((v) => (
                      <tr key={v.address}>
                        <td>
                          <div className="font-medium">
                            {v.name ?? "Node ngoài lab"}
                            {v.up === false && <span className="ml-2 text-xs font-normal text-[#AD2417]">đang tắt</span>}
                          </div>
                          <div className="mono text-[#142030]/55" title={v.address}>
                            {shortAddr(v.address)}
                          </div>
                        </td>
                        <td className="text-right tabular-nums">{v.proposed}</td>
                        <td className="text-right tabular-nums">
                          {v.last_proposed_block != null ? `#${v.last_proposed_block}` : "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Card>
            )}

            <Card title="Khối gần đây" flush className={qbft ? "" : "xl:col-span-2"}>
              {r.recent_blocks.length === 0 ? (
                <Empty>Chưa đọc được khối nào</Empty>
              ) : (
                <table className="table">
                  <thead>
                    <tr>
                      <th>Khối</th>
                      <th>Thời điểm</th>
                      <th
                        className="text-right"
                        title="Thời gian từ khối trước. Lâu hơn chu kỳ khối nghĩa là có đổi round (proposer vắng mặt)."
                      >
                        Cách khối trước
                      </th>
                      {qbft && <th>Người đề xuất</th>}
                      <th className="text-right">Giao dịch</th>
                    </tr>
                  </thead>
                  <tbody>
                    {r.recent_blocks.map((b, i) => {
                      const prev = r.recent_blocks[i + 1];
                      const gap = prev && prev.number === b.number - 1 ? b.timestamp - prev.timestamp : null;
                      const slow = gap != null && r.block_period_s != null && gap > r.block_period_s + 1;
                      return (
                        <tr key={b.number}>
                          <td className="tabular-nums font-medium">#{b.number}</td>
                          <td className="whitespace-nowrap tabular-nums">{clock(b.timestamp)}</td>
                          <td className={`text-right whitespace-nowrap tabular-nums ${slow ? "font-semibold text-[#8A5300]" : ""}`}>
                            {gap != null ? `${gap} giây` : "—"}
                          </td>
                          {qbft && <td className="whitespace-nowrap">{b.proposer_name ?? shortAddr(b.proposer)}</td>}
                          <td className="text-right tabular-nums">{b.tx_count}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </Card>
          </div>
        </>
      )}
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["admin", "compliance", "issuer", "investor", "appraiser", "property_manager", "auditor"]}>
      <NetworkPage />
    </AppShell>
  );
}
