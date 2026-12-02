"use client";
/* eslint-disable @next/next/no-img-element */

import Link from "next/link";
import { FormEvent, useMemo, useRef, useState } from "react";
import { FileClock, Trash2 } from "lucide-react";
import { useShell } from "@/components/AppShell";
import { Card, Empty, Field, PageHeader, Stat } from "@/components/ui";
import { DemoSeedButton } from "@/components/ui/DemoSeedButton";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { TableFilterBar, matchesSearch, type FilterOption } from "@/components/ui/TableFilterBar";
import { api, resolveCoverUrl, type AssetInput } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useLanguage } from "@/context/LanguageContext";
import { SUBTYPE_LABEL, USDC_DECIMALS, toRaw, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { useHoldings } from "@/lib/useHoldings";

const ISSUER_SORT_OPTIONS: FilterOption[] = [
  { value: "newest", vi: "Mới nhất", en: "Newest" },
  { value: "valuation_desc", vi: "Định giá cao → thấp", en: "Valuation: High → Low" },
  { value: "valuation_asc", vi: "Định giá thấp → cao", en: "Valuation: Low → High" },
  { value: "balance_desc", vi: "Đang nắm giữ nhiều nhất", en: "Highest balance" },
  { value: "name_asc", vi: "Tên A → Z", en: "Name A → Z" },
];

export function IssuerHome() {
  const { user } = useAuth();
  const { lang } = useLanguage();
  const { notify, fail } = useShell();
  const holdings = useHoldings(fail);
  const all = useData(api.listAssets, fail);
  const { busy, run } = useBusy();
  const mode = useRef<"draft" | "tokenize">("tokenize");
  const [query, setQuery] = useState("");
  const [subtype, setSubtype] = useState("all");
  const [sort, setSort] = useState("newest");

  const mine = (all.data ?? []).filter((a) => a.issuer_id === user?.id);
  const drafts = mine.filter((a) => a.status === "draft");
  const tokenized = useMemo(
    () => (holdings.data ?? []).filter((a) => a.issuer_id == null || a.issuer_id === user?.id),
    [holdings.data, user?.id]
  );
  const visibleTokenized = useMemo(() => {
    const filtered = tokenized.filter((a) => {
      if (!matchesSearch([a.title, a.symbol, a.location], query)) return false;
      if (subtype !== "all" && (a.subtype || "").toLowerCase() !== subtype) return false;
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
      if (sort === "balance_desc") {
        const ba = BigInt(a.balance || "0");
        const bb = BigInt(b.balance || "0");
        return bb > ba ? 1 : bb < ba ? -1 : 0;
      }
      if (sort === "name_asc") return a.title.localeCompare(b.title, "vi");
      return b.id - a.id;
    });
  }, [tokenized, query, subtype, sort]);

  const hasFilters = Boolean(query.trim() || subtype !== "all" || sort !== "newest");
  const resetFilters = () => {
    setQuery("");
    setSubtype("all");
    setSort("newest");
  };
  const totalValuation = tokenized.reduce((sum, a) => sum + BigInt(a.valuation || "0"), BigInt(0));

  const reload = () => Promise.all([holdings.reload(), all.reload()]);

  function onCreate(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const fd = new FormData(form);
    const area = String(fd.get("area_m2") || "").trim();
    const valuation = String(fd.get("valuation") || "").trim();
    const body: AssetInput = {
      title: String(fd.get("title") || ""),
      subtype: String(fd.get("subtype") || "apartment"),
      location: String(fd.get("location") || ""),
      description: String(fd.get("description") || ""),
      symbol: String(fd.get("symbol") || "").toUpperCase(),
      area_m2: area ? Number(area) : null,
      legal_status: String(fd.get("legal_status") || ""),
      valuation: valuation ? toRaw(valuation, USDC_DECIMALS) : null,
    };
    const coverEntry = fd.get("cover_file");
    const coverFile = coverEntry instanceof File && coverEntry.size > 0 ? coverEntry : null;
    const asDraft = mode.current === "draft";
    void run("create", async () => {
      try {
        let createdId: number;
        if (asDraft) {
          const created = await api.createDraft(body);
          createdId = created.id;
        } else {
          const created = await api.createAsset(body);
          createdId = created.id;
        }
        if (coverFile) {
          await api.uploadCover(createdId, coverFile);
        }
        notify(asDraft ? "Đã lưu bản nháp dự án" : "Đã tạo và phát hành dự án bất động sản");
        form.reset();
        await reload();
      } catch (err) {
        fail(err);
      }
    });
  }

  const tokenize = (id: number) =>
    run(`tok-${id}`, async () => {
      try {
        const res = await api.tokenizeDraft(id);
        notify(`Đã phát hành dự án ${res.symbol}`);
        await reload();
      } catch (err) {
        fail(err);
      }
    });

  const remove = (id: number, title: string) => {
    const msg =
      lang === "en"
        ? `Delete draft “${title}”? Only unpublished draft data will be removed and the action is logged.`
        : `Xóa bản nháp “${title}”? Chỉ xóa dữ liệu nháp chưa phát hành và có ghi lại lịch sử.`;
    if (!window.confirm(msg)) return;
    void run(`del-${id}`, async () => {
      try {
        await api.deleteDraft(id);
        notify("Đã xóa bản nháp");
        await reload();
      } catch (err) {
        fail(err);
      }
    });
  };

  return (
    <>
      <PageHeader
        title="Dự án bất động sản"
        subtitle="Lập hồ sơ dự án, phát hành cổ phần bất động sản và cập nhật định giá minh bạch."
        actions={<ExportCsvButton path="/export/assets.csv" filename="assets.csv" onError={(m) => notify(m, "err")} />}
      />
      <div className="mb-5 grid gap-3 sm:grid-cols-3">
        <Stat label="Đã phát hành" value={holdings.data ? tokenized.length : "…"} />
        <Stat label="Bản nháp" value={all.data ? drafts.length : "…"} hint="Chưa phát hành" />
        <Stat label="Tổng định giá" value={usdc(totalValuation.toString())} hint="Theo giá công bố hiện tại" />
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-3">
        <div className="space-y-5 lg:col-span-2">
          {drafts.length > 0 && (
            <Card
              title={
                <span className="inline-flex items-center gap-2">
                  <FileClock className="h-4 w-4 text-[#B8844A]" strokeWidth={1.75} /> Bản nháp
                </span>
              }
              flush
            >
              <table className="table">
                <thead>
                  <tr>
                    <th>Dự án</th>
                    <th>Mã cổ phần</th>
                    <th>Trạng thái</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {drafts.map((a) => (
                    <tr key={a.id}>
                      <td>
                        <div className="flex items-center gap-3">
                          <img
                            src={resolveCoverUrl(a.cover_url, a.subtype)}
                            alt={a.title}
                            className="h-9 w-12 shrink-0 rounded-lg object-cover border border-[#1B2A24]/10"
                          />
                          <div>
                            <div className="font-medium">{a.title}</div>
                            <div className="text-xs text-[var(--muted)]">{a.location}</div>
                          </div>
                        </div>
                      </td>
                      <td className="mono">{a.symbol}</td>
                      <td>
                        <StatusBadge variant="warning" dot>
                          Bản nháp
                        </StatusBadge>
                      </td>
                      <td className="space-x-2 text-right whitespace-nowrap">
                        <Link className="btn btn-ghost btn-sm" href={`/dashboard/assets/${a.id}`}>
                          Hồ sơ
                        </Link>
                        <button className="btn btn-sm" disabled={!!busy} onClick={() => void tokenize(a.id)}>
                          {busy === `tok-${a.id}` ? "Đang phát hành…" : "Phát hành"}
                        </button>
                        <button
                          className="btn btn-danger btn-sm"
                          disabled={!!busy}
                          title="Xóa bản nháp"
                          onClick={() => remove(a.id, a.title)}
                        >
                          <Trash2 className="h-3.5 w-3.5" strokeWidth={1.75} />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          )}

          <Card title="Dự án đã phát hành" flush>
            {tokenized.length > 0 && (
              <TableFilterBar
                query={query}
                onQueryChange={setQuery}
                subtype={subtype}
                onSubtypeChange={setSubtype}
                sort={sort}
                onSortChange={setSort}
                sortOptions={ISSUER_SORT_OPTIONS}
                totalCount={tokenized.length}
                shownCount={visibleTokenized.length}
                hasActiveFilters={hasFilters}
                onReset={resetFilters}
              />
            )}
            {!holdings.data ? (
              <Empty>Đang tải…</Empty>
            ) : tokenized.length === 0 ? (
              <div className="space-y-4 p-6">
                <Empty>Chưa có dự án nào</Empty>
                {drafts.length === 0 && (
                  <div className="mx-auto max-w-xl">
                    <DemoSeedButton onSeeded={() => void reload()} />
                  </div>
                )}
              </div>
            ) : visibleTokenized.length === 0 ? (
              <Empty>Không có dự án nào phù hợp với bộ lọc hiện tại</Empty>
            ) : (
              <table className="table">
                <thead>
                  <tr>
                    <th>Dự án</th>
                    <th>Loại</th>
                    <th>Mã cổ phần</th>
                    <th className="text-right">Định giá</th>
                    <th className="text-right">Đang nắm giữ</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {visibleTokenized.map((a) => (
                    <tr key={a.id}>
                      <td>
                        <div className="flex items-center gap-3">
                          <img
                            src={resolveCoverUrl(a.cover_url, a.subtype)}
                            alt={a.title}
                            className="h-9 w-12 shrink-0 rounded-lg object-cover border border-[#1B2A24]/10"
                          />
                          <div>
                            <div className="font-medium">{a.title}</div>
                            <div className="text-xs text-[var(--muted)]">{a.location}</div>
                          </div>
                        </div>
                      </td>
                      <td>{SUBTYPE_LABEL[a.subtype] ?? a.subtype}</td>
                      <td className="mono">{a.symbol}</td>
                      <td className="text-right tabular-nums">
                        {a.valuation && a.valuation !== "0" ? usdc(a.valuation) : <span className="text-[var(--muted)]">—</span>}
                      </td>
                      <td className="text-right tabular-nums">{tokens(a.balance)}</td>
                      <td className="text-right">
                        <Link className="btn btn-ghost btn-sm" href={`/dashboard/assets/${a.id}`}>
                          Hồ sơ
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
        </div>

        <Card title="Tạo dự án bất động sản">
          <form className="grid grid-cols-2 gap-3" onSubmit={onCreate}>
            <Field label="Tên dự án" className="col-span-2">
              <input className="input" name="title" required placeholder="Căn hộ Sunrise Q7" />
            </Field>
            <Field label="Loại bất động sản">
              <select className="input" name="subtype" defaultValue="apartment">
                <option value="apartment">Căn hộ</option>
                <option value="house">Nhà ở</option>
                <option value="land">Đất nền</option>
              </select>
            </Field>
            <Field label="Mã cổ phần">
              <input className="input uppercase" name="symbol" required maxLength={8} placeholder="SUN" />
            </Field>
            <Field label="Địa chỉ" className="col-span-2">
              <input className="input" name="location" required placeholder="Quận 7, TP.HCM" />
            </Field>
            <Field label="Diện tích (m²)">
              <input className="input" name="area_m2" inputMode="decimal" placeholder="72" />
            </Field>
            <Field label="Tình trạng pháp lý">
              <input className="input" name="legal_status" placeholder="Sổ hồng" />
            </Field>
            <Field label="Định giá dự kiến (USD, tùy chọn)" className="col-span-2">
              <input className="input" name="valuation" inputMode="decimal" placeholder="5000000" />
            </Field>
            <Field label="Ảnh đại diện dự án (JPG, PNG, WebP — tùy chọn)" className="col-span-2">
              <input className="input" name="cover_file" type="file" accept="image/jpeg,image/png,image/webp" />
            </Field>
            <Field label="Mô tả" className="col-span-2">
              <textarea className="input" name="description" rows={2} />
            </Field>
            <button
              className="btn btn-ghost"
              type="submit"
              disabled={busy === "create"}
              onClick={() => (mode.current = "draft")}
            >
              Lưu nháp
            </button>
            <button className="btn" type="submit" disabled={busy === "create"} onClick={() => (mode.current = "tokenize")}>
              {busy === "create" ? "Đang tạo…" : "Tạo & phát hành"}
            </button>
          </form>
        </Card>
      </div>
    </>
  );
}
