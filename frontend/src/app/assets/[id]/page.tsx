"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { AssetOverviewView } from "@/components/asset/AssetOverviewView";
import { PublicHeader } from "@/components/asset/PublicHeader";
import { useLanguage } from "@/context/LanguageContext";
import { api, type PublicAssetOverview } from "@/lib/api";
import { APP_NAME } from "@/lib/brand";
import { friendlyError } from "@/lib/format";

export default function PublicAssetDetailPage() {
  const params = useParams<{ id: string }>();
  const assetId = Number(params.id);
  const { t } = useLanguage();

  const [data, setData] = useState<PublicAssetOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorKind, setErrorKind] = useState<"invalid" | "fetch" | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    if (!Number.isInteger(assetId) || assetId <= 0) {
      setLoading(false);
      setData(null);
      setErrorKind("invalid");
      setErrorMsg(null);
      return;
    }
    setLoading(true);
    api
      .publicAssetDetail(assetId)
      .then((res) => {
        if (!cancelled) {
          setData(res);
          setErrorKind(null);
          setErrorMsg(null);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setData(null);
          setErrorKind("fetch");
          setErrorMsg(friendlyError(err));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [assetId]);

  const errorText = errorKind === "invalid" ? t("publicAssets.notFound") : errorMsg;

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
        ) : !data || errorText ? (
          <section className="ds-panel">
            <div className="ds-empty">
              <div className="ds-err-box">{errorText || t("publicAssets.notFound")}</div>
              <Link href="/assets" className="ds-btn ds-btn-secondary">
                ← {t("publicAssets.backToList")}
              </Link>
            </div>
          </section>
        ) : (
          <AssetOverviewView
            key={data.id}
            data={data}
            mode="public"
            backHref="/assets"
            backLabel={t("publicAssets.backToList")}
          />
        )}
      </main>

      <footer className="ds-land-foot">
        <span>
          {APP_NAME}, {t("trading.brand.tagline").toLowerCase()}
        </span>
        <Link href="/assets" className="ds-link">
          {t("publicAssets.backToList")}
        </Link>
      </footer>
    </div>
  );
}
