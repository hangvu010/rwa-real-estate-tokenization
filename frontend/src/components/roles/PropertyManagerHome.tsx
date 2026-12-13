"use client";

import Link from "next/link";
import { useShell } from "@/components/AppShell";
import { Tag } from "@/components/ds/primitives";
import { PageHead, musdc, n0 } from "@/components/ds/workflow";
import { useLanguage } from "@/context/LanguageContext";
import { api } from "@/lib/api";
import { SUBTYPE_LABEL, shortAddr } from "@/lib/format";
import { useData } from "@/lib/useData";

export function PropertyManagerHome() {
  const { fail } = useShell();
  const { t } = useLanguage();
  const assets = useData(api.listAssets, fail);
  const tokenized = (assets.data ?? []).filter((a) => !!a.token_address);

  const modules = [
    {
      href: "/dashboard/operations?tab=leases",
      title: t("roles.pm.mod.lease.title", "Hợp đồng thuê"),
      desc: t("roles.pm.mod.lease.desc", "Theo dõi khách thuê, kỳ thanh toán tiền thuê và tỷ lệ lấp đầy cho từng tài sản."),
    },
    {
      href: "/dashboard/operations?tab=ledger",
      title: t("roles.pm.mod.ledger.title", "Sổ thu chi vận hành"),
      desc: t("roles.pm.mod.ledger.desc", "Ghi nhận doanh thu cho thuê, chi phí bảo trì, phí quản lý và đối soát dòng tiền ròng."),
    },
    {
      href: "/dashboard/operations?tab=ledger",
      title: t("roles.pm.mod.reserve.title", "Quỹ dự phòng bảo trì"),
      desc: t("roles.pm.mod.reserve.desc", "Theo dõi tỷ lệ trích lập quỹ dự phòng và các khoản giải ngân bảo trì định kỳ."),
    },
    {
      href: "/dashboard/operations?tab=incidents",
      title: t("roles.pm.mod.incidents.title", "Sự cố & bảo trì"),
      desc: t("roles.pm.mod.incidents.desc", "Tiếp nhận yêu cầu sửa chữa, SLA xử lý và lưu hồ sơ nghiệm thu định kỳ."),
    },
  ];

  return (
    <div className="ds-stack">
      <PageHead
        title={t("roles.pm.title", "Quản lý vận hành tài sản")}
        sub={t(
          "roles.pm.sub",
          "Ghi hợp đồng thuê, sổ thu chi và sự cố bảo trì; mỗi đồng cổ tức sau này truy được về phiếu thu/chi đã duyệt.",
        )}
        actions={
          <Link href="/dashboard/operations" className="ds-btn ds-btn-primary ds-btn-sm">
            {t("roles.pm.openOps", "Mở vận hành tài sản")}
          </Link>
        }
      />

      <section className="ds-panel" aria-labelledby="pm-modules">
        <div className="ds-panel-head">
          <h2 id="pm-modules">{t("roles.pm.roadmapTitle", "Phân hệ vận hành")}</h2>
          <Tag tone="good">{t("roles.pm.badge", "P2-05")}</Tag>
        </div>
        <div className="ds-panel-body">
          <div className="grid gap-4 md:grid-cols-2">
            {modules.map((m) => (
              <Link key={m.title} href={m.href} className="ds-sunken flex flex-col gap-1.5 no-underline hover:opacity-90">
                <div className="flex items-center justify-between gap-2">
                  <strong className="text-[14px] text-[var(--ds-ink)]">{m.title}</strong>
                  <Tag tone="action">P2</Tag>
                </div>
                <p className="text-[13px] ds-muted">{m.desc}</p>
              </Link>
            ))}
          </div>
        </div>
      </section>

      <section className="ds-panel" aria-labelledby="pm-assets">
        <div className="ds-panel-head">
          <h2 id="pm-assets">{t("roles.pm.assetsTitle", "Danh sách tài sản đã token hóa")}</h2>
          <span className="ds-faint num">{assets.data ? n0(tokenized.length) : "…"}</span>
        </div>
        {!assets.data ? (
          <p className="ds-empty">{t("common.loading", "Đang tải…")}</p>
        ) : tokenized.length === 0 ? (
          <p className="ds-empty">{t("roles.pm.noAssets", "Chưa có tài sản nào đang vận hành.")}</p>
        ) : (
          <table className="ds-table">
            <thead>
              <tr>
                <th>{t("roles.pm.col.asset", "Tài sản")}</th>
                <th>Token</th>
                <th className="r">{t("roles.pm.col.valuation", "Định giá")}</th>
                <th>{t("roles.pm.col.status", "Trạng thái")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {tokenized.map((a) => (
                <tr key={a.id}>
                  <td>
                    <Link className="ds-asset-name" href={`/dashboard/operations?asset=${a.id}`}>
                      {a.title}
                    </Link>
                    <div className="ds-parcel">
                      {[SUBTYPE_LABEL[a.subtype] ?? a.subtype, a.location].filter(Boolean).join(" · ")}
                    </div>
                  </td>
                  <td className="ds-hash" data-no-i18n="true">
                    {a.symbol} · {shortAddr(a.token_address)}
                  </td>
                  <td className="r num">{a.valuation && a.valuation !== "0" ? musdc(a.valuation) : "—"}</td>
                  <td>
                    <Tag tone="good">{t("roles.pm.operating", "Hoạt động")}</Tag>
                  </td>
                  <td className="r">
                    <Link
                      href={`/dashboard/operations?asset=${a.id}`}
                      className="ds-btn ds-btn-secondary ds-btn-sm"
                    >
                      {t("roles.pm.openOps", "Mở vận hành tài sản")}
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
