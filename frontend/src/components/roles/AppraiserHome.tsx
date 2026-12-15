"use client";

import Link from "next/link";
import { useMemo } from "react";
import { useShell } from "@/components/AppShell";
import { Tag } from "@/components/ds/primitives";
import { AssetStateTag, PageHead, musdc, n0 } from "@/components/ds/workflow";
import { useLanguage } from "@/context/LanguageContext";
import { api, valuationApi, type Dossier, type ValuationAsset } from "@/lib/api";
import { SUBTYPE_LABEL, isoTime, shortAddr } from "@/lib/format";
import { useData } from "@/lib/useData";

function needsAppraisal(d: Dossier): boolean {
  return (!d.valuation_raw || d.valuation_raw === "0") && (d.appraisals?.length ?? 0) < 2;
}

export function AppraiserHome() {
  const { fail } = useShell();
  const { t } = useLanguage();
  const dossiers = useData(() => api.dossiers(), fail);
  const assets = useData(valuationApi.assets, fail);

  const sortedDossiers = useMemo(() => {
    const list = [...(dossiers.data ?? [])];
    list.sort((a, b) => Number(needsAppraisal(b)) - Number(needsAppraisal(a)) || b.id - a.id);
    return list;
  }, [dossiers.data]);

  const missingDossierCount = sortedDossiers.filter(needsAppraisal).length;
  const valAssets: ValuationAsset[] = assets.data ?? [];
  const needOracleCount = valAssets.filter((a) => !a.onchain || !a.onchain.fresh || a.onchain.flagged).length;

  return (
    <div className="ds-stack">
      <PageHead
        title={t("roles.appraiser.title", "Hồ sơ cần định giá")}
        sub={t(
          "roles.appraiser.sub",
          "Lập ước tính AI, ký chứng thư định giá EIP-712 và theo dõi trạng thái ghi nhận trên ValuationOracle.",
        )}
        actions={
          <Link href="/dashboard/valuation" className="ds-btn ds-btn-primary">
            {t("roles.appraiser.openValuation", "Mở màn định giá")}
          </Link>
        }
      />

      <dl className="ds-figures" style={{ background: "var(--ds-surface)", paddingInline: 20, borderRadius: "var(--ds-r-panel)", border: "1px solid var(--ds-line)" }}>
        <div>
          <dt>{t("roles.appraiser.kpi.needDossiers", "Hồ sơ chưa đủ định giá")}</dt>
          <dd className="num">{dossiers.data ? n0(missingDossierCount) : "…"}</dd>
        </div>
        <div>
          <dt>{t("roles.appraiser.kpi.totalDossiers", "Tổng hồ sơ phát hành")}</dt>
          <dd className="num">{dossiers.data ? n0(sortedDossiers.length) : "…"}</dd>
        </div>
        <div>
          <dt>{t("roles.appraiser.kpi.needOracle", "Token cần cập nhật oracle")}</dt>
          <dd className="num">{assets.data ? n0(needOracleCount) : "…"}</dd>
        </div>
        <div>
          <dt>{t("roles.appraiser.kpi.totalTokens", "Tài sản đã token hóa")}</dt>
          <dd className="num">{assets.data ? n0(valAssets.length) : "…"}</dd>
        </div>
      </dl>

      <section className="ds-panel" aria-labelledby="appraiser-dossiers">
        <div className="ds-panel-head">
          <h2 id="appraiser-dossiers">{t("roles.appraiser.dossiersTitle", "Hồ sơ phát hành chờ / đã định giá")}</h2>
          <Link href="/dashboard/dossiers" className="ds-btn ds-btn-quiet ds-btn-sm">
            {t("roles.appraiser.allDossiers", "Xem tất cả hồ sơ")}
          </Link>
        </div>
        {!dossiers.data ? (
          <p className="ds-empty">{t("common.loading", "Đang tải…")}</p>
        ) : sortedDossiers.length === 0 ? (
          <p className="ds-empty">{t("roles.appraiser.noDossiers", "Chưa có hồ sơ phát hành nào.")}</p>
        ) : (
          <table className="ds-table">
            <thead>
              <tr>
                <th>{t("roles.appraiser.col.asset", "Tài sản")}</th>
                <th>{t("roles.appraiser.col.state", "Trạng thái")}</th>
                <th className="r">{t("roles.appraiser.col.valuation", "Định giá (mUSDC)")}</th>
                <th className="r">{t("roles.appraiser.col.signedCount", "Chữ ký thẩm định")}</th>
                <th>{t("roles.appraiser.col.updated", "Cập nhật")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {sortedDossiers.map((d) => {
                const need = needsAppraisal(d);
                return (
                  <tr key={d.id}>
                    <td>
                      <Link className="ds-asset-name" href={`/dashboard/dossiers/${d.id}`}>
                        {d.title}
                      </Link>
                      <div className="ds-parcel">
                        {[SUBTYPE_LABEL[d.subtype] ?? d.subtype, d.address, d.area_m2 ? `${n0(d.area_m2)} m²` : null]
                          .filter(Boolean)
                          .join(" · ")}
                      </div>
                    </td>
                    <td>
                      <AssetStateTag state={d.state} />
                    </td>
                    <td className="r num">
                      {d.valuation_raw && d.valuation_raw !== "0" ? musdc(d.valuation_raw) : <Tag tone="action">{t("roles.appraiser.unvalued", "Chưa định giá")}</Tag>}
                    </td>
                    <td className="r num">
                      <Tag tone={(d.appraisals?.length ?? 0) >= 2 ? "good" : "neutral"}>
                        {d.appraisals?.length ?? 0}/2
                      </Tag>
                    </td>
                    <td className="nowrap ds-muted">{isoTime(d.updated_at)}</td>
                    <td className="r">
                      {d.real_estate_id ? (
                        <Link
                          href="/dashboard/valuation"
                          className={need ? "ds-btn ds-btn-primary ds-btn-sm" : "ds-btn ds-btn-secondary ds-btn-sm"}
                        >
                          {t("roles.appraiser.appraiseAction", "Định giá")}
                        </Link>
                      ) : (
                        <Link href={`/dashboard/dossiers/${d.id}`} className="ds-btn ds-btn-secondary ds-btn-sm">
                          {t("roles.appraiser.viewDossier", "Xem hồ sơ")}
                        </Link>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </section>

      <section className="ds-panel" aria-labelledby="appraiser-oracle">
        <div className="ds-panel-head">
          <h2 id="appraiser-oracle">{t("roles.appraiser.oracleTitle", "Tài sản trên ValuationOracle")}</h2>
          <Link href="/dashboard/valuation" className="ds-btn ds-btn-secondary ds-btn-sm">
            {t("roles.appraiser.signEip712", "Ký chứng thư EIP-712")}
          </Link>
        </div>
        {!assets.data ? (
          <p className="ds-empty">{t("common.loading", "Đang tải…")}</p>
        ) : valAssets.length === 0 ? (
          <p className="ds-empty">{t("roles.appraiser.noAssets", "Chưa có tài sản đã token hóa.")}</p>
        ) : (
          <table className="ds-table">
            <thead>
              <tr>
                <th>{t("roles.appraiser.col.asset", "Tài sản")}</th>
                <th>Token</th>
                <th className="r">{t("roles.appraiser.col.onchainVal", "Giá trên oracle")}</th>
                <th>{t("roles.appraiser.col.oracleStatus", "Trạng thái oracle")}</th>
                <th className="r">{t("roles.appraiser.col.pending", "Chờ nộp")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {valAssets.map((a) => {
                const statusTag = !a.onchain ? (
                  <Tag tone="neutral">{t("roles.appraiser.oracleNone", "Chưa ghi")}</Tag>
                ) : a.onchain.flagged ? (
                  <Tag tone="legal">{t("roles.appraiser.oracleFlagged", "Gắn cờ")}</Tag>
                ) : !a.onchain.fresh ? (
                  <Tag tone="action">{t("roles.appraiser.oracleExpired", "Hết hạn")}</Tag>
                ) : (
                  <Tag tone="good">{t("roles.appraiser.oracleFresh", "Còn hạn")}</Tag>
                );
                return (
                  <tr key={a.asset_id}>
                    <td>
                      <Link className="ds-asset-name" href={`/dashboard/assets/${a.asset_id}`}>
                        {a.title}
                      </Link>
                      <div className="ds-parcel">{a.location}</div>
                    </td>
                    <td className="ds-hash" data-no-i18n="true">
                      {a.symbol} · {shortAddr(a.token_address)}
                    </td>
                    <td className="r num">{a.onchain ? musdc(a.onchain.value_usdc) : "—"}</td>
                    <td>{statusTag}</td>
                    <td className="r num">{n0(a.pending)}</td>
                    <td className="r">
                      <Link href="/dashboard/valuation" className="ds-btn ds-btn-secondary ds-btn-sm">
                        {t("roles.appraiser.openValuation", "Mở màn định giá")}
                      </Link>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
