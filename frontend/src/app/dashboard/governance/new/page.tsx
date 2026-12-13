"use client";

import { Suspense } from "react";
import { AppShell } from "@/components/AppShell";
import { MotionWizard } from "@/components/governance/MotionWizard";

function WizardBody() {
  return <MotionWizard />;
}

export default function Page() {
  return (
    <AppShell allow={["admin", "compliance", "issuer", "investor"]}>
      <Suspense fallback={<p className="ds-muted text-sm">…</p>}>
        <WizardBody />
      </Suspense>
    </AppShell>
  );
}
