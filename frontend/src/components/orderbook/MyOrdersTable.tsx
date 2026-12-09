"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { useShell } from "@/components/AppShell";
import { Button, Tag } from "@/components/ds/primitives";
import { useLanguage } from "@/context/LanguageContext";
import { api, type OrderItem } from "@/lib/api";
import { dateTime, shortAddr, tokens, usdc } from "@/lib/format";
import { signTypedData } from "@/lib/wallet";
import { ORDER_ERROR_I18N_KEY, ORDER_STATUS_I18N_KEY, ORDER_STATUS_TONE } from "./orderStates";

const CANCELLABLE_STATUSES = new Set(["open", "partially_filled", "halted"]);
const ACTIVE_STATUSES = new Set(["open", "partially_filled", "halted"]);

export function MyOrdersTable({
  orders,
  selectedAssetId,
  loading,
  onChanged,
}: {
  orders: OrderItem[];
  selectedAssetId: number | null;
  loading: boolean;
  onChanged: () => Promise<void> | void;
}) {
  const { t } = useLanguage();
  const { notify, fail } = useShell();
  const [assetScope, setAssetScope] = useState<"all" | "current">("all");
  const [statusFilter, setStatusFilter] = useState<"all" | "active" | "closed">("all");
  const [cancellingId, setCancellingId] = useState<number | null>(null);

  const visibleOrders = useMemo(() => {
    return orders.filter((o) => {
      if (assetScope === "current" && selectedAssetId != null && o.asset_id !== selectedAssetId) return false;
      if (statusFilter === "active" && !ACTIVE_STATUSES.has(o.status)) return false;
      if (statusFilter === "closed" && ACTIVE_STATUSES.has(o.status)) return false;
      return true;
    });
  }, [orders, assetScope, selectedAssetId, statusFilter]);

  async function handleCancel(order: OrderItem) {
    setCancellingId(order.id);
    try {
      const td = await api.cancelOrderTypedData(order.id);
      const signature = await signTypedData(td.signer, td.typed_data);
      await api.cancelOrder(order.id, signature);
      notify(t("trading.myOrders.cancelledOk").replace("{id}", String(order.id)));
      await onChanged();
    } catch (err) {
      fail(err);
    } finally {
      setCancellingId(null);
    }
  }

  return (
    <section className="ds-panel" aria-labelledby="sec-my-orders">
      <div className="ds-panel-head flex-wrap">
        <div className="flex items-center gap-2">
          <h2 id="sec-my-orders">{t("trading.myOrders.title")}</h2>
          <Tag tone="neutral">{visibleOrders.length}</Tag>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {selectedAssetId != null && (
            <div className="inline-flex rounded-[var(--ds-r-control)] border border-[var(--ds-line)] bg-[var(--ds-paper)] p-0.5">
              <button
                type="button"
                aria-pressed={assetScope === "all"}
                onClick={() => setAssetScope("all")}
                className={`ds-btn ds-btn-sm ${assetScope === "all" ? "ds-btn-secondary" : "ds-btn-quiet"}`}
              >
                {t("trading.myOrders.filterAllAssets")}
              </button>
              <button
                type="button"
                aria-pressed={assetScope === "current"}
                onClick={() => setAssetScope("current")}
                className={`ds-btn ds-btn-sm ${assetScope === "current" ? "ds-btn-secondary" : "ds-btn-quiet"}`}
              >
                {t("trading.myOrders.filterCurrentAsset")}
              </button>
            </div>
          )}
          <div className="inline-flex rounded-[var(--ds-r-control)] border border-[var(--ds-line)] bg-[var(--ds-paper)] p-0.5">
            {(
              [
                ["all", "trading.myOrders.filterAll"],
                ["active", "trading.myOrders.filterActive"],
                ["closed", "trading.myOrders.filterClosed"],
              ] as const
            ).map(([key, labelKey]) => (
              <button
                key={key}
                type="button"
                aria-pressed={statusFilter === key}
                onClick={() => setStatusFilter(key)}
                className={`ds-btn ds-btn-sm ${statusFilter === key ? "ds-btn-secondary" : "ds-btn-quiet"}`}
              >
                {t(labelKey)}
              </button>
            ))}
          </div>
        </div>
      </div>

      {loading && orders.length === 0 ? (
        <div className="ds-empty">{t("trading.syncing")}</div>
      ) : visibleOrders.length === 0 ? (
        <div className="ds-empty">{t("trading.myOrders.empty")}</div>
      ) : (
        <div className="overflow-x-auto">
          <table className="ds-table">
            <thead>
              <tr>
                <th>{t("trading.myOrders.colAsset")}</th>
                <th>{t("trading.myOrders.colSide")}</th>
                <th className="r">{t("trading.myOrders.colPrice")}</th>
                <th className="r">{t("trading.myOrders.colAmount")}</th>
                <th className="r">{t("trading.myOrders.colFilled")}</th>
                <th>{t("trading.myOrders.colStatus")}</th>
                <th>{t("trading.myOrders.colExpiry")}</th>
                <th>{t("trading.myOrders.colError")}</th>
                <th className="r">{t("trading.myOrders.colAction")}</th>
              </tr>
            </thead>
            <tbody>
              {visibleOrders.map((o) => {
                const statusKey = ORDER_STATUS_I18N_KEY[o.status] ?? "";
                const statusLabel = statusKey ? t(statusKey, o.status) : o.status;
                const statusTone = ORDER_STATUS_TONE[o.status] ?? "neutral";
                const errKey = o.error_code ? ORDER_ERROR_I18N_KEY[o.error_code] : undefined;
                const errLabel = o.error_code ? (errKey ? t(errKey, o.error_code) : o.error_code) : null;
                const canCancel = CANCELLABLE_STATUSES.has(o.status);

                return (
                  <tr key={o.id}>
                    <td>
                      <Link href={`/dashboard/assets/${o.asset_id}`} className="ds-asset-name">
                        {o.asset_symbol || `#${o.asset_id}`}
                      </Link>
                      <div className="ds-faint text-xs">
                        #{o.id} · <span className="ds-hash">{shortAddr(o.maker)}</span>
                      </div>
                    </td>
                    <td>
                      <Tag tone={o.side === "buy" ? "good" : "bad"}>
                        {o.side === "buy" ? t("trading.form.buy") : t("trading.form.sell")}
                      </Tag>
                    </td>
                    <td className="r num nowrap">{usdc(o.price_raw, false)}</td>
                    <td className="r num nowrap">{tokens(o.amount_raw)}</td>
                    <td className="r num nowrap">
                      {tokens(o.filled_raw)} / {tokens(o.amount_raw)}
                    </td>
                    <td>
                      <div className="flex flex-wrap items-center gap-1">
                        <Tag tone={statusTone}>{statusLabel}</Tag>
                        {o.error_code && <Tag tone="bad">{t("trading.status.error")}</Tag>}
                      </div>
                    </td>
                    <td className="num nowrap ds-faint text-xs">{dateTime(o.expiry)}</td>
                    <td className="text-xs">
                      {errLabel ? (
                        <span className="text-[var(--ds-red)]">{errLabel}</span>
                      ) : (
                        <span className="ds-faint">—</span>
                      )}
                    </td>
                    <td className="r nowrap">
                      {canCancel ? (
                        <Button
                          variant="danger"
                          size="sm"
                          disabled={cancellingId === o.id}
                          onClick={() => void handleCancel(o)}
                        >
                          {cancellingId === o.id ? t("trading.myOrders.cancelling") : t("trading.myOrders.cancel")}
                        </Button>
                      ) : (
                        <span className="ds-faint text-xs">—</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
