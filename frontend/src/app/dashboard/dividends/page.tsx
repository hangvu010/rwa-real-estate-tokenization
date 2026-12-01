"use client";

import { FormEvent, useState } from "react";
import { Coins } from "lucide-react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field, PageHeader, Stat, Who } from "@/components/ui";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { api, type DividendPlan, type Distribution } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { USDC_DECIMALS, friendlyBackendText, friendlyError, pct, isoTime, shortAddr, toRaw, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { useHoldings } from "@/lib/useHoldings";

function statusTone(s: string) {
  return s === "done" || s === "paid" ? "ok" : s === "partial" ? "warn" : s === "failed" ? "bad" : "plain";
}
const STATUS_LABEL: Record<string, string> = {
  done: "Hoàn tất",
  partial: "Một phần",
  failed: "Lỗi",
  paid: "Đã trả",
  pending: "Đang xử lý",
};

function History({ onOpen }: { onOpen: (d: Distribution) => void }) {
  const { notify, fail } = useShell();
  const list = useData(() => api.distributions(), fail);
  return (
    <Card title="Lịch sử chi trả cổ tức" flush>
      {!list.data ? (
        <Empty>Đang tải…</Empty>
      ) : list.data.length === 0 ? (
        <Empty>Chưa có đợt chi trả cổ tức nào</Empty>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Kỳ chi trả</th>
              <th>Bất động sản</th>
              <th className="text-right">Tổng chi trả</th>
              <th className="text-right">Số người nhận</th>
              <th>Trạng thái</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {list.data.map((d) => (
              <tr key={d.id}>
                <td>
                  <div className="font-medium">{d.period_label}</div>
                  <div className="text-xs text-[var(--muted)]">{isoTime(d.created_at)}</div>
                </td>
                <td className="mono">{d.symbol}</td>
                <td className="text-right tabular-nums">{usdc(d.distributed_amount)}</td>
                <td className="text-right tabular-nums">{d.recipients_count}</td>
                <td>
                  <Badge tone={statusTone(d.status)}>{STATUS_LABEL[d.status] ?? d.status}</Badge>
                </td>
                <td className="space-x-2 text-right whitespace-nowrap">
                  <button className="btn btn-ghost btn-sm" onClick={() => onOpen(d)}>
                    Chi tiết
                  </button>
                  <ExportCsvButton
                    path={`/export/dividends/${d.id}.csv`}
                    filename={`dividend-${d.id}.csv`}
                    label="Xuất CSV"
                    onError={(m) => notify(m, "err")}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}

function DistributionDetail({ id, onClose }: { id: number; onClose: () => void }) {
  const { fail } = useShell();
  const d = useData(() => api.distribution(id), fail).data;
  return (
    <Card title={d ? `Đợt chi trả #${d.id} · ${d.period_label}` : "Đang tải…"} actions={<button className="btn btn-ghost btn-sm" onClick={onClose}>Đóng</button>} flush>
      {!d ? (
        <Empty>Đang tải…</Empty>
      ) : (
        <>
          <table className="table">
            <thead>
              <tr>
                <th>Nhà đầu tư</th>
                <th className="text-right">Số cổ phần chốt</th>
                <th className="text-right">Tỷ lệ sở hữu</th>
                <th className="text-right">Thực nhận</th>
                <th>Mã giao dịch</th>
              </tr>
            </thead>
            <tbody>
              {(d.payouts ?? []).map((p) => (
                <tr key={p.id}>
                  <td>
                    <Who name={p.display_name ?? "—"} address={p.address} />
                  </td>
                  <td className="text-right tabular-nums">{tokens(p.balance)}</td>
                  <td className="text-right tabular-nums">{pct(p.share_bps)}</td>
                  <td className="text-right font-medium tabular-nums">{usdc(p.amount)}</td>
                  <td>
                    {p.tx_hash ? (
                      <span className="mono" title={p.tx_hash}>
                        {shortAddr(p.tx_hash)}
                      </span>
                    ) : (
                      <Badge tone="bad">{p.error ? friendlyBackendText(p.error) : (STATUS_LABEL[p.status] ?? p.status)}</Badge>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {d.excluded.length > 0 && (
            <div className="border-t border-[var(--line)] px-4 py-3 text-xs text-[var(--muted)]">
              Không tham gia đợt chia:{" "}
              {d.excluded.map((x) => `${x.display_name ?? shortAddr(x.address)} (${friendlyBackendText(x.reason)})`).join("; ")}
            </div>
          )}
        </>
      )}
    </Card>
  );
}

function IssuerDividends() {
  const { user } = useAuth();
  const { notify, fail, refreshUsdc, usdcRaw } = useShell();
  const holdings = useHoldings(fail);
  const { busy, run } = useBusy();
  const [plan, setPlan] = useState<DividendPlan | null>(null);
  const [form, setForm] = useState({ asset_id: "", amount: "", period: "", notes: "" });
  const [openId, setOpenId] = useState<number | null>(null);
  const [historyKey, setHistoryKey] = useState(0);
  const mine = (holdings.data ?? []).filter((a) => a.issuer_id == null || a.issuer_id === user?.id);

  const preview = (e: FormEvent) => {
    e.preventDefault();
    void run("preview", async () => {
      try {
        setPlan(await api.dividendPreview(Number(form.asset_id), toRaw(form.amount, USDC_DECIMALS)));
      } catch (err) {
        setPlan(null);
        fail(err);
      }
    });
  };

  const distribute = () =>
    run("distribute", async () => {
      try {
        const res = await api.distributeDividend({
          asset_id: Number(form.asset_id),
          total_amount: toRaw(form.amount, USDC_DECIMALS),
          period_label: form.period.trim() || "Kỳ cổ tức",
          notes: form.notes,
        });
        notify(
          res.status === "done"
            ? `Đã chia ${usdc(res.distributed_amount)} · ${res.recipients_count} nhà đầu tư`
            : `Đợt chia ${STATUS_LABEL[res.status] ?? res.status}: kiểm tra chi tiết`,
          res.status === "done" ? "ok" : "err"
        );
        setPlan(null);
        setOpenId(res.id);
        setHistoryKey((k) => k + 1);
        await refreshUsdc();
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });

  return (
    <>
      <PageHeader
        title="Phân phối cổ tức"
        subtitle="Chi trả cổ tức bằng USD theo tỷ lệ cổ phần nắm giữ tại thời điểm chốt danh sách; tài khoản phát hành, tài khoản tạm khóa hoặc chưa xác minh sẽ không tham gia đợt chia."
      />
      <div className="grid items-start gap-5 lg:grid-cols-3">
        <Card
          title={
            <span className="inline-flex items-center gap-2">
              <Coins className="h-4 w-4 text-[#1E6B52]" strokeWidth={1.75} /> Đợt chi trả mới
            </span>
          }
        >
          <form className="grid gap-3" onSubmit={preview}>
            <Field label="Bất động sản">
              <select
                className="input"
                required
                value={form.asset_id}
                onChange={(e) => {
                  setForm({ ...form, asset_id: e.target.value });
                  setPlan(null);
                }}
              >
                <option value="" disabled>
                  Chọn bất động sản
                </option>
                {mine.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.symbol} · {a.title}
                  </option>
                ))}
              </select>
            </Field>
            <Field label={`Tổng chi trả (USD) · số dư hiện có ${usdcRaw == null ? "…" : usdc(usdcRaw)}`}>
              <input
                className="input"
                required
                inputMode="decimal"
                placeholder="10000"
                value={form.amount}
                onChange={(e) => {
                  setForm({ ...form, amount: e.target.value });
                  setPlan(null);
                }}
              />
            </Field>
            <Field label="Kỳ chi trả">
              <input
                className="input"
                placeholder="Quý 4/2026"
                value={form.period}
                onChange={(e) => setForm({ ...form, period: e.target.value })}
              />
            </Field>
            <Field label="Ghi chú">
              <input className="input" value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
            </Field>
            <button className="btn btn-ghost" type="submit" disabled={busy === "preview"}>
              {busy === "preview" ? "Đang tính toán…" : "Xem trước phân bổ"}
            </button>
            <button className="btn" type="button" disabled={!plan || !!busy} onClick={() => void distribute()}>
              {busy === "distribute" ? "Đang chi trả USD…" : "Xác nhận chi trả cổ tức"}
            </button>
          </form>
        </Card>

        <div className="space-y-5 lg:col-span-2">
          {plan && (
            <Card title={`Phân bổ dự kiến · ${plan.symbol}`} flush>
              <div className="grid gap-3 p-4 sm:grid-cols-3">
                <Stat label="Cổ phần hợp lệ" value={tokens(plan.eligible_supply)} hint={`Tổng cổ phần ${tokens(plan.total_supply)}`} />
                <Stat label="Dự kiến chi trả" value={usdc(plan.distributed_amount)} hint={`Phần dư làm tròn ${usdc(plan.dust)}`} />
                <Stat label="Số người nhận" value={plan.payouts.length} hint={`${plan.excluded.length} tài khoản không đủ điều kiện`} />
              </div>
              {plan.payouts.length === 0 ? (
                <Empty>Chưa có nhà đầu tư đủ điều kiện nhận cổ tức</Empty>
              ) : (
                <table className="table">
                  <thead>
                    <tr>
                      <th>Nhà đầu tư</th>
                      <th className="text-right">Số cổ phần</th>
                      <th className="text-right">Tỷ lệ sở hữu</th>
                      <th className="text-right">Dự kiến nhận</th>
                    </tr>
                  </thead>
                  <tbody>
                    {plan.payouts.map((p) => (
                      <tr key={p.address}>
                        <td>
                          <Who name={p.display_name ?? "—"} address={p.address} />
                        </td>
                        <td className="text-right tabular-nums">{tokens(p.balance)}</td>
                        <td className="text-right tabular-nums">{pct(p.share_bps)}</td>
                        <td className="text-right font-medium tabular-nums">{usdc(p.amount)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {plan.excluded.length > 0 && (
                <ul className="space-y-1 border-t border-[var(--line)] px-4 py-3 text-xs text-[var(--muted)]">
                  {plan.excluded.map((x) => (
                    <li key={x.address}>
                      <span className="mono">{shortAddr(x.address)}</span> {x.display_name ? `(${x.display_name})` : ""} ·{" "}
                      {tokens(x.balance)} · {friendlyBackendText(x.reason)}
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          )}
          {openId != null && <DistributionDetail key={openId} id={openId} onClose={() => setOpenId(null)} />}
          <History key={historyKey} onOpen={(d) => setOpenId(d.id)} />
        </div>
      </div>
    </>
  );
}

function InvestorDividends() {
  const { notify, fail } = useShell();
  const mine = useData(api.myDividends, fail).data;
  return (
    <>
      <PageHeader
        title="Cổ tức của tôi"
        subtitle="Khoản cổ tức bằng USD bạn nhận được theo tỷ lệ cổ phần nắm giữ tại từng đợt chi trả."
        actions={<ExportCsvButton path="/export/my-dividends.csv" filename="my-dividends.csv" onError={(m) => notify(m, "err")} />}
      />
      <div className="mb-5 grid gap-3 sm:grid-cols-3">
        <Stat label="Tổng cổ tức đã nhận" value={mine ? usdc(mine.total_received) : "…"} />
        <Stat label="Số đợt đã nhận" value={mine ? mine.items.length : "…"} />
      </div>
      <Card title="Lịch sử nhận cổ tức" flush>
        {!mine ? (
          <Empty>Đang tải…</Empty>
        ) : mine.items.length === 0 ? (
          <Empty>Chưa có khoản cổ tức nào</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Kỳ chi trả</th>
                <th>Bất động sản</th>
                <th className="text-right">Số cổ phần chốt</th>
                <th className="text-right">Tỷ lệ sở hữu</th>
                <th className="text-right">Thực nhận</th>
                <th>Trạng thái</th>
              </tr>
            </thead>
            <tbody>
              {mine.items.map((p) => (
                <tr key={p.id}>
                  <td>
                    <div className="font-medium">{p.period_label}</div>
                    <div className="text-xs text-[var(--muted)]">{isoTime(p.created_at)}</div>
                  </td>
                  <td className="mono">{p.symbol}</td>
                  <td className="text-right tabular-nums">{tokens(p.balance)}</td>
                  <td className="text-right tabular-nums">{pct(p.share_bps)}</td>
                  <td className="text-right font-medium tabular-nums">{usdc(p.amount)}</td>
                  <td>
                    <Badge tone={statusTone(p.status)}>{STATUS_LABEL[p.status] ?? p.status}</Badge>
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

function OversightDividends() {
  const [openId, setOpenId] = useState<number | null>(null);
  return (
    <>
      <PageHeader title="Cổ tức" subtitle="Theo dõi lịch sử các đợt chi trả cổ tức của Đơn vị phát hành (chế độ chỉ xem)." />
      <div className="space-y-5">
        {openId != null && <DistributionDetail key={openId} id={openId} onClose={() => setOpenId(null)} />}
        <History onOpen={(d) => setOpenId(d.id)} />
      </div>
    </>
  );
}

function DividendsPage() {
  const { role } = useShell();
  if (role === "issuer") return <IssuerDividends />;
  if (role === "investor") return <InvestorDividends />;
  return <OversightDividends />;
}

export default function Page() {
  return (
    <AppShell>
      <DividendsPage />
    </AppShell>
  );
}
