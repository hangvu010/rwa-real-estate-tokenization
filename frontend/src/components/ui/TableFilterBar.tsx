"use client";

import { ArrowUpDown, RotateCcw, Search } from "lucide-react";
import { useLanguage } from "@/context/LanguageContext";

export type FilterOption = {
  value: string;
  vi: string;
  en: string;
};

const SUBTYPE_OPTIONS: FilterOption[] = [
  { value: "all", vi: "Tất cả loại", en: "All types" },
  { value: "apartment", vi: "Căn hộ", en: "Apartment" },
  { value: "house", vi: "Nhà ở", en: "House" },
  { value: "land", vi: "Đất nền", en: "Land" },
];

/** Strip Vietnamese diacritics & normalize case so e.g. "thu thiem" matches "Thủ Thiêm". */
export function normalizeText(s: string | null | undefined): string {
  return (s || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[đĐ]/g, "d")
    .toLowerCase()
    .trim();
}

export function matchesSearch(fields: Array<string | number | null | undefined>, query: string): boolean {
  const q = normalizeText(query);
  if (!q) return true;
  return fields.some((f) => normalizeText(f != null ? String(f) : "").includes(q));
}

export function rawUsdcToNumber(raw: string | null | undefined): number {
  if (!raw) return 0;
  try {
    return Number(BigInt(raw)) / 1e6;
  } catch {
    return 0;
  }
}

export function matchesPriceRange(rawUsdc: string | null | undefined, minStr: string, maxStr: string): boolean {
  const minVal = minStr.trim() ? Number(minStr.trim().replace(",", ".")) : null;
  const maxVal = maxStr.trim() ? Number(maxStr.trim().replace(",", ".")) : null;
  if (minVal == null && maxVal == null) return true;
  const price = rawUsdcToNumber(rawUsdc);
  if (minVal != null && !Number.isNaN(minVal) && price < minVal) return false;
  if (maxVal != null && !Number.isNaN(maxVal) && price > maxVal) return false;
  return true;
}

type Props = {
  query: string;
  onQueryChange: (val: string) => void;
  placeholder?: { vi: string; en: string };
  subtype?: string;
  onSubtypeChange?: (val: string) => void;
  status?: string;
  onStatusChange?: (val: string) => void;
  statusOptions?: FilterOption[];
  minPrice?: string;
  maxPrice?: string;
  onMinPriceChange?: (val: string) => void;
  onMaxPriceChange?: (val: string) => void;
  sort: string;
  onSortChange: (val: string) => void;
  sortOptions: FilterOption[];
  totalCount: number;
  shownCount: number;
  hasActiveFilters: boolean;
  onReset: () => void;
};

export function TableFilterBar({
  query,
  onQueryChange,
  placeholder,
  subtype,
  onSubtypeChange,
  status,
  onStatusChange,
  statusOptions,
  minPrice,
  maxPrice,
  onMinPriceChange,
  onMaxPriceChange,
  sort,
  onSortChange,
  sortOptions,
  totalCount,
  shownCount,
  hasActiveFilters,
  onReset,
}: Props) {
  const { lang } = useLanguage();
  const isEn = lang === "en";
  const ph = placeholder
    ? isEn
      ? placeholder.en
      : placeholder.vi
    : isEn
    ? "Search property, symbol, location…"
    : "Tìm tên dự án, mã, địa chỉ…";

  return (
    <div
      data-no-i18n="true"
      className="flex flex-col gap-2.5 border-b border-[var(--line)] bg-[#FAF8F4]/85 px-4 py-3"
    >
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-[180px] flex-1">
          <Search
            className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-[#141413]/40"
            strokeWidth={1.8}
          />
          <input
            type="search"
            value={query}
            onChange={(e) => onQueryChange(e.target.value)}
            placeholder={ph}
            aria-label={ph}
            className="input h-8 w-full pl-8 text-xs"
          />
        </div>

        {onSubtypeChange && (
          <select
            value={subtype ?? "all"}
            onChange={(e) => onSubtypeChange(e.target.value)}
            aria-label={isEn ? "Filter by property type" : "Lọc theo loại bất động sản"}
            className="input h-8 w-auto min-w-[118px] text-xs"
          >
            {SUBTYPE_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {isEn ? opt.en : opt.vi}
              </option>
            ))}
          </select>
        )}

        {onStatusChange && statusOptions && statusOptions.length > 0 && (
          <select
            value={status ?? "all"}
            onChange={(e) => onStatusChange(e.target.value)}
            aria-label={isEn ? "Filter by status" : "Lọc theo trạng thái"}
            className="input h-8 w-auto min-w-[122px] text-xs"
          >
            {statusOptions.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {isEn ? opt.en : opt.vi}
              </option>
            ))}
          </select>
        )}

        {onMinPriceChange && onMaxPriceChange && (
          <div className="flex items-center gap-1.5">
            <input
              type="text"
              inputMode="decimal"
              value={minPrice ?? ""}
              onChange={(e) => onMinPriceChange(e.target.value)}
              placeholder={isEn ? "Min USD" : "Giá từ"}
              aria-label={isEn ? "Minimum price in USD" : "Giá tối thiểu (USD)"}
              className="input h-8 w-20 text-xs tabular-nums"
            />
            <span className="text-xs text-[#141413]/35">–</span>
            <input
              type="text"
              inputMode="decimal"
              value={maxPrice ?? ""}
              onChange={(e) => onMaxPriceChange(e.target.value)}
              placeholder={isEn ? "Max USD" : "Đến"}
              aria-label={isEn ? "Maximum price in USD" : "Giá tối đa (USD)"}
              className="input h-8 w-20 text-xs tabular-nums"
            />
          </div>
        )}

        <div className="inline-flex items-center gap-1.5">
          <ArrowUpDown className="h-3.5 w-3.5 shrink-0 text-[#141413]/45" strokeWidth={1.8} />
          <select
            value={sort}
            onChange={(e) => onSortChange(e.target.value)}
            aria-label={isEn ? "Sort results" : "Sắp xếp"}
            className="input h-8 w-auto min-w-[138px] text-xs"
          >
            {sortOptions.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {isEn ? opt.en : opt.vi}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 text-[11.5px] text-[#141413]/55">
        <span className="tabular-nums">
          {isEn
            ? `Showing ${shownCount} of ${totalCount}`
            : `Hiển thị ${shownCount} / ${totalCount}`}
        </span>
        {hasActiveFilters && (
          <button
            type="button"
            onClick={onReset}
            className="inline-flex cursor-pointer items-center gap-1 font-medium text-[#8F622C] transition-colors hover:text-[#1B2A24]"
          >
            <RotateCcw className="h-3 w-3" strokeWidth={2} />
            <span>{isEn ? "Clear filters" : "Xóa bộ lọc"}</span>
          </button>
        )}
      </div>
    </div>
  );
}
