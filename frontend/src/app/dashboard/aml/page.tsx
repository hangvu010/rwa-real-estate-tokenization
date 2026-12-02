"use client";

import { useEffect, useMemo, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader, Who } from "@/components/ui";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { api, type AmlAlert } from "@/lib/api";
import {
  dateTime,
  friendlyBackendText,
  isoTime,
  labelAmlFeature,
  labelAmlRule,
  shortAddr,
  tokens,
  usdc,
} from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

const KIND_LABEL: Record<string, string> = {
  market_buy: "Mua trên sàn chuyển nhượng",
  primary_buy: "Mua đợt mở bán lần đầu",
  p2p_transfer: "Chuyển nhượng trực tiếp",
};

const STATUS_TONE: Record<string, "ok" | "bad" | "warn" | "plain"> = {
  open: "warn",
  escalated: "bad",
  frozen: "bad",
  dismissed: "ok",
};

const STATUS_LABEL: Record<string, string> = {
  open: "Chờ xử lý",
  escalated: "Đã báo cáo nâng cấp",
  frozen: "Đã tạm khóa tài khoản",
  dismissed: "Đã bỏ qua",
};

const SEVERITY_LABEL: Record<string, string> = {
  high: "Cao",
  medium: "Trung bình",
  low: "Thấp",
};

function scoreTone(score: number): "bad" | "warn" | "ok" {
  if (score >= 75) return "bad";
  if (score >= 55) return "warn";
  return "ok";
}

function AmlPage() {
  const { notify, fail } = useShell();
  const [filter, setFilter] = useState<string>("open");
  const [kind, setKind] = useState<string>("all");
  const list = useData(
    () => api.amlAlerts({ status: filter === "all" ? undefined : filter, kind: kind === "all" ? undefined : kind }),
    fail,
  );
  const [selected, setSelected] = useState<AmlAlert | null>(null);
  const [note, setNote] = useState("");
  const { busy, run } = useBusy();

  const items = useMemo(() => list.data?.items ?? [], [list.data]);
  const openCount = list.data?.open ?? 0;
  const current = useMemo(() => {
    if (!selected) return null;
    return items.find((a) => a.id === selected.id) ?? selected;
  }, [items, selected]);

  const reload = list.reload;
  useEffect(() => {
    void reload();
  }, [filter, kind, reload]);

  const refresh = async () => {
    await list.reload();
    if (selected) {
      try {
        setSelected(await api.amlAlert(selected.id));
      } catch {
        /* the row may have been filtered out */
      }
    }
  };

  const indexAndScore = () =>
    run("index", async () => {
      try {
        const res = await api.amlIndex();
        notify(`Đã rà soát ${res.scanned_logs} bản ghi, cập nhật ${res.inserted} giao dịch và gắn cờ ${res.scored_new_flagged} trường hợp cần xem`);
        await refresh();
      } catch (e) {
        fail(e);
      }
    });

  const act = (key: string, fn: () => Promise<AmlAlert>, ok: string) =>
    run(key, async () => {
      try {
        const row = await fn();
        notify(ok);
        setSelected(row);
        setNote("");
        await refresh();
      } catch (e) {
        fail(e);
      }
    });

  return (
    <>
      <PageHeader
        title="Giám sát giao dịch bất thường"
        subtitle="Hệ thống hỗ trợ phát hiện và chấm điểm dấu hiệu rủi ro — Bộ phận tuân thủ là người kiểm tra và ra quyết định cuối cùng."
        actions={
          <>
            <select
              className="input w-44"
              value={filter}
              onChange={(e) => {
                setFilter(e.target.value);
                setSelected(null);
              }}
              aria-label="Lọc trạng thái"
            >
              <option value="open">Chờ xử lý ({openCount})</option>
              <option value="escalated">Đã báo cáo nâng cấp</option>
              <option value="frozen">Đã tạm khóa tài khoản</option>
              <option value="dismissed">Đã bỏ qua</option>
              <option value="all">Tất cả</option>
            </select>
            <select
              className="input w-52"
              value={kind}
              onChange={(e) => {
                setKind(e.target.value);
                setSelected(null);
              }}
              aria-label="Lọc loại giao dịch"
            >
              <option value="all">Mọi loại giao dịch</option>
              <option value="market_buy">Mua trên sàn chuyển nhượng</option>
              <option value="primary_buy">Mua đợt mở bán lần đầu</option>
              <option value="p2p_transfer">Chuyển nhượng trực tiếp</option>
            </select>
            <button className="btn btn-sm" disabled={busy === "index"} onClick={() => void indexAndScore()}>
              {busy === "index" ? "Đang rà soát…" : "Quét & chấm điểm giao dịch"}
            </button>
            <ExportCsvButton path="/export/aml-alerts.csv" filename="aml-alerts.csv" onError={(m) => notify(m, "err")} />
          </>
        }
      />
      <div className="grid items-start gap-5 lg:grid-cols-5">
        <Card
          className="lg:col-span-3"
          title="Danh sách cảnh báo rủi ro"
          flush
          actions={<span className="text-xs text-[#141413]/50">{items.length} cảnh báo</span>}
        >
          {!list.data ? (
            <Empty>Đang tải…</Empty>
          ) : items.length === 0 ? (
            <Empty>Không có cảnh báo nào trong bộ lọc này. Nhấn “Quét & chấm điểm giao dịch” sau khi có giao dịch mới.</Empty>
          ) : (
            <div className="overflow-x-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th>Điểm rủi ro</th>
                    <th>Loại giao dịch</th>
                    <th>Tài khoản</th>
                    <th>Trạng thái</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((row) => (
                    <tr
                      key={row.id}
                      className={`cursor-pointer ${current?.id === row.id ? "bg-[#EAE5DA]/80" : ""}`}
                      onClick={() => {
                        setSelected(row);
                        setNote(row.note ?? "");
                      }}
                    >
                      <td>
                        <Badge tone={scoreTone(row.risk_score)}>{row.risk_score.toFixed(0)}</Badge>
                      </td>
                      <td>
                        <div className="font-medium text-[#141413]">
                          {KIND_LABEL[row.kind] ?? row.kind}
                          {row.symbol ? <span className="ml-1.5 font-mono text-xs text-[#8F622C]">{row.symbol}</span> : null}
                        </div>
                        <div className="max-w-[14rem] truncate text-xs text-[var(--muted)]">
                          {row.rule_flags.length
                            ? row.rule_flags.map((f) => labelAmlRule(f.code, f.label)).join("; ")
                            : labelAmlRule("IF")}
                        </div>
                      </td>
                      <td>
                        <Who name={row.wallet_name || shortAddr(row.wallet)} address={row.wallet} />
                      </td>
                      <td className="whitespace-nowrap">
                        <Badge tone={STATUS_TONE[row.status] ?? "plain"}>{STATUS_LABEL[row.status] ?? row.status}</Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
        <Card className="lg:col-span-2" title={current ? `Chi tiết cảnh báo #${current.id}` : "Chi tiết cảnh báo"}>
          {!current ? (
            <Empty>Chọn một dòng bên trái để xem phân tích chi tiết và ra quyết định.</Empty>
          ) : (
            <div className="space-y-4 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={scoreTone(current.risk_score)}>Mức rủi ro: {current.risk_score.toFixed(1)} / 100</Badge>
                <Badge tone={STATUS_TONE[current.status] ?? "plain"}>{STATUS_LABEL[current.status] ?? current.status}</Badge>
              </div>
              <dl className="grid grid-cols-[8.5rem_1fr] gap-x-3 gap-y-1.5 text-[13px]">
                <dt className="text-[#141413]/50">Loại giao dịch</dt>
                <dd>{KIND_LABEL[current.kind] ?? current.kind}</dd>
                <dt className="text-[#141413]/50">Tài khoản</dt>
                <dd>
                  <Who name={current.wallet_name || shortAddr(current.wallet)} address={current.wallet} />
                </dd>
                <dt className="text-[#141413]/50">Đối tác</dt>
                <dd>
                  {current.counterparty ? (
                    <Who name={current.counterparty_name || shortAddr(current.counterparty)} address={current.counterparty} />
                  ) : (
                    "—"
                  )}
                </dd>
                <dt className="text-[#141413]/50">Bất động sản</dt>
                <dd>{current.title ? `${current.title} (${current.symbol})` : (current.symbol ?? "—")}</dd>
                <dt className="text-[#141413]/50">Số cổ phần</dt>
                <dd>{tokens(current.amount, current.symbol ?? "")}</dd>
                <dt className="text-[#141413]/50">Giá trị</dt>
                <dd>{current.cost ? usdc(current.cost) : "—"}</dd>
                <dt className="text-[#141413]/50">Thời điểm</dt>
                <dd>{current.block_timestamp ? dateTime(current.block_timestamp) : "—"}</dd>
              </dl>

              <div>
                <h3 className="mb-1.5 text-[13px] font-semibold">Dấu hiệu cảnh báo</h3>
                {current.rule_flags.length === 0 ? (
                  <p className="text-[13px] text-[#141413]/60">
                    Không vi phạm quy tắc cứng; hệ thống chấm điểm tự động phát hiện hành vi giao dịch bất thường.
                  </p>
                ) : (
                  <ul className="space-y-1.5">
                    {current.rule_flags.map((f) => (
                      <li key={f.code} className="rounded-md border border-[#EAE5DA] bg-[#F4F1EA] px-2.5 py-1.5">
                        <div className="flex items-center gap-2">
                          <Badge tone={f.severity === "high" ? "bad" : f.severity === "medium" ? "warn" : "plain"}>
                            {SEVERITY_LABEL[f.severity] ?? f.severity}
                          </Badge>
                          <span className="font-medium">{labelAmlRule(f.code, f.label)}</span>
                        </div>
                        <p className="mt-0.5 text-[12px] text-[#141413]/70">{friendlyBackendText(f.detail)}</p>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div>
                <h3 className="mb-1.5 text-[13px] font-semibold">Các yếu tố ảnh hưởng chính</h3>
                {current.contributions.length === 0 ? (
                  <p className="text-[13px] text-[#141413]/60">Chưa có dữ liệu phân tích chi tiết cho giao dịch này.</p>
                ) : (
                  <table className="table text-[12px]">
                    <thead>
                      <tr>
                        <th>Yếu tố</th>
                        <th className="text-right">Giá trị</th>
                        <th className="text-right">Mức lệch</th>
                      </tr>
                    </thead>
                    <tbody>
                      {current.contributions.map((c) => (
                        <tr key={c.feature}>
                          <td>{labelAmlFeature(c.feature)}</td>
                          <td className="text-right tabular-nums">{c.value.toFixed(2)}</td>
                          <td className="text-right tabular-nums">{c.z.toFixed(2)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>

              <details className="rounded-xl border border-[#EAE5DA] px-3 py-2 text-[12px] text-[#141413]/65">
                <summary className="cursor-pointer font-medium text-[#B8844A] hover:text-[#1B2A24]">
                  Xem thông tin đối chiếu
                </summary>
                <dl className="mono mt-2 space-y-1 break-all text-[11px]">
                  <div>
                    <dt className="font-sans text-[#141413]/50">Mã giao dịch</dt>
                    <dd>{current.tx_hash}</dd>
                  </div>
                  {current.report_hash && (
                    <div>
                      <dt className="font-sans text-[#141413]/50">Mã báo cáo rủi ro</dt>
                      <dd>{current.report_hash}</dd>
                    </div>
                  )}
                  {current.anchor_tx_hash && (
                    <div>
                      <dt className="font-sans text-[#141413]/50">Mã lưu quyết định</dt>
                      <dd>{current.anchor_tx_hash}</dd>
                    </div>
                  )}
                </dl>
              </details>

              {current.reviewer && (
                <p className="text-[12px] text-[#141413]/60">
                  Người xử lý: {current.reviewer} · {isoTime(current.reviewed_at)} {current.note ? `· ${current.note}` : ""}
                </p>
              )}

              {current.status === "open" || current.status === "escalated" ? (
                <div className="space-y-2 border-t border-[#EAE5DA] pt-3">
                  <label className="block text-[12px] text-[#141413]/60">
                    Ghi chú quyết định
                    <textarea
                      className="input mt-1 min-h-[4.5rem] w-full"
                      value={note}
                      onChange={(e) => setNote(e.target.value)}
                      maxLength={500}
                      placeholder="Nhập lý do bỏ qua, báo cáo nâng cấp hoặc tạm khóa tài khoản"
                    />
                  </label>
                  <div className="flex flex-wrap gap-2">
                    <button
                      className="btn btn-sm"
                      disabled={busy != null}
                      onClick={() =>
                        void act("dismiss", () => api.amlDismiss(current.id, note), "Đã bỏ qua cảnh báo và lưu quyết định")
                      }
                    >
                      {busy === "dismiss" ? "…" : "Bỏ qua"}
                    </button>
                    {current.status === "open" && (
                      <button
                        className="btn btn-sm"
                        disabled={busy != null}
                        onClick={() =>
                          void act("escalate", () => api.amlEscalate(current.id, note), "Đã báo cáo nâng cấp cảnh báo và lưu quyết định")
                        }
                      >
                        {busy === "escalate" ? "…" : "Báo cáo nâng cấp"}
                      </button>
                    )}
                    <button
                      className="btn btn-danger btn-sm"
                      disabled={busy != null}
                      onClick={() =>
                        void act(
                          "freeze",
                          () => api.amlFreeze(current.id, note),
                          "Đã tạm khóa tài khoản và lưu quyết định xử lý",
                        )
                      }
                    >
                      {busy === "freeze" ? "…" : "Tạm khóa tài khoản"}
                    </button>
                  </div>
                  <p className="text-[11px] text-[#141413]/50">
                    Hệ thống không tự động khóa tài khoản. Mọi quyết định của bạn đều được lưu lại minh bạch để đối chiếu.
                  </p>
                </div>
              ) : null}
            </div>
          )}
        </Card>
      </div>
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["compliance"]}>
      <AmlPage />
    </AppShell>
  );
}
