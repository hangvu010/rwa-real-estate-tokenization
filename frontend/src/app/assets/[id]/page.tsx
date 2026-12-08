"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { AssetOverviewView } from "@/components/asset/AssetOverviewView";
import { PublicHeader } from "@/components/asset/PublicHeader";
import { useLanguage } from "@/context/LanguageContext";
import { api, type AssetOverview } from "@/lib/api";
import { APP_NAME, APP_TAGLINE } from "@/lib/brand";
import { friendlyError } from "@/lib/format";

export default function PublicAssetDetailPage() {
  const params = useParams<{ id: string }>();
  const assetId = Number(params.id);
  const { t } = useLanguage();

  const [data, setData] = useState<AssetOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    if (!Number.isInteger(assetId) || assetId <= 0) {
      setLoading(false);
      setError(t("publicAssets.notFound"));
      return;
    }
    setLoading(true);
    api
      .publicAssetDetail(assetId)
      .then((res) => {
        if (!cancelled) {
          setData(res);
          setError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setData(null);
          setError(friendlyError(err));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [assetId, t]);

  return (
    <div className="ds-land">
      <a href="#main" className="ds-skip">
        {t("publicAssets.skipToContent")}
      </a>
      <PublicHeader />

      <main id="main" style={{ paddingTop: 28, paddingBottom: 56 }}>
        {loading ? (
          <section className="ds-panel">
            <p className="ds-empty">{t("publicAssets.loadingDetail")}</p>
          </section>
        ) : !data || error ? (
          <section className="ds-panel">
            <div className="ds-empty">
              <div className="ds-err-box">{error || t("publicAssets.notFound")}</div>
              <Link href="/assets" className="ds-btn ds-btn-secondary">
                ← {t("publicAssets.backToList")}
              </Link>
            </div>
          </section>
        ) : (
          <AssetOverviewView
            data={data}
            mode="public"
            backHref="/assets"
            backLabel={t("publicAssets.backToList")}
          />
        )}
      </main>

      <footer className="ds-land-foot">
        <span>
          {APP_NAME}, {APP_TAGLINE.toLowerCase()}
        </span>
        <Link href="/assets" className="ds-link">
          {t("publicAssets.backToList")}
        </Link>
      </footer>
    </div>
  );
}
