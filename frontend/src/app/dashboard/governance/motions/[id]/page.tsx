"use client";

import { useParams } from "next/navigation";
import { AppShell } from "@/components/AppShell";
import { MotionDetail } from "@/components/governance/MotionDetail";
import { useLanguage } from "@/context/LanguageContext";

export default function Page() {
  const params = useParams();
  const id = Number(params?.id);
  const { t } = useLanguage();
  return (
    <AppShell allow={["admin", "compliance", "issuer", "investor"]}>
      {Number.isFinite(id) && id > 0 ? (
        <MotionDetail motionId={id} />
      ) : (
        <p className="ds-muted">{t("common.invalidId", "Mã không hợp lệ")}</p>
      )}
    </AppShell>
  );
}
