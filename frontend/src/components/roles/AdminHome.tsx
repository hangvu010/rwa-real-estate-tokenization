"use client";
/* eslint-disable @next/next/no-img-element */

import { useMemo, useState } from "react";
import { useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader, Stat } from "@/components/ui";
import { DemoSeedButton } from "@/components/ui/DemoSeedButton";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { TableFilterBar, matchesSearch, type FilterOption } from "@/components/ui/TableFilterBar";
import { api, resolveCoverUrl } from "@/lib/api";
import { SUBTYPE_LABEL, shortAddr, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

const ADMIN_STATUS_OPTIONS: FilterOption[] = [
  { value: "all", vi: "Tất cả trạng thái", en: "All statuses" },
  { value: "active", vi: "Hoạt động", en: "Active" },
  { value: "paused", vi: "Đang tạm dừng", en: "Paused" },
  { value: "draft", vi: "Bản nháp", en: "Draft" },
];

const ADMIN_SORT_OPTIONS: FilterOption[] = [
  { value: "newest", vi: "Mới nhất", en: "Newest" },
  { value: "valuation_desc", vi: "Định giá cao → thấp", en: "Valuation: High → Low" },
  { value: "valuation_asc", vi: "Định giá thấp → cao", en: "Valuation: Low → High" },
  { value: "name_asc", vi: "Tên A → Z", en: "Name A → Z" },
];

export function AdminHome() {
  const { notify, fail } = useShell();
  const { data, reload } = useData(api.adminOverview, fail);
  const { busy, run } = useBusy();
  const [query, setQuery] = useState("");
  const [subtype, setSubtype] = useState("all");
  const [status, setStatus] = useState("all");
  const [sort, setSort] = useState("newest");

  const allAssets = useMemo(() => data?.assets ?? [], [data]);
  const visibleAssets = useMemo(() => {
    const filtered = allAssets.filter((a) => {
      if (!matchesSearch([a.title, a.symbol], query)) return false;
      if (subtype !== "all" && (a.subtype || "").toLowerCase() !== subtype) return false;
      if (status !== "all") {
        const isDraft = a.status === "draft";
        if (status === "draft" && !isDraft) return false;
        if (status === "paused" && (isDraft || !a.paused)) return false;
        if (status === "active" && (isDraft || a.paused)) return false;
      }
      return true;
    });
    return [...filtered].sort((a, b) => {
      if (sort === "valuation_desc") {
        const va = BigInt(a.valuation || "0");
        const vb = BigInt(b.valuation || "0");
        return vb > va ? 1 : vb < va ? -1 : 0;
      }
      if (sort === "valuation_asc") {
        const va = BigInt(a.valuation || "0");
        const vb = BigInt(b.valuation || "0");
        return va > vb ? 1 : va < vb ? -1 : 0;
      }
      if (sort === "name_asc") return a.title.localeCompare(b.title, "vi");
      return b.id - a.id;
    });
  }, [allAssets, query, subtype, status, sort]);

  const hasFilters = Boolean(query.trim() || subtype !== "all" || status !== "all" || sort !== "newest");
  const resetFilters = () => {
    setQuery("");
    setSubtype("all");
    setStatus("all");
    setSort("newest");
  };

  const togglePause = (id: number, paused: boolean, title: string) =>
    run(`pause-${id}`, async () => {
      try {
        await api.setPaused(id, paused);
        notify(paused ? `Đã tạm dừng ${title}` : `Đã mở lại ${title}`);
        await reload();
      } catch (e) {
        fail(e);
      }
    });

  const c = data?.counts;
  return (
    <>
      <PageHeader
        title="Tổng quan hệ thống"
        subtitle="Quản trị viên phụ trách phân quyền tài khoản và tạm dừng giao dịch tài sản; việc tạm khóa tài khoản và thu hồi thuộc Bộ phận tuân thủ."
        actions={<ExportCsvButton path="/export/assets.csv" filename="assets.csv" onError={(m) => notify(m, "err")} />}
      />
      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-5">
        <Stat label="Dự án bất động sản" value={c?.assets ?? "…"} />
        <Stat label="Đợt mở bán" value={c?.open_sales ?? "…"} />
        <Stat label="Lệnh chuyển nhượng" value={c?.active_listings ?? "…"} />
        <Stat label="Hồ sơ chờ xác minh" value={c?.pending_kyc ?? "…"} />
        <Stat
          label="Hệ thống"
          value={data ? (data.chain.connected ? "Đang hoạt động" : "Mất kết nối") : "…"}
          hint={data?.chain.connected ? "Kết nối ổn định" : "Vui lòng kiểm tra dịch vụ"}
        />
      </div>

      <Card title="Danh sách bất động sản" flush>
        {allAssets.length > 0 && (
          <TableFilterBar
            query={query}
            onQueryChange={setQuery}
            placeholder={{ vi: "Tìm tên dự án, mã cổ phần…", en: "Search property name or symbol…" }}
            subtype={subtype}
            onSubtypeChange={setSubtype}
            status={status}
            onStatusChange={setStatus}
            statusOptions={ADMIN_STATUS_OPTIONS}
            sort={sort}
            onSortChange={setSort}
            sortOptions={ADMIN_SORT_OPTIONS}
            totalCount={allAssets.length}
            shownCount={visibleAssets.length}
            hasActiveFilters={hasFilters}
            onReset={resetFilters}
          />
        )}
        {!data ? (
          <Empty>Đang tải…</Empty>
        ) : allAssets.length === 0 ? (
          <div className="space-y-4 p-6">
            <Empty>Chưa có bất động sản nào</Empty>
            <div className="mx-auto max-w-xl">
              <DemoSeedButton onSeeded={() => void reload()} />
            </div>
          </div>
        ) : visibleAssets.length === 0 ? (
          <Empty>Không có bất động sản nào phù hợp với bộ lọc hiện tại</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Bất động sản</th>
                <th>Loại</th>
                <th>Mã cổ phần</th>
                <th className="text-right">Tổng cổ phần</th>
                <th className="text-right">Định giá</th>
                <th>Trạng thái</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {visibleAssets.map((a) => (
                <tr key={a.id}>
                  <td>
                    <div className="flex items-center gap-3">
                      <img
                        src={resolveCoverUrl(a.cover_url, a.subtype)}
                        alt={a.title}
                        className="h-9 w-12 shrink-0 rounded-lg object-cover border border-[#1B2A24]/10"
                      />
                      <span className="font-medium">{a.title}</span>
                    </div>
                  </td>
                  <td>{SUBTYPE_LABEL[a.subtype] ?? a.subtype}</td>
                  <td className="mono">
                    {a.symbol} · {shortAddr(a.token_address)}
                  </td>
                  <td className="text-right tabular-nums">{tokens(a.total_supply)}</td>
                  <td className="text-right tabular-nums">
                    {a.valuation && a.valuation !== "0" ? usdc(a.valuation) : "—"}
                  </td>
                  <td>{a.status === "draft" ? <Badge tone="warn">Bản nháp</Badge> : a.paused ? <Badge tone="warn">Đang tạm dừng</Badge> : <Badge tone="ok">Hoạt động</Badge>}</td>
                  <td className="text-right">
                    {a.token_address && (
                      <button
                        className={a.paused ? "btn btn-sm" : "btn btn-danger btn-sm"}
                        disabled={busy === `pause-${a.id}`}
                        onClick={() => void togglePause(a.id, !a.paused, a.title)}
                      >
                        {busy === `pause-${a.id}` ? "…" : a.paused ? "Mở lại" : "Tạm dừng"}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </>
  );
}
