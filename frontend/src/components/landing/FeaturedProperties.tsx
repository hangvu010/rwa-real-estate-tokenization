"use client";
/* eslint-disable @next/next/no-img-element */

import React, { useEffect, useState } from "react";
import { ArrowUpRight, CheckCircle2, MapPin, ShieldCheck, Sparkles } from "lucide-react";
import { api, resolveCoverUrl, type PublicAsset } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useLanguage } from "@/context/LanguageContext";
import { MagneticButton } from "./MagneticButton";

const SAMPLE_PROPERTIES: Array<
  PublicAsset & {
    titleEn: string;
    locationEn: string;
    legalEn: string;
    descriptionEn: string;
  }
> = [
  {
    id: -1,
    title: "Landmark Riverside Penthouse",
    titleEn: "Landmark Riverside Penthouse",
    subtype: "apartment",
    location: "Bình Thạnh, TP. Hồ Chí Minh",
    locationEn: "Binh Thanh, Ho Chi Minh City",
    description: "Căn hộ penthouse hướng sông Sài Gòn, hoàn thiện nội thất cao cấp và cho thuê ổn định dài hạn.",
    descriptionEn: "Duplex riverfront penthouse overlooking the Saigon River with steady long-term rental yield.",
    area_m2: 245,
    legal_status: "Sổ hồng riêng, đã thẩm định",
    legalEn: "Verified ownership certificate",
    symbol: "LMR",
    valuation: "2500000000000",
    total_supply: "10000000000000000000000",
    valuation_per_token: "250000000",
    cover_url: "/properties/apartment.jpg",
    deed_signed: true,
    sale: { open: true, price_per_token: "250000000", inventory: "4880000000000000000000" },
    foreign_cap_bps: 3000,
    foreign_share_bps: 0,
  },
  {
    id: -2,
    title: "Lô Đất Thương Mại Thủ Thiêm",
    titleEn: "Thu Thiem Commercial Land Plot",
    subtype: "land",
    location: "KĐT Thủ Thiêm, TP. Thủ Đức",
    locationEn: "Thu Thiem Urban Area, Thu Duc City",
    description: "Quỹ đất thương mại dịch vụ mặt tiền đại lộ trung tâm, kết nối trực tiếp Quận 1.",
    descriptionEn: "Prime boulevard commercial land parcel with direct bridge access to District 1.",
    area_m2: 480,
    legal_status: "Giấy CN QSDĐ thương mại",
    legalEn: "Commercial land-use deed",
    symbol: "TTM",
    valuation: "1800000000000",
    total_supply: "10000000000000000000000",
    valuation_per_token: "180000000",
    cover_url: "/properties/land.jpg",
    deed_signed: true,
    sale: { open: true, price_per_token: "180000000", inventory: "4800000000000000000000" },
    foreign_cap_bps: 3000,
    foreign_share_bps: 200,
  },
  {
    id: -3,
    title: "Biệt Thự Vinhomes Riverside",
    titleEn: "Vinhomes Riverside Villa",
    subtype: "house",
    location: "Long Biên, Hà Nội",
    locationEn: "Long Bien, Hanoi",
    description: "Biệt thự đơn lập góc hướng hồ trung tâm kèm hồ bơi riêng và pháp lý đầy đủ.",
    descriptionEn: "Detached corner lakeside villa with private pool and complete legal documentation.",
    area_m2: 360,
    legal_status: "Sổ đỏ lâu dài",
    legalEn: "Long-term freehold title",
    symbol: "VHR",
    valuation: "3200000000000",
    total_supply: "10000000000000000000000",
    valuation_per_token: "320000000",
    cover_url: "/properties/house.jpg",
    deed_signed: true,
    sale: null,
    foreign_cap_bps: 3000,
    foreign_share_bps: 0,
  },
];

const SUBTYPE_TEXT: Record<string, { vi: string; en: string }> = {
  apartment: { vi: "Căn hộ", en: "Apartment" },
  land: { vi: "Đất nền", en: "Land" },
  house: { vi: "Nhà ở", en: "House" },
  building: { vi: "Tòa nhà", en: "Building" },
};

function fmtUsdCompact(raw: string, isEn: boolean): string {
  try {
    const val = Number(BigInt(raw)) / 1e6;
    if (!val) return "—";
    if (val >= 1_000_000) {
      const m = val / 1_000_000;
      const formatted = m.toLocaleString(isEn ? "en-US" : "vi-VN", { maximumFractionDigits: 2 });
      return isEn ? `$${formatted}M` : `$${formatted} triệu`;
    }
    return `$${val.toLocaleString(isEn ? "en-US" : "vi-VN", { maximumFractionDigits: 2 })}`;
  } catch {
    return "—";
  }
}

function fmtWholeTokens(raw: string, isEn: boolean): string {
  try {
    const val = Number(BigInt(raw) / BigInt(10) ** BigInt(15)) / 1000;
    return val.toLocaleString(isEn ? "en-US" : "vi-VN", { maximumFractionDigits: 2 });
  } catch {
    return "0";
  }
}

export function FeaturedProperties() {
  const { user } = useAuth();
  const { lang } = useLanguage();
  const isEn = lang === "en";
  const [liveAssets, setLiveAssets] = useState<PublicAsset[] | null>(null);

  useEffect(() => {
    let active = true;
    api
      .publicAssets()
      .then((rows) => {
        if (active) setLiveAssets(rows);
      })
      .catch(() => {
        if (active) setLiveAssets([]);
      });
    return () => {
      active = false;
    };
  }, []);

  const hasLive = (liveAssets?.length ?? 0) > 0;
  const items = hasLive ? (liveAssets ?? []).slice(0, 6) : SAMPLE_PROPERTIES;

  return (
    <section id="properties" className="relative py-24 sm:py-32 px-5 sm:px-8 max-w-7xl mx-auto" data-no-i18n="true">
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-6 mb-14">
        <div className="max-w-2xl space-y-3">
          <span className="font-mono text-[11px] uppercase tracking-[0.24em] text-[#B8844A] font-semibold block">
            {isEn ? "Featured Portfolio" : "Danh mục bất động sản"}
          </span>
          <h2 className="font-sans text-3xl sm:text-5xl font-bold tracking-tight text-[#141413] leading-[1.28]">
            {isEn ? "Explore verified " : "Bất động sản "}
            <span className="font-cormorant italic font-semibold text-[#1B2A24] whitespace-nowrap">
              {isEn ? "tokenized properties." : "đang niêm yết."}
            </span>
          </h2>
          <p className="text-sm text-[#141413]/65 leading-relaxed">
            {isEn
              ? "Review live valuations, legal deed status, primary sale pricing, and foreign ownership limits before investing."
              : "Xem nhanh định giá tài sản, trạng thái hồ sơ pháp lý, đơn giá mở bán và hạn mức sở hữu nước ngoài trước khi tham gia đầu tư."}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3 shrink-0">
          <span
            className={`inline-flex items-center gap-2 whitespace-nowrap shrink-0 rounded-full px-3.5 py-1.5 font-mono text-[10.5px] uppercase tracking-[0.14em] font-semibold border ${
              hasLive
                ? "bg-[#1B2A24] text-[#D7BC8D] border-[#1B2A24]"
                : "bg-white text-[#8F622C] border-[#B8844A]/35"
            }`}
          >
            {hasLive ? (
              <>
                <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
                {isEn ? `${liveAssets!.length} Live Properties` : `${liveAssets!.length} Dự án trực tiếp`}
              </>
            ) : (
              <>
                <Sparkles className="w-3.5 h-3.5" strokeWidth={1.8} />
                {isEn ? "Sample Showcase" : "Dự án mẫu minh họa"}
              </>
            )}
          </span>
          <MagneticButton href={user ? "/dashboard/sale" : "/login"} variant="outline-dark" size="sm">
            <span>{user ? (isEn ? "View Primary Sales" : "Xem đợt mở bán") : isEn ? "Sign In to Invest" : "Đăng nhập để đầu tư"}</span>
            <ArrowUpRight className="w-3.5 h-3.5" strokeWidth={2} />
          </MagneticButton>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-7 items-stretch">
        {items.map((item) => {
          const sample = !hasLive ? (item as (typeof SAMPLE_PROPERTIES)[number]) : null;
          const title = isEn && sample ? sample.titleEn : item.title;
          const location = isEn && sample ? sample.locationEn : item.location;
          const subtypeLabel = SUBTYPE_TEXT[item.subtype]?.[isEn ? "en" : "vi"] ?? item.subtype;
          const cover = resolveCoverUrl(item.cover_url, item.subtype);
          const capPct = Math.round((item.foreign_cap_bps || 3000) / 100);
          const foreignPct = Number(((item.foreign_share_bps || 0) / 100).toFixed(1));
          const foreignFill = capPct > 0 ? Math.min(100, Math.round((foreignPct / capPct) * 100)) : 0;
          const priceRaw = item.sale?.open ? item.sale.price_per_token : item.valuation_per_token;
          const href = user && hasLive ? `/dashboard/assets/${item.id}` : "/login";

          return (
            <article
              key={item.id}
              className="group flex flex-col overflow-hidden rounded-[2rem] bg-white border border-[#1B2A24]/12 shadow-[0_18px_45px_-22px_rgba(20,20,19,0.14)] transition-all duration-300 hover:-translate-y-1 hover:shadow-[0_26px_60px_-20px_rgba(27,42,36,0.22)]"
            >
              <div className="relative aspect-[16/10] w-full overflow-hidden bg-[#1B2A24]">
                <img
                  src={cover}
                  alt={title}
                  className="h-full w-full object-cover transition-transform duration-500 ease-out group-hover:scale-105"
                />
                <div
                  aria-hidden="true"
                  className="pointer-events-none absolute inset-0 bg-gradient-to-t from-[#141413]/75 via-[#141413]/10 to-transparent"
                />

                <div className="absolute top-3.5 left-3.5 right-3.5 flex items-center justify-between gap-2">
                  <span className="shrink-0 whitespace-nowrap rounded-full bg-[#141413]/75 backdrop-blur-md border border-white/15 px-3 py-1 font-mono text-[10px] uppercase tracking-[0.14em] text-[#F4F1EA]">
                    {subtypeLabel}
                  </span>
                  {item.sale?.open ? (
                    <span className="inline-flex shrink-0 whitespace-nowrap items-center gap-1.5 rounded-full bg-emerald-950/85 backdrop-blur-md border border-emerald-400/35 px-3 py-1 font-mono text-[10px] uppercase tracking-[0.14em] text-emerald-200">
                      <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
                      {isEn ? "Open Sale" : "Đang mở bán"}
                    </span>
                  ) : !hasLive ? (
                    <span className="shrink-0 whitespace-nowrap rounded-full bg-[#F8EFE2]/95 border border-[#B8844A]/40 px-3 py-1 font-mono text-[10px] uppercase tracking-[0.14em] text-[#8F622C]">
                      {isEn ? "Preview" : "Mẫu minh họa"}
                    </span>
                  ) : (
                    <span className="shrink-0 whitespace-nowrap rounded-full bg-[#1B2A24]/85 backdrop-blur-md border border-white/15 px-3 py-1 font-mono text-[10px] uppercase tracking-[0.14em] text-[#D7BC8D]">
                      {isEn ? "Tokenized" : "Đã phát hành"}
                    </span>
                  )}
                </div>

                <div className="absolute bottom-3.5 left-4 right-4 flex items-end justify-between gap-2">
                  <span className="shrink-0 whitespace-nowrap rounded-lg bg-[#F4F1EA]/95 px-2.5 py-1 font-mono text-xs font-bold tracking-wider text-[#1B2A24] shadow-sm">
                    {item.symbol}
                  </span>
                  {item.deed_signed && (
                    <span className="inline-flex shrink-0 whitespace-nowrap items-center gap-1 rounded-full bg-[#1B2A24]/85 backdrop-blur-md border border-[#D7BC8D]/35 px-2.5 py-1 text-[11px] font-medium text-[#D7BC8D]">
                      <CheckCircle2 className="w-3.5 h-3.5" strokeWidth={2} />
                      {isEn ? "Verified Deed" : "Pháp lý đã ký"}
                    </span>
                  )}
                </div>
              </div>

              <div className="flex flex-1 flex-col justify-between p-6 space-y-5">
                <div className="space-y-3">
                  <div>
                    <h3 className="font-jakarta text-lg font-bold tracking-tight text-[#141413] line-clamp-1">
                      {title}
                    </h3>
                    <p className="mt-1 flex items-center gap-1.5 text-xs text-[#141413]/60 line-clamp-1">
                      <MapPin className="w-3.5 h-3.5 shrink-0 text-[#B8844A]" strokeWidth={1.8} />
                      <span className="truncate">{location}</span>
                      {item.area_m2 ? (
                        <span className="shrink-0 text-[#141413]/45">· {item.area_m2} m²</span>
                      ) : null}
                    </p>
                  </div>

                  <div className="grid grid-cols-2 gap-3 rounded-2xl bg-[#F4F1EA]/80 border border-[#1B2A24]/8 p-3.5">
                    <div>
                      <span className="block font-mono text-[10px] uppercase tracking-[0.14em] text-[#141413]/55">
                        {isEn ? "Valuation" : "Định giá"}
                      </span>
                      <span className="mt-0.5 block text-sm font-bold tabular-nums text-[#141413]">
                        {fmtUsdCompact(item.valuation, isEn)}
                      </span>
                    </div>
                    <div>
                      <span className="block font-mono text-[10px] uppercase tracking-[0.14em] text-[#141413]/55">
                        {item.sale?.open
                          ? isEn
                            ? "Sale Price"
                            : "Giá mở bán"
                          : isEn
                          ? "Price / Token"
                          : "Giá / cổ phần"}
                      </span>
                      <span className="mt-0.5 block text-sm font-bold tabular-nums text-[#1B2A24]">
                        {fmtUsdCompact(priceRaw, isEn)}
                      </span>
                    </div>
                  </div>

                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between text-[11px]">
                      <span className="inline-flex items-center gap-1 text-[#141413]/65">
                        <ShieldCheck className="w-3.5 h-3.5 text-[#B8844A]" strokeWidth={1.8} />
                        {isEn ? "Foreign Ownership" : "Sở hữu nước ngoài"}
                      </span>
                      <span className="font-mono font-semibold tabular-nums text-[#141413]">
                        {foreignPct}% / {capPct}%
                      </span>
                    </div>
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#1B2A24]/10">
                      <div
                        className="h-full rounded-full bg-gradient-to-r from-[#1B2A24] to-[#B8844A] transition-all duration-500"
                        style={{ width: `${Math.max(foreignFill, foreignPct > 0 ? 6 : 0)}%` }}
                      />
                    </div>
                    {item.sale?.open && (
                      <div className="flex items-center justify-between pt-1 text-[11px] text-[#141413]/60">
                        <span>{isEn ? "Primary sale inventory" : "Còn lại đợt mở bán"}</span>
                        <span className="font-mono font-semibold tabular-nums text-[#1B2A24]">
                          {fmtWholeTokens(item.sale.inventory, isEn)} {item.symbol}
                        </span>
                      </div>
                    )}
                  </div>
                </div>

                <div className="pt-2 border-t border-[#1B2A24]/8">
                  <MagneticButton href={href} variant="outline-dark" size="sm" className="w-full justify-center">
                    <span>
                      {user && hasLive
                        ? isEn
                          ? "View & Invest"
                          : "Xem chi tiết & đầu tư"
                        : isEn
                        ? "Sign In to Explore"
                        : "Đăng nhập để xem chi tiết"}
                    </span>
                    <ArrowUpRight className="w-3.5 h-3.5" strokeWidth={2} />
                  </MagneticButton>
                </div>
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
}
