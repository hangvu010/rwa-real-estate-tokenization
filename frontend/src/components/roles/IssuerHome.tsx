"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { useShell } from "@/components/AppShell";
import { Tag } from "@/components/ds/primitives";
import { AssetStateTag, DossierTrack, PageHead, issuerNext, musdc } from "@/components/ds/workflow";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { useLanguage } from "@/context/LanguageContext";
import { api, type Dossier } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { isoTime, subtypeLabel } from "@/lib/format";
import { useData } from "@/lib/useData";

type Row =
  | { kind: "dossier"; key: string; d: Dossier; title: string; sub: string; ref: string; updated: string | null }
  | {
      kind: "legacy";
      key: string;
      id: number;
      title: string;
      sub: string;
      ref: string;
      valuation: string;
      updated: string | null;
    };

const GROUPS: { key: string; labelKey: string; match: (r: Row) => boolean }[] = [
  { key: "all", labelKey: "issuerHome.filter.all", match: () => true },
  { key: "mine", labelKey: "issuerHome.filter.mine", match: (r) => r.kind === "dossier" && issuerNext(r.d).mine },
  {
    key: "review",
    labelKey: "issuerHome.filter.review",
    match: (r) => r.kind === "dossier" && ["submitted", "legal_review", "needs_info", "listing_review"].includes(r.d.state),
  },
  {
    key: "live",
    labelKey: "issuerHome.filter.live",
    match: (r) => r.kind === "legacy" || ["approved", "offering", "operating", "liquidating"].includes(r.d.state),
  },
  {
    key: "closed",
    labelKey: "issuerHome.filter.closed",
    match: (r) => r.kind === "dossier" && ["rejected", "offering_failed", "closed"].includes(r.d.state),
  },
];

const NEW_DOSSIER = "/dashboard/dossiers/new";

export function IssuerHome() {
  const { user } = useAuth();
  const { notify, fail } = useShell();
  const { lang, t } = useLanguage();
  const dossiers = useData(() => api.dossiers(), fail);
  const assets = useData(api.listAssets, fail);
  const [group, setGroup] = useState("all");
  const [q, setQ] = useState("");

  const rows = useMemo<Row[] | null>(() => {
    if (!dossiers.data || !assets.data) return null;
    const fromDossier = new Set(dossiers.data.map((d) => d.real_estate_id).filter((x): x is number => x != null));
    const symbols = new Map(assets.data.map((a) => [a.id, a.symbol]));
    const out: Row[] = dossiers.data.map((d) => ({
      kind: "dossier",
      key: `d${d.id}`,
      d,
      title: d.title,
      sub: [subtypeLabel(d.subtype, lang), d.address].filter(Boolean).join(", "),
      ref: [d.certificate_no && `GCN ${d.certificate_no}`, d.real_estate_id && symbols.get(d.real_estate_id)]
        .filter(Boolean)
        .join(" · "),
      updated: d.updated_at,
    }));
    for (const a of assets.data) {
      if (a.issuer_id !== user?.id || a.status === "draft" || !a.token_address || fromDossier.has(a.id)) continue;
      out.push({
        kind: "legacy",
        key: `a${a.id}`,
        id: a.id,
        title: a.title,
        sub: [subtypeLabel(a.subtype, lang), a.location].filter(Boolean).join(", "),
        ref: a.symbol,
        valuation: a.valuation ?? "0",
        updated: a.created_at ?? null,
      });
    }
    const ts = (s: string | null) => (s ? new Date(/[zZ]$/.test(s) ? s : `${s}Z`).getTime() : 0);
    return out.sort((x, y) => ts(y.updated) - ts(x.updated));
  }, [dossiers.data, assets.data, user?.id, lang]);

  const needle = q.trim().toLowerCase();
  const g = GROUPS.find((x) => x.key === group)!;
  const shown = (rows ?? []).filter(
    (r) => g.match(r) && (!needle || `${r.title} ${r.sub} ${r.ref}`.toLowerCase().includes(needle))
  );

  return (
    <>
      <PageHead
        title={t("issuerHome.title")}
        sub={t("issuerHome.sub")}
        actions={
          <>
            <ExportCsvButton path="/export/assets.csv" filename="assets.csv" onError={(m) => notify(m, "err")} />
            <Link href={NEW_DOSSIER} className="ds-btn ds-btn-primary">
              {t("issuerHome.newDossier")}
            </Link>
          </>
        }
      />

      <section className="ds-panel" aria-labelledby="assets-h">
        <div className="ds-panel-head">
          <h2 id="assets-h">{t("issuerHome.tableTitle")}</h2>
          <input
            className="ds-input ds-search"
            type="search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder={t("issuerHome.searchPh")}
            aria-label={t("issuerHome.searchAria")}
          />
        </div>
        <div className="ds-filter" role="group" aria-label={t("issuerHome.filterAria")}>
          {GROUPS.map((x) => (
            <button key={x.key} type="button" aria-pressed={group === x.key} onClick={() => setGroup(x.key)}>
              {t(x.labelKey)}
              <span className="num">{(rows ?? []).filter(x.match).length}</span>
            </button>
          ))}
        </div>

        {rows == null ? (
          <p className="ds-empty">{t("issuerHome.loading")}</p>
        ) : rows.length === 0 ? (
          <div className="ds-empty">
            <p>{t("issuerHome.empty")}</p>
            <Link href={NEW_DOSSIER} className="ds-btn ds-btn-primary">
              {t("issuerHome.newDossier")}
            </Link>
          </div>
        ) : shown.length === 0 ? (
          <p className="ds-empty">{t("issuerHome.noMatch")}</p>
        ) : (
          <table className="ds-table">
            <thead>
              <tr>
                <th>{t("issuerHome.col.asset")}</th>
                <th>{t("issuerHome.col.status")}</th>
                <th>{t("issuerHome.col.progress")}</th>
                <th className="r">{t("issuerHome.col.valuation")}</th>
                <th>{t("issuerHome.col.next")}</th>
                <th>{t("issuerHome.col.updated")}</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((r) => {
                const next =
                  r.kind === "dossier"
                    ? issuerNext(r.d, lang)
                    : { label: t("wf.next.operateAsset"), who: t("common.you"), href: `/dashboard/assets/${r.id}`, mine: false };
                const href = r.kind === "dossier" ? `/dashboard/dossiers/${r.d.id}` : `/dashboard/assets/${r.id}`;
                const valuation = r.kind === "dossier" ? r.d.valuation_raw : r.valuation;
                return (
                  <tr key={r.key}>
                    <td>
                      <Link className="ds-asset-name" href={href}>
                        {r.title}
                      </Link>
                      <div className="ds-faint" style={{ fontSize: 12 }}>
                        {r.sub}
                      </div>
                      {r.ref && <div className="ds-parcel">{r.ref}</div>}
                    </td>
                    <td>
                      {r.kind === "dossier" ? (
                        <AssetStateTag state={r.d.state} />
                      ) : (
                        <Tag tone="closed">{t("issuerHome.legacyTag")}</Tag>
                      )}
                    </td>
                    <td>
                      {r.kind === "dossier" ? (
                        <DossierTrack d={r.d} />
                      ) : (
                        <span className="ds-faint" style={{ fontSize: 12 }}>
                          {t("issuerHome.legacyTrack")}
                        </span>
                      )}
                    </td>
                    <td className="r num">
                      {valuation && valuation !== "0" ? (
                        musdc(valuation, lang)
                      ) : (
                        <span className="ds-faint">{t("issuerHome.unvalued")}</span>
                      )}
                    </td>
                    <td>
                      <Link
                        href={next.href}
                        className={`ds-btn ds-btn-sm ${next.mine ? "ds-btn-primary" : "ds-btn-secondary"}`}
                      >
                        {next.label}
                      </Link>
                      {next.who && (
                        <div className="ds-faint" style={{ fontSize: 12, marginTop: 4 }}>
                          {next.mine ? t("issuerHome.yourTurn") : t("issuerHome.assignedTo", { who: next.who })}
                        </div>
                      )}
                    </td>
                    <td className="nowrap num ds-muted">{isoTime(r.updated, lang)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}
