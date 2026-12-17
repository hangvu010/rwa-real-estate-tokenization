"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { AssetStateTag, DossierTrack, PageHead, n0 } from "@/components/ds/workflow";
import { useLanguage } from "@/context/LanguageContext";
import { api, type Dossier } from "@/lib/api";
import { isoTime } from "@/lib/format";
import { useData } from "@/lib/useData";

function nextStepKey(d: Dossier, role: string): string {
  if (role === "auditor" || role === "appraiser") return "ops.dossier.next.view";
  if (role === "issuer") {
    if (d.state === "draft") return "ops.dossier.next.complete";
    if (d.state === "needs_info") return "ops.dossier.next.addInfo";
    if (d.state === "approved" && !d.token_address) return "ops.dossier.next.tokenize";
    if (d.state === "approved") return "ops.dossier.next.createOffering";
    if (d.state === "offering") return "ops.dossier.next.trackOffering";
    return "ops.dossier.next.waitReview";
  }
  if (d.state === "submitted") return "ops.dossier.next.takeLegal";
  if (d.state === "legal_review") return "ops.dossier.next.legalReview";
  if (d.state === "listing_review") {
    return role === "admin" ? "ops.dossier.next.approveListing" : "ops.dossier.next.waitAdmin";
  }
  return "ops.dossier.next.noAction";
}

function DossiersPage() {
  const { role, fail } = useShell();
  const { t } = useLanguage();
  const router = useRouter();
  useEffect(() => {
    if (role === "issuer") router.replace("/dashboard");
  }, [role, router]);
  const list = useData(() => api.dossiers(), fail);
  const rows = list.data;
  return (
    <>
      <PageHead title={t("ops.dossier.list.title")} sub={t("ops.dossier.list.sub")} />
      <section className="ds-panel" aria-label={t("ops.dossier.list.aria")}>
        {rows == null ? (
          <p className="ds-empty">{t("ops.dossier.list.loading")}</p>
        ) : rows.length === 0 ? (
          <div className="ds-empty">
            <p>{t("ops.dossier.list.empty")}</p>
          </div>
        ) : (
          <table className="ds-table">
            <thead>
              <tr>
                <th>{t("ops.dossier.list.colAsset")}</th>
                <th>{t("ops.dossier.list.colState")}</th>
                <th>{t("ops.dossier.list.colProgress")}</th>
                <th className="r">{t("ops.dossier.list.colSupply")}</th>
                <th>{t("ops.dossier.list.colUpdated")}</th>
                <th>{t("ops.dossier.list.colNext")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((d) => (
                <tr key={d.id}>
                  <td>
                    <Link className="ds-asset-name" href={`/dashboard/dossiers/${d.id}`}>
                      {d.title}
                    </Link>
                    <div className="ds-parcel">
                      {d.certificate_no
                        ? t("ops.dossier.list.certPrefix", { no: d.certificate_no })
                        : t("ops.dossier.list.noCert")}
                    </div>
                  </td>
                  <td>
                    <AssetStateTag state={d.state} />
                  </td>
                  <td>
                    <DossierTrack d={d} />
                  </td>
                  <td className="r num">{n0(d.max_supply_tokens)}</td>
                  <td className="nowrap ds-muted">{isoTime(d.updated_at)}</td>
                  <td>
                    <Link href={`/dashboard/dossiers/${d.id}`} className="ds-btn ds-btn-secondary ds-btn-sm">
                      {t(nextStepKey(d, role))}
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["issuer", "compliance", "admin", "appraiser", "auditor"]}>
      <DossiersPage />
    </AppShell>
  );
}
