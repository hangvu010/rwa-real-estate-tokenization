"use client";

import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { PageHead } from "@/components/ds/workflow";
import { useLanguage } from "@/context/LanguageContext";
import { EscrowListingsTab } from "./EscrowListingsTab";
import { OrderBookTab } from "./OrderBookTab";

export type TradingTab = "orderbook" | "escrow";

export function TradingWorkspace({ defaultTab }: { defaultTab: TradingTab }) {
  const { t } = useLanguage();
  const searchParams = useSearchParams();
  const tabParam = searchParams.get("tab");
  const assetParam = searchParams.get("asset");
  const parsedAsset = assetParam ? Number(assetParam) : NaN;
  const initialAssetId = Number.isInteger(parsedAsset) && parsedAsset > 0 ? parsedAsset : null;

  const resolvedFromUrl: TradingTab =
    tabParam === "orderbook"
      ? "orderbook"
      : tabParam === "escrow"
        ? "escrow"
        : initialAssetId != null
          ? "orderbook"
          : defaultTab;

  const [tab, setTab] = useState<TradingTab>(resolvedFromUrl);

  useEffect(() => {
    setTab(resolvedFromUrl);
  }, [resolvedFromUrl]);

  return (
    <>
      <PageHead title={t("trading.title")} sub={t("trading.subtitle")} />

      <div className="ds-panel mb-5">
        <div className="ds-tabs" role="tablist" aria-label={t("trading.title")}>
          <button
            type="button"
            role="tab"
            id="tab-orderbook"
            aria-selected={tab === "orderbook"}
            aria-controls="panel-orderbook"
            onClick={() => setTab("orderbook")}
          >
            {t("trading.tab.orderbook")}
          </button>
          <button
            type="button"
            role="tab"
            id="tab-escrow"
            aria-selected={tab === "escrow"}
            aria-controls="panel-escrow"
            onClick={() => setTab("escrow")}
          >
            {t("trading.tab.escrow")}
          </button>
        </div>
      </div>

      {tab === "orderbook" ? (
        <div id="panel-orderbook" role="tabpanel" aria-labelledby="tab-orderbook">
          <OrderBookTab initialAssetId={initialAssetId} />
        </div>
      ) : (
        <div id="panel-escrow" role="tabpanel" aria-labelledby="tab-escrow">
          <EscrowListingsTab />
        </div>
      )}
    </>
  );
}
