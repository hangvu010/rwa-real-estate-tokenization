"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field, PageHeader, Who } from "@/components/ui";
import { api, type ForcedTransferLog, type FreezeRow } from "@/lib/api";
import { ROLE_LABEL, TOKEN_DECIMALS, shortAddr, toRaw, tokens } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

/** Compliance recovery (ERC-3643 forcedTransfer): lost key, court order, inheritance. */
function ForcedPage() {
  const { notify, fail } = useShell();
  const assets = useData(async () => (await api.listAssets()).filter((a) => a.token_address), fail);
  const [assetId, setAssetId] = useState<number | null>(null);
  const [rows, setRows] = useState<FreezeRow[] | null>(null);
  const [log, setLog] = useState<ForcedTransferLog[] | null>(null);
  const [fromId, setFromId] = useState<string>("");
  const { busy, run } = useBusy();
  const current = useRef<number | null>(null);
  current.current = assetId;

  useEffect(() => {
    const first = assets.data?.[0]?.id;
    if (first != null) setAssetId((cur) => cur ?? first);
  }, [assets.data]);

  useEffect(() => {
    if (assetId == null) return;
    let live = true;
    setRows(null);
    setLog(null);
    setFromId("");
    Promise.all([api.freezes(assetId), api.forcedTransfers(assetId)])
      .then(([r, l]) => {
        if (!live) return;
        setRows(r);
        setLog(l);
      })
      .catch((e) => live && fail(e));
    return () => {
      live = false;
    };
  }, [assetId, fail]);

  const asset = assets.data?.find((a) => a.id === assetId);
  const holders = (rows ?? []).filter((r) => r.role_label === "issuer" || r.role_label === "investor");
  const sources = holders.filter((r) => BigInt(r.balance) > BigInt(0));
  const from = holders.find((r) => String(r.user_id) === fromId);
  const nameOf = (addr?: string) =>
    holders.find((r) => r.address.toLowerCase() === addr?.toLowerCase())?.display_name ?? shortAddr(addr);

  function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (assetId == null) return;
    const target = assetId;
    const form = e.currentTarget;
    const fd = new FormData(form);
    const qty = String(fd.get("amount") || "");
    void run("forced", async () => {
      try {
        const res = await api.forcedTransfer({
          asset_id: target,
          from_user_id: Number(fd.get("from")),
          to_user_id: Number(fd.get("to")),
          amount: toRaw(qty, TOKEN_DECIMALS),
          reason: String(fd.get("reason") || ""),
        });
        notify(`Đã chuyển cưỡng chế ${qty} ${asset?.symbol ?? ""} · tx ${shortAddr(res.tx_hash)}`);
        form.reset();
        setFromId("");
        const [r, l] = await Promise.all([api.freezes(target), api.forcedTransfers(target)]);
        if (current.current === target) {
          setRows(r);
          setLog(l);
        }
      } catch (err) {
        fail(err);
      }
    });
  }

  return (
    <>
      <PageHeader
        title="Chuyển giao cưỡng chế"
        actions={
          <select
            className="input w-72"
            value={assetId ?? ""}
            onChange={(e) => setAssetId(Number(e.target.value))}
            disabled={busy != null}
            aria-label="Tài sản"
          >
            {(assets.data ?? []).map((a) => (
              <option key={a.id} value={a.id}>
                {a.title} ({a.symbol})
              </option>
            ))}
          </select>
        }
      />
      <p className="mb-4 max-w-3xl text-sm text-[var(--muted)]">
        Dùng khi nhà đầu tư mất khóa ví, có quyết định của tòa án hoặc thừa kế. Lệnh bỏ qua whitelist, đóng băng,
        tạm dừng và luật tuân thủ trên chuỗi, nên bắt buộc ghi lý do; ví nhận phải đã KYC và không bị đóng băng.
        Mọi lệnh được ghi vào nhật ký kiểm toán.
      </p>
      {assets.data && assets.data.length === 0 ? (
        <Card>
          <Empty>Chưa có token</Empty>
        </Card>
      ) : (
        <div className="grid items-start gap-5 lg:grid-cols-3">
          <Card title="Lệnh chuyển" className="lg:col-span-1">
            <form className="grid gap-3" onSubmit={onSubmit} key={assetId ?? "none"}>
              <Field label="Ví nguồn">
                <select
                  className="input"
                  name="from"
                  required
                  value={fromId}
                  onChange={(e) => setFromId(e.target.value)}
                  aria-label="Ví nguồn"
                >
                  <option value="" disabled>
                    {rows ? (sources.length ? "Chọn ví đang giữ token" : "Không ví nào giữ token") : "Đang tải…"}
                  </option>
                  {sources.map((r) => (
                    <option key={r.user_id} value={r.user_id}>
                      {r.display_name} · {tokens(r.balance, asset?.symbol)}
                      {r.frozen ? " · đóng băng" : ""}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Ví nhận">
                <select className="input" name="to" required defaultValue="" aria-label="Ví nhận">
                  <option value="" disabled>
                    Chọn ví
                  </option>
                  {holders
                    .filter((r) => String(r.user_id) !== fromId)
                    .map((r) => (
                      <option key={r.user_id} value={r.user_id}>
                        {r.display_name} · {ROLE_LABEL[r.role_label] ?? r.role_label}
                        {r.frozen ? " · đóng băng" : ""}
                      </option>
                    ))}
                </select>
              </Field>
              <Field label={from ? `Số lượng (tối đa ${tokens(from.balance, asset?.symbol)})` : "Số lượng"}>
                <input className="input" name="amount" required inputMode="decimal" placeholder="10" aria-label="Số lượng" />
              </Field>
              <Field label="Lý do">
                <textarea
                  className="input min-h-20"
                  name="reason"
                  required
                  minLength={5}
                  maxLength={300}
                  placeholder="VD: Nhà đầu tư mất khóa ví, đã xác minh danh tính theo hồ sơ KYC"
                  aria-label="Lý do"
                />
              </Field>
              <button className="btn btn-danger" type="submit" disabled={busy === "forced" || !rows}>
                {busy === "forced" ? "Đang chuyển…" : "Chuyển cưỡng chế"}
              </button>
            </form>
          </Card>
          <div className="grid gap-5 lg:col-span-2">
            <Card title={asset ? `Số dư · ${asset.symbol}` : "Số dư"} flush>
              {!rows ? (
                <Empty>Đang tải…</Empty>
              ) : (
                <table className="table">
                  <thead>
                    <tr>
                      <th>Ví</th>
                      <th>Vai trò</th>
                      <th className="text-right">Số dư</th>
                      <th>Trạng thái</th>
                    </tr>
                  </thead>
                  <tbody>
                    {holders.map((r) => (
                      <tr key={r.user_id}>
                        <td>
                          <Who name={r.display_name} address={r.address} />
                        </td>
                        <td>{ROLE_LABEL[r.role_label] ?? r.role_label}</td>
                        <td className="text-right tabular-nums">{tokens(r.balance, asset?.symbol)}</td>
                        <td>{r.frozen ? <Badge tone="bad">Đóng băng</Badge> : <Badge tone="ok">Bình thường</Badge>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>
            <Card title="Nhật ký chuyển cưỡng chế" flush>
              {!log ? (
                <Empty>Đang tải…</Empty>
              ) : log.length === 0 ? (
                <Empty>Chưa có lệnh nào cho tài sản này</Empty>
              ) : (
                <table className="table">
                  <thead>
                    <tr>
                      <th>Thời gian</th>
                      <th>Từ → Đến</th>
                      <th className="text-right">Số lượng</th>
                      <th>Lý do</th>
                      <th>Tx</th>
                    </tr>
                  </thead>
                  <tbody>
                    {log.map((l) => (
                      <tr key={l.id}>
                        <td className="whitespace-nowrap">{new Date(l.created_at).toLocaleString("vi-VN")}</td>
                        <td>
                          {nameOf(l.from)} → {nameOf(l.to)}
                        </td>
                        <td className="text-right tabular-nums">{tokens(l.amount ?? "0", l.symbol)}</td>
                        <td className="max-w-64">{l.reason}</td>
                        <td className="mono">{shortAddr(l.tx_hash)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>
          </div>
        </div>
      )}
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["compliance"]}>
      <ForcedPage />
    </AppShell>
  );
}
