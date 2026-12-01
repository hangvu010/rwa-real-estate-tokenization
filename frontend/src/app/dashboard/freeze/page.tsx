"use client";

import { useEffect, useRef, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader, Who } from "@/components/ui";
import { api, type FreezeRow } from "@/lib/api";
import { ROLE_LABEL, tokens } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

function FreezePage() {
  const { notify, fail } = useShell();
  const assets = useData(async () => (await api.listAssets()).filter((a) => a.token_address), fail);
  const [assetId, setAssetId] = useState<number | null>(null);
  const [rows, setRows] = useState<FreezeRow[] | null>(null);
  const { busy, run } = useBusy();
  // The asset on screen right now; late responses for another asset are dropped.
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
    api
      .freezes(assetId)
      .then((r) => live && setRows(r))
      .catch((e) => live && fail(e));
    return () => {
      live = false;
    };
  }, [assetId, fail]);

  const asset = assets.data?.find((a) => a.id === assetId);
  const holders = (rows ?? []).filter((r) => r.role_label === "issuer" || r.role_label === "investor");

  // Bound to the asset the row was shown for, not whatever is selected when the tx returns.
  const toggle = (target: number, r: FreezeRow) =>
    run(`f-${r.user_id}`, async () => {
      const symbol = assets.data?.find((a) => a.id === target)?.symbol ?? "";
      try {
        await api.setFrozen({ asset_id: target, user_id: r.user_id, frozen: !r.frozen });
        notify(
          r.frozen
            ? `Đã mở khóa tài khoản ${r.display_name} · ${symbol}`
            : `Đã tạm khóa tài khoản ${r.display_name} · ${symbol}`
        );
        const fresh = await api.freezes(target);
        if (current.current === target) setRows(fresh);
      } catch (e) {
        fail(e);
      }
    });

  return (
    <>
      <PageHeader
        title="Tạm khóa tài khoản"
        subtitle="Tạm khóa hoặc mở khóa quyền giao dịch của từng tài khoản đối với một bất động sản cụ thể."
        actions={
          <select
            className="input w-72"
            value={assetId ?? ""}
            onChange={(e) => setAssetId(Number(e.target.value))}
            disabled={busy != null}
            aria-label="Bất động sản"
          >
            {(assets.data ?? []).map((a) => (
              <option key={a.id} value={a.id}>
                {a.title} ({a.symbol})
              </option>
            ))}
          </select>
        }
      />
      <Card title={asset ? `${asset.title} · ${asset.symbol}` : "Bất động sản"} flush>
        {assets.data && assets.data.length === 0 ? (
          <Empty>Chưa có bất động sản nào</Empty>
        ) : !rows ? (
          <Empty>Đang tải…</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Tài khoản</th>
                <th>Vai trò</th>
                <th className="text-right">Số cổ phần</th>
                <th>Trạng thái</th>
                <th />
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
                  <td>{r.frozen ? <Badge tone="bad">Đang tạm khóa</Badge> : <Badge tone="ok">Bình thường</Badge>}</td>
                  <td className="text-right">
                    <button
                      className={r.frozen ? "btn btn-sm" : "btn btn-danger btn-sm"}
                      disabled={busy === `f-${r.user_id}`}
                      onClick={() => assetId != null && void toggle(assetId, r)}
                    >
                      {busy === `f-${r.user_id}` ? "…" : r.frozen ? "Mở khóa" : "Tạm khóa"}
                    </button>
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

export default function Page() {
  return (
    <AppShell allow={["compliance"]}>
      <FreezePage />
    </AppShell>
  );
}
