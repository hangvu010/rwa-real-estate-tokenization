"use client";

import { useParams } from "next/navigation";
import { AppShell } from "@/components/AppShell";
import { MotionDetail } from "@/components/governance/MotionDetail";

export default function Page() {
  const params = useParams();
  const id = Number(params?.id);
  return (
    <AppShell allow={["admin", "compliance", "issuer", "investor"]}>
      {Number.isFinite(id) && id > 0 ? <MotionDetail motionId={id} /> : <p className="ds-muted">Invalid id</p>}
    </AppShell>
  );
}
