"use client";

import { Suspense } from "react";
import { AppShell } from "@/components/AppShell";
import { OperationsWorkspace } from "@/components/operations/OperationsWorkspace";
import { useLanguage } from "@/context/LanguageContext";

function OpsFallback() {
  const { t } = useLanguage();
  return <p className="ds-empty">{t("common.loading", "Đang tải…")}</p>;
}

export default function OperationsPage() {
  return (
    <AppShell allow={["property_manager", "issuer", "auditor", "admin"]}>
      <Suspense fallback={<OpsFallback />}>
        <OperationsWorkspace />
      </Suspense>
    </AppShell>
  );
}
