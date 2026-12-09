"use client";

import { Suspense } from "react";
import { AppShell } from "@/components/AppShell";
import { TradingWorkspace } from "@/components/orderbook/TradingWorkspace";

export default function TradingPage() {
  return (
    <AppShell allow={["investor"]}>
      <Suspense fallback={<p className="ds-empty">Đang tải…</p>}>
        <TradingWorkspace defaultTab="orderbook" />
      </Suspense>
    </AppShell>
  );
}
