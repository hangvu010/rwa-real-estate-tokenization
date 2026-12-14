"use client";

import { Suspense } from "react";
import { AppShell } from "@/components/AppShell";
import { DisclosuresWorkspace } from "@/components/disclosures/DisclosuresWorkspace";
import { useLanguage } from "@/context/LanguageContext";

function Fallback() {
  const { t } = useLanguage();
  return <p className="ds-empty">{t("common.loading", "Đang tải…")}</p>;
}

export default function DisclosuresPage() {
  return (
    <AppShell allow={["issuer", "admin"]}>
      <Suspense fallback={<Fallback />}>
        <DisclosuresWorkspace />
      </Suspense>
    </AppShell>
  );
}
