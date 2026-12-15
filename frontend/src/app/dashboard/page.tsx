"use client";

import { AppShell, useShell } from "@/components/AppShell";
import { AdminHome } from "@/components/roles/AdminHome";
import { AppraiserHome } from "@/components/roles/AppraiserHome";
import { AuditorHome } from "@/components/roles/AuditorHome";
import { ComplianceHome } from "@/components/roles/ComplianceHome";
import { InvestorHome } from "@/components/roles/InvestorHome";
import { IssuerHome } from "@/components/roles/IssuerHome";
import { PropertyManagerHome } from "@/components/roles/PropertyManagerHome";

function Home() {
  const { role } = useShell();
  if (role === "admin") return <AdminHome />;
  if (role === "compliance") return <ComplianceHome />;
  if (role === "issuer") return <IssuerHome />;
  if (role === "appraiser") return <AppraiserHome />;
  if (role === "property_manager") return <PropertyManagerHome />;
  if (role === "auditor") return <AuditorHome />;
  return <InvestorHome />;
}

export default function DashboardPage() {
  return (
    <AppShell>
      <Home />
    </AppShell>
  );
}
