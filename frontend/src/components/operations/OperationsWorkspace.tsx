"use client";

import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useShell } from "@/components/AppShell";
import { PageHead } from "@/components/ds/workflow";
import { useLanguage } from "@/context/LanguageContext";
import { api, type Asset } from "@/lib/api";
import { useData } from "@/lib/useData";
import { IncidentsTab } from "./IncidentsTab";
import { LeasesTab } from "./LeasesTab";
import { LedgerTab } from "./LedgerTab";

export type OpsTab = "leases" | "ledger" | "incidents";

export function OperationsWorkspace() {
  const { fail, role, notify } = useShell();
  const { t } = useLanguage();
  const searchParams = useSearchParams();
  const canWrite = role === "property_manager";

  const assets = useData(api.listAssets, fail);
  const tokenized = useMemo(
    () => (assets.data ?? []).filter((a) => !!a.token_address),
    [assets.data],
  );

  const assetParam = searchParams.get("asset");
  const parsedAsset = assetParam ? Number(assetParam) : NaN;
  const tabParam = searchParams.get("tab");

  const [assetId, setAssetId] = useState<number | null>(null);
  const [tab, setTab] = useState<OpsTab>(
    tabParam === "ledger" || tabParam === "incidents" || tabParam === "leases" ? tabParam : "leases",
  );

  useEffect(() => {
    if (Number.isInteger(parsedAsset) && parsedAsset > 0) {
      setAssetId(parsedAsset);
      return;
    }
    if (assetId == null && tokenized.length > 0) {
      setAssetId(tokenized[0].id);
    }
  }, [parsedAsset, tokenized, assetId]);

  useEffect(() => {
    if (tabParam === "ledger" || tabParam === "incidents" || tabParam === "leases") {
      setTab(tabParam);
    }
  }, [tabParam]);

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
              onChange={(e) => setAssetId(e.target.value ? Number(e.target.value) : null)}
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
              onClick={() => setTab(id)}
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
          <LeasesTab assetId={assetId} canWrite={canWrite} onNotify={notify} onFail={fail} />
        </div>
      ) : tab === "ledger" ? (
        <div id="panel-ledger" role="tabpanel" aria-labelledby="tab-ledger">
          <LedgerTab assetId={assetId} canWrite={canWrite} onNotify={notify} onFail={fail} />
        </div>
      ) : (
        <div id="panel-incidents" role="tabpanel" aria-labelledby="tab-incidents">
          <IncidentsTab assetId={assetId} canWrite={canWrite} onNotify={notify} onFail={fail} />
        </div>
      )}
    </div>
  );
}
