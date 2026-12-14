"use client";

import { Suspense } from "react";
import { AppShell } from "@/components/AppShell";
import { CorporateActionsWorkspace } from "@/components/corporate/CorporateActionsWorkspace";
import { InvestorCorporateBlock } from "@/components/corporate/InvestorCorporateBlock";
import { useLanguage } from "@/context/LanguageContext";
import { useAuth } from "@/lib/auth";

function Fallback() {
  const { t } = useLanguage();
  return <p className="ds-empty">{t("common.loading", "Đang tải…")}</p>;
}

export default function CorporateActionsPage() {
  const { user } = useAuth();
  const role = user?.role_label;
  const isInvestor = role === "investor";

  return (
    <AppShell allow={["issuer", "admin", "investor"]}>
      <Suspense fallback={<Fallback />}>
        {isInvestor ? <InvestorCorporateBlock /> : <CorporateActionsWorkspace />}
      </Suspense>
    </AppShell>
  );
}
