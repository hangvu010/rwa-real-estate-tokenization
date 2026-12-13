"use client";

import { useMemo, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useShell } from "@/components/AppShell";
import { PageHead } from "@/components/ds/workflow";
import { useLanguage } from "@/context/LanguageContext";
import { api, type Asset } from "@/lib/api";
import { useData } from "@/lib/useData";
import { IncidentsTab } from "./IncidentsTab";
import { LeasesTab } from "./LeasesTab";
import { LedgerTab } from "./LedgerTab";

export type OpsTab = "leases" | "ledger" | "incidents";

function parseTab(raw: string | null): OpsTab | null {
  if (raw === "leases" || raw === "ledger" || raw === "incidents") return raw;
  return null;
}

export function OperationsWorkspace() {
  const { fail, role, notify } = useShell();
  const { t } = useLanguage();
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const canWrite = role === "property_manager";

  const assets = useData(api.listAssets, fail);
  const tokenized = useMemo(
    () => (assets.data ?? []).filter((a) => !!a.token_address),
    [assets.data],
  );

  const urlAssetRaw = searchParams.get("asset");
  const urlAssetNum = urlAssetRaw ? Number(urlAssetRaw) : NaN;
  const urlAssetId = Number.isInteger(urlAssetNum) && urlAssetNum > 0 ? urlAssetNum : null;
  const urlTab = parseTab(searchParams.get("tab"));

  // Local picks win until URL catches up; URL is source of truth when present.
  const [pickedAssetId, setPickedAssetId] = useState<number | null>(null);
  const [pickedTab, setPickedTab] = useState<OpsTab | null>(null);

  const assetId = pickedAssetId ?? urlAssetId ?? (tokenized[0]?.id ?? null);
  const tab: OpsTab = pickedTab ?? urlTab ?? "leases";

  const replaceQuery = (next: { asset?: number | null; tab?: OpsTab }) => {
    const params = new URLSearchParams(searchParams.toString());
    if (next.asset != null) params.set("asset", String(next.asset));
    if (next.tab) params.set("tab", next.tab);
    const qs = params.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname);
  };

  const onSelectAsset = (id: number | null) => {
    setPickedAssetId(id);
    if (id != null) replaceQuery({ asset: id, tab });
  };

  const onSelectTab = (next: OpsTab) => {
    setPickedTab(next);
    if (assetId != null) replaceQuery({ asset: assetId, tab: next });
    else replaceQuery({ tab: next });
  };

  const selected: Asset | undefined = tokenized.find((a) => a.id === assetId);

  return (
    <div className="ds-stack">
      <PageHead
        title={t("ops.title", "Vận hành tài sản")}
        sub={t(
          "ops.subtitle",
          "Hợp đồng thuê, sổ thu chi và sự cố bảo trì — mỗi dòng có chứng từ hash.",
        )}
      />

      <section className="ds-panel" aria-label={t("ops.assetLabel", "Tài sản")}>
        <div className="ds-panel-body ds-stack">
          <label className="ds-field">
            <span>{t("ops.assetLabel", "Tài sản")}</span>
            <select
              className="ds-input"
              value={assetId ?? ""}
              onChange={(e) => onSelectAsset(e.target.value ? Number(e.target.value) : null)}
            >
              {tokenized.length === 0 ? (
                <option value="">{t("ops.noAssets", "Chưa có tài sản token hóa")}</option>
              ) : (
                tokenized.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.title} ({a.symbol})
                  </option>
                ))
              )}
            </select>
          </label>
          {!canWrite && (
            <p className="ds-muted text-[13px]">{t("ops.readOnly", "Chế độ chỉ đọc")}</p>
          )}
        </div>
      </section>

      <div className="ds-panel">
        <div className="ds-tabs" role="tablist" aria-label={t("ops.title", "Vận hành tài sản")}>
          {(
            [
              ["leases", t("ops.tab.leases", "Hợp đồng thuê")],
              ["ledger", t("ops.tab.ledger", "Sổ thu chi")],
              ["incidents", t("ops.tab.incidents", "Sự cố và bảo trì")],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              id={`tab-${id}`}
              aria-selected={tab === id}
              aria-controls={`panel-${id}`}
              onClick={() => onSelectTab(id)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {!assetId || !selected ? (
        <p className="ds-empty">{t("ops.pickAsset", "Chọn một tài sản để xem vận hành.")}</p>
      ) : tab === "leases" ? (
        <div id="panel-leases" role="tabpanel" aria-labelledby="tab-leases">
          <LeasesTab key={assetId} assetId={assetId} canWrite={canWrite} onNotify={notify} onFail={fail} />
        </div>
      ) : tab === "ledger" ? (
        <div id="panel-ledger" role="tabpanel" aria-labelledby="tab-ledger">
          <LedgerTab key={assetId} assetId={assetId} canWrite={canWrite} onNotify={notify} onFail={fail} />
        </div>
      ) : (
        <div id="panel-incidents" role="tabpanel" aria-labelledby="tab-incidents">
          <IncidentsTab key={assetId} assetId={assetId} canWrite={canWrite} onNotify={notify} onFail={fail} />
        </div>
      )}
    </div>
  );
}
