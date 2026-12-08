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
      title: t("roles.pm.mod.lease.title", "Hợp đồng thuê"),
      desc: t("roles.pm.mod.lease.desc", "Theo dõi khách thuê, kỳ thanh toán tiền thuê và tỷ lệ lấp đầy cho từng tài sản."),
    },
    {
      title: t("roles.pm.mod.ledger.title", "Sổ thu chi vận hành"),
      desc: t("roles.pm.mod.ledger.desc", "Ghi nhận doanh thu cho thuê, chi phí bảo trì, phí quản lý và đối soát dòng tiền ròng."),
    },
    {
      title: t("roles.pm.mod.reserve.title", "Quỹ dự phòng bảo trì"),
      desc: t("roles.pm.mod.reserve.desc", "Theo dõi tỷ lệ trích lập quỹ dự phòng và các khoản giải ngân bảo trì định kỳ."),
    },
    {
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
          "Vai trò quản lý vận hành đã được kích hoạt ở giai đoạn P1; các phân hệ hợp đồng thuê và sổ thu chi chi tiết sẽ mở khóa ở giai đoạn P2.",
        )}
        actions={<Tag tone="action">{t("roles.pm.badge", "Giữ chỗ P2")}</Tag>}
      />

      <section className="ds-panel" aria-labelledby="pm-placeholder">
        <div className="ds-panel-head">
          <h2 id="pm-placeholder">{t("roles.pm.roadmapTitle", "Các phân hệ vận hành dự kiến (P2)")}</h2>
          <Tag tone="neutral">{t("roles.pm.readOnlyNow", "Chưa ghi dữ liệu ở P1")}</Tag>
        </div>
        <div className="ds-panel-body">
          <div className="grid gap-4 md:grid-cols-2">
            {modules.map((m) => (
              <div key={m.title} className="ds-sunken flex flex-col gap-1.5">
                <div className="flex items-center justify-between gap-2">
                  <strong className="text-[14px]">{m.title}</strong>
                  <Tag tone="action">P2</Tag>
                </div>
                <p className="text-[13px] ds-muted">{m.desc}</p>
              </div>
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
                    <Link className="ds-asset-name" href={`/dashboard/assets/${a.id}`}>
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
                    <Link href={`/dashboard/assets/${a.id}`} className="ds-btn ds-btn-secondary ds-btn-sm">
                      {t("roles.pm.viewAsset", "Xem chi tiết")}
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
