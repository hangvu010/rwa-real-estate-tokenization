"use client";

import { useEffect, useState } from "react";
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

  useEffect(() => {
    if (assetId == null && assets.data && assets.data.length > 0) setAssetId(assets.data[0].id);
  }, [assets.data, assetId]);

  useEffect(() => {
    if (assetId == null) return;
    setRows(null);
    api.freezes(assetId).then(setRows).catch(fail);
  }, [assetId, fail]);

  const asset = assets.data?.find((a) => a.id === assetId);
  const holders = (rows ?? []).filter((r) => r.role_label === "issuer" || r.role_label === "investor");

  const toggle = (r: FreezeRow) =>
    run(`f-${r.user_id}`, async () => {
      if (assetId == null) return;
      try {
        await api.setFrozen({ asset_id: assetId, user_id: r.user_id, frozen: !r.frozen });
        notify(`${r.frozen ? "Đã mở băng" : "Đã đóng băng"} ${r.display_name}`);
        setRows(await api.freezes(assetId));
      } catch (e) {
        fail(e);
      }
    });

  return (
    <>
      <PageHeader
        title="Đóng băng tài khoản"
        actions={
          <select
            className="input w-72"
            value={assetId ?? ""}
            onChange={(e) => setAssetId(Number(e.target.value))}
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
      <Card title={asset ? `${asset.title} · ${asset.symbol}` : "Tài sản"} flush>
        {assets.data && assets.data.length === 0 ? (
          <Empty>Chưa có token</Empty>
        ) : !rows ? (
          <Empty>Đang tải…</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Ví</th>
                <th>Vai trò</th>
                <th className="text-right">Số dư</th>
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
                  <td>{r.frozen ? <Badge tone="bad">Đóng băng</Badge> : <Badge tone="ok">Bình thường</Badge>}</td>
                  <td className="text-right">
                    <button
                      className={r.frozen ? "btn btn-sm" : "btn btn-danger btn-sm"}
                      disabled={busy === `f-${r.user_id}`}
                      onClick={() => void toggle(r)}
                    >
                      {busy === `f-${r.user_id}` ? "…" : r.frozen ? "Mở băng" : "Đóng băng"}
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
