"use client";

import { Suspense } from "react";
import { AppShell } from "@/components/AppShell";
import { OperationsWorkspace } from "@/components/operations/OperationsWorkspace";

export default function OperationsPage() {
  return (
    <AppShell allow={["property_manager", "issuer", "auditor", "admin"]}>
      <Suspense fallback={<p className="ds-empty">Đang tải…</p>}>
        <OperationsWorkspace />
      </Suspense>
    </AppShell>
  );
}
