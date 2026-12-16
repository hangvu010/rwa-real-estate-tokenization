"use client";

import { Suspense } from "react";
import { AppShell } from "@/components/AppShell";
import { TradingWorkspace } from "@/components/orderbook/TradingWorkspace";
import { useLanguage } from "@/context/LanguageContext";

function TradingFallback() {
  const { t } = useLanguage();
  return <p className="ds-empty">{t("trading.loading")}</p>;
}

export default function TradingPage() {
  return (
    <AppShell allow={["investor"]}>
      <Suspense fallback={<TradingFallback />}>
        <TradingWorkspace defaultTab="orderbook" />
      </Suspense>
    </AppShell>
  );
}
