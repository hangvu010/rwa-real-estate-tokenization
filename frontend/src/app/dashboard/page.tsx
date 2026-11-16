"use client";

import { AppShell, useShell } from "@/components/AppShell";
import { AdminHome } from "@/components/roles/AdminHome";
import { ComplianceHome } from "@/components/roles/ComplianceHome";
import { InvestorHome } from "@/components/roles/InvestorHome";
import { IssuerHome } from "@/components/roles/IssuerHome";

function Home() {
  const { role } = useShell();
  if (role === "admin") return <AdminHome />;
  if (role === "compliance") return <ComplianceHome />;
  if (role === "issuer") return <IssuerHome />;
  return <InvestorHome />;
}

export default function DashboardPage() {
  return (
    <AppShell>
      <Home />
    </AppShell>
  );
}
