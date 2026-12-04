"use client";
/* eslint-disable @next/next/no-img-element */

import Link from "next/link";
import { FormEvent, useMemo, useRef, useState, type ReactNode } from "react";
import { ChevronDown, ChevronUp, PauseCircle, Snowflake, X } from "lucide-react";
import { useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field, PageHeader, Stat } from "@/components/ui";
import { TableFilterBar, matchesSearch, type FilterOption } from "@/components/ui/TableFilterBar";
import { api, resolveCoverUrl, type OcrExtraction } from "@/lib/api";
import { SUBTYPE_LABEL, USDC_DECIMALS, friendlyBackendText, toRaw, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { useHoldings } from "@/lib/useHoldings";

const INVESTOR_SORT_OPTIONS: FilterOption[] = [
  { value: "balance_desc", vi: "Cổ phần nhiều nhất", en: "Highest holdings" },
  { value: "name_asc", vi: "Tên A → Z", en: "Name A → Z" },
  { value: "newest", vi: "Mới nhất", en: "Newest" },
];

export function InvestorHome() {
  const { notify, fail, usdcRaw, refreshUsdc } = useShell();
  const holdings = useHoldings(fail);
  const kyc = useData(api.kycStatus, fail);
  const flags = useData(api.myFlags, fail);
  const { busy, run } = useBusy();
  const [ocr, setOcr] = useState<OcrExtraction | null>(null);
  const [query, setQuery] = useState("");
  const [subtype, setSubtype] = useState("all");
  const [sort, setSort] = useState("balance_desc");
  const [pausedExpanded, setPausedExpanded] = useState(false);
  const [pausedDismissed, setPausedDismissed] = useState(false);
  const [frozenExpanded, setFrozenExpanded] = useState(false);
  const frontRef = useRef<HTMLInputElement>(null);
  const backRef = useRef<HTMLInputElement>(null);
  const formRef = useRef<HTMLFormElement>(null);

  const owned = useMemo(() => (holdings.data ?? []).filter((h) => BigInt(h.balance) > BigInt(0)), [holdings.data]);
  const ownedIds = useMemo(() => new Set(owned.map((h) => h.id)), [owned]);
  const flagByAsset = useMemo(() => {
    const m = new Map<number, { paused: boolean; frozen: boolean }>();
    for (const f of flags.data ?? []) m.set(f.asset_id, { paused: f.paused, frozen: f.frozen });
    return m;
  }, [flags.data]);
  const frozenFlags = useMemo(() => (flags.data ?? []).filter((f) => f.frozen), [flags.data]);
  const pausedFlags = useMemo(() => {
    const list = (flags.data ?? []).filter((f) => f.paused);
    // Prioritize assets the investor actually holds first (Binance portfolio notice pattern)
    return [...list].sort((a, b) => Number(ownedIds.has(b.asset_id)) - Number(ownedIds.has(a.asset_id)));
  }, [flags.data, ownedIds]);
  const ownedPaused = useMemo(() => pausedFlags.filter((f) => ownedIds.has(f.asset_id)), [pausedFlags, ownedIds]);
  const otherPausedCount = pausedFlags.length - ownedPaused.length;
  const visibleOwned = useMemo(() => {
    const filtered = owned.filter((h) => {
      if (!matchesSearch([h.title, h.symbol, h.location], query)) return false;
      if (subtype !== "all" && (h.subtype || "").toLowerCase() !== subtype) return false;
      return true;
    });
    return [...filtered].sort((a, b) => {
      if (sort === "name_asc") return a.title.localeCompare(b.title, "vi");
      if (sort === "newest") return b.id - a.id;
      const ba = BigInt(a.balance || "0");
      const bb = BigInt(b.balance || "0");
      return bb > ba ? 1 : bb < ba ? -1 : 0;
    });
  }, [owned, query, subtype, sort]);

  const hasFilters = Boolean(query.trim() || subtype !== "all" || sort !== "balance_desc");
  const resetFilters = () => {
    setQuery("");
    setSubtype("all");
    setSort("balance_desc");
  };

  const faucet = () =>
    run("faucet", async () => {
      try {
        await api.faucet(toRaw("10000", USDC_DECIMALS));
        await refreshUsdc();
        notify("Đã nhận 10.000 USD thử nghiệm");
      } catch (e) {
        fail(e);
      }
    });

  function onKyc(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const fd = new FormData(form);
    void run("kyc", async () => {
      try {
        await api.submitKyc({
          full_name: String(fd.get("full_name") || ""),
          id_number: String(fd.get("id_number") || ""),
          ocr_extraction_id: ocr?.id,
        });
        notify("Đã gửi hồ sơ xác minh danh tính");
        form.reset();
        await kyc.reload();
        await flags.reload();
      } catch (err) {
        fail(err);
      }
    });
  }

  const k = kyc.data;
  const kycBadge = !k ? (
    <Badge>…</Badge>
  ) : k.verified ? (
    <Badge tone="ok">Đã xác minh</Badge>
  ) : k.kyc_status === "pending" ? (
    <Badge tone="warn">Chờ duyệt</Badge>
  ) : k.removed ? (
    <Badge tone="bad">Đã bị thu hồi quyền</Badge>
  ) : k.kyc_status === "rejected" ? (
    <Badge tone="bad">Bị từ chối</Badge>
  ) : (
    <Badge>Chưa xác minh</Badge>
  );

  return (
    <>
      <PageHeader
        title="Danh mục sở hữu"
        actions={
          <button className="btn" disabled={busy === "faucet"} onClick={() => void faucet()}>
            {busy === "faucet" ? "…" : "Nhận 10.000 USD thử nghiệm"}
          </button>
        }
      />
      {k?.removed && (
        <Banner>
          Tài khoản của bạn đã bị Bộ phận tuân thủ thu hồi quyền giao dịch: hiện chưa thể mua, bán hay chuyển nhượng cổ phần. Vui lòng gửi lại hồ sơ xác minh danh tính bên dưới để được xét duyệt lại.
        </Banner>
      )}
      {frozenFlags.length > 0 && (
        <div
          role="alert"
          className="mb-3 rounded-lg border border-[var(--danger)]/40 bg-[#fdf1f0] px-3.5 py-2 text-[12.5px] text-[var(--danger)]"
        >
          <div className="flex items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-2">
              <Snowflake className="h-4 w-4 shrink-0" strokeWidth={1.9} />
              <span className="truncate font-medium">
                {frozenFlags.length === 1
                  ? `Tài khoản của bạn đang bị tạm khóa đối với ${frozenFlags[0].title} (${frozenFlags[0].symbol}).`
                  : `Tài khoản đang bị tạm khóa giao dịch với ${frozenFlags.length} tài sản: ${frozenFlags.map((f) => f.symbol).join(", ")}`}
              </span>
            </div>
            {frozenFlags.length > 1 && (
              <button
                type="button"
                onClick={() => setFrozenExpanded((v) => !v)}
                className="inline-flex shrink-0 items-center gap-1 rounded px-2 py-0.5 text-[12px] font-medium hover:bg-[var(--danger)]/10"
              >
                {frozenExpanded ? (
                  <>
                    Thu gọn <ChevronUp className="h-3.5 w-3.5" />
                  </>
                ) : (
                  <>
                    Chi tiết <ChevronDown className="h-3.5 w-3.5" />
                  </>
                )}
              </button>
            )}
          </div>
          {frozenExpanded && frozenFlags.length > 1 && (
            <ul className="mt-2 space-y-1 border-t border-[var(--danger)]/20 pt-2 text-[12px]">
              {frozenFlags.map((f) => (
                <li key={`fz-${f.asset_id}`} className="flex items-center justify-between gap-2">
                  <span>
                    <Link className="font-medium underline hover:opacity-80" href={`/dashboard/assets/${f.asset_id}`}>
                      {f.title} ({f.symbol})
                    </Link>
                    {" — "}tạm thời chưa thể mua, bán hay chuyển nhượng cho đến khi Bộ phận tuân thủ mở khóa.
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {pausedFlags.length > 0 && !pausedDismissed && (
        <div
          role="status"
          className="mb-4 rounded-lg border border-[#e0b44a]/60 bg-[#fdf7e8] px-3.5 py-2 text-[12.5px] text-[#7a5a12]"
        >
          <div className="flex items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-2">
              <PauseCircle className="h-4 w-4 shrink-0 text-[#b07d19]" strokeWidth={1.9} />
              <span className="truncate">
                {ownedPaused.length > 0 ? (
                  <>
                    <strong className="font-semibold">
                      {ownedPaused.length} tài sản bạn đang nắm giữ tạm dừng giao dịch
                    </strong>
                    {" ("}
                    {ownedPaused.map((f) => f.symbol).join(", ")}
                    {")"}
                    {otherPausedCount > 0 ? ` · và ${otherPausedCount} tài sản khác trên thị trường` : ""}
                  </>
                ) : (
                  <>
                    <strong className="font-semibold">{pausedFlags.length} tài sản trên thị trường đang tạm dừng:</strong>{" "}
                    {pausedFlags.map((f) => f.symbol).join(", ")}
                  </>
                )}
              </span>
            </div>
            <div className="flex shrink-0 items-center gap-1">
              <button
                type="button"
                onClick={() => setPausedExpanded((v) => !v)}
                className="inline-flex items-center gap-1 rounded px-2 py-0.5 text-[12px] font-medium hover:bg-[#e0b44a]/20"
              >
                {pausedExpanded ? (
                  <>
                    Thu gọn <ChevronUp className="h-3.5 w-3.5" />
                  </>
                ) : (
                  <>
                    Chi tiết ({pausedFlags.length}) <ChevronDown className="h-3.5 w-3.5" />
                  </>
                )}
              </button>
              <button
                type="button"
                aria-label="Ẩn thông báo tạm dừng"
                onClick={() => setPausedDismissed(true)}
                className="rounded p-1 hover:bg-[#e0b44a]/20"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
          {pausedExpanded && (
            <ul className="mt-2 space-y-1.5 border-t border-[#e0b44a]/35 pt-2 text-[12px]">
              {pausedFlags.map((f) => {
                const isMine = ownedIds.has(f.asset_id);
                return (
                  <li key={`ps-${f.asset_id}`} className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Link className="font-medium underline hover:opacity-80" href={`/dashboard/assets/${f.asset_id}`}>
                        {f.title} ({f.symbol})
                      </Link>
                      {isMine && (
                        <span className="rounded-full bg-[#e0b44a]/25 px-2 py-0.5 text-[10.5px] font-semibold text-[#6b4d0e]">
                          Đang nắm giữ
                        </span>
                      )}
                    </div>
                    <span className="text-[11.5px] opacity-85">Tạm dừng theo quyết định quản trị hệ thống</span>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-3">
        <Stat label="Số dư USD" value={usdcRaw == null ? "…" : usdc(usdcRaw)} />
        <Stat label="Bất động sản sở hữu" value={holdings.data ? owned.length : "…"} />
        <Stat label="Xác minh danh tính" value={kycBadge} />
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-3">
        <Card title="Cổ phần đang nắm giữ" className={k && !k.verified ? "lg:col-span-2" : "lg:col-span-3"} flush>
          {owned.length > 0 && (
            <TableFilterBar
              query={query}
              onQueryChange={setQuery}
              subtype={subtype}
              onSubtypeChange={setSubtype}
              sort={sort}
              onSortChange={setSort}
              sortOptions={INVESTOR_SORT_OPTIONS}
              totalCount={owned.length}
              shownCount={visibleOwned.length}
              hasActiveFilters={hasFilters}
              onReset={resetFilters}
            />
          )}
          {!holdings.data ? (
            <Empty>Đang tải…</Empty>
          ) : owned.length === 0 ? (
            <Empty>
              Chưa sở hữu cổ phần nào ·{" "}
              <Link className="font-medium text-[var(--accent)]" href="/dashboard/sale">
                Xem đợt mở bán lần đầu
              </Link>
            </Empty>
          ) : visibleOwned.length === 0 ? (
            <Empty>Không có cổ phần nào phù hợp với bộ lọc hiện tại</Empty>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Bất động sản</th>
                  <th>Loại</th>
                  <th className="text-right">Số cổ phần</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {visibleOwned.map((h) => {
                  const flag = flagByAsset.get(h.id);
                  return (
                    <tr key={h.id} className={flag?.paused || flag?.frozen ? "bg-[#FAF8F4]/60" : undefined}>
                      <td>
                        <div className="flex items-center gap-3">
                          <img
                            src={resolveCoverUrl(h.cover_url, h.subtype)}
                            alt={h.title}
                            className="h-9 w-12 shrink-0 rounded-lg object-cover border border-[#1B2A24]/10"
                          />
                          <div>
                            <div className="flex flex-wrap items-center gap-1.5 font-medium">
                              <span>{h.title}</span>
                              {flag?.paused && (
                                <span
                                  title="Giao dịch cổ phần đang tạm dừng theo quyết định của quản trị hệ thống"
                                  className="inline-flex items-center gap-1 rounded-full bg-[#fdf7e8] px-2 py-0.5 text-[11px] font-semibold text-[#8a6110] border border-[#e0b44a]/60"
                                >
                                  Tạm dừng
                                </span>
                              )}
                              {flag?.frozen && (
                                <span
                                  title="Tài khoản của bạn đang bị tạm khóa đối với cổ phần này"
                                  className="inline-flex items-center gap-1 rounded-full bg-[#fdf1f0] px-2 py-0.5 text-[11px] font-semibold text-[var(--danger)] border border-[var(--danger)]/35"
                                >
                                  Tạm khóa
                                </span>
                              )}
                            </div>
                            <div className="text-xs text-[var(--muted)]">{h.location}</div>
                          </div>
                        </div>
                      </td>
                      <td>{SUBTYPE_LABEL[h.subtype] ?? h.subtype}</td>
                      <td className="text-right tabular-nums">{tokens(h.balance, h.symbol)}</td>
                      <td className="text-right">
                        <Link className="btn btn-ghost btn-sm" href={`/dashboard/assets/${h.id}`}>
                          Hồ sơ
                        </Link>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </Card>


        {k && !k.verified && k.kyc_status === "pending" && (
          <Card title="Xác minh danh tính">
            <p className="text-[13px] text-[var(--muted)]">
              Hồ sơ xác minh danh tính của bạn đã được gửi và đang chờ Bộ phận tuân thủ xét duyệt. Thông tin quét tự động chỉ hỗ trợ điền nhanh — Bộ phận tuân thủ sẽ kiểm tra trước khi cấp quyền.
            </p>
          </Card>
        )}

        {k && !k.verified && k.kyc_status !== "pending" && (
          <Card title="Xác minh danh tính">
            <form ref={formRef} className="grid gap-3" onSubmit={onKyc}>
              <p className="text-[12px] text-[var(--muted)]">
                Tải ảnh hai mặt CCCD để hệ thống tự động điền thông tin (chỉ mang tính gợi ý). Ảnh được xóa ngay sau khi trích xuất; số CCCD của bạn luôn được mã hóa bảo mật riêng tư.
              </p>
              <Field label="Mặt trước CCCD">
                <input className="input" ref={frontRef} type="file" accept="image/*" />
              </Field>
              <Field label="Mặt sau CCCD">
                <input className="input" ref={backRef} type="file" accept="image/*" />
              </Field>
              <Field label="Họ và tên">
                <input className="input" name="full_name" required />
              </Field>
              <Field label="Số CCCD">
                <input className="input" name="id_number" required inputMode="numeric" />
              </Field>
              <button
                className="btn btn-ghost"
                type="button"
                disabled={busy === "ocr"}
                onClick={() =>
                  void run("ocr", async () => {
                    const front = frontRef.current?.files?.[0];
                    const back = backRef.current?.files?.[0];
                    if (!front) throw new Error("Hãy chọn ảnh mặt trước CCCD");
                    try {
                      const res = await api.ocrKyc(front, back || undefined);
                      setOcr(res);
                      const form = formRef.current;
                      const name = form?.elements.namedItem("full_name") as HTMLInputElement | null;
                      const id = form?.elements.namedItem("id_number") as HTMLInputElement | null;
                      const fields = res.fields || {};
                      if (name && fields.full_name) name.value = String(fields.full_name);
                      if (id && (fields.id_number || fields.id_number_masked)) {
                        // reveal payload includes the full number for the applicant
                        id.value = String(fields.id_number || "");
                      }
                      notify(`Đã quét giấy tờ (độ tin cậy ${res.confidence.toFixed(0)}%). Hãy kiểm tra lại thông tin trước khi gửi.`);
                    } catch (err) {
                      fail(err);
                    }
                  })
                }
              >
                {busy === "ocr" ? "Đang quét ảnh…" : "Quét ảnh & tự động điền"}
              </button>
              {ocr && (
                <div className="rounded-lg border border-[var(--line)] bg-[#fbfaf6] px-3 py-2 text-[12px]">
                  <div>Độ tin cậy nhận diện: {ocr.confidence.toFixed(0)}%</div>
                  <div>
                    {ocr.qr_ok || ocr.fields.qr_ok ? "Mã QR trên thẻ: đọc thành công. " : "Mã QR trên thẻ: không đọc được, đã đọc từ chữ trên ảnh. "}
                    {ocr.mrz_ok || ocr.fields.mrz_ok ? "Mặt sau thẻ: hợp lệ." : "Mặt sau thẻ: chưa xác thực đủ, vui lòng đối chiếu lại."}
                  </div>
                  {ocr.fields.birth_date ? <div>Ngày sinh: {String(ocr.fields.birth_date)}</div> : null}
                  {ocr.fields.sex_label || ocr.fields.sex ? <div>Giới tính: {String(ocr.fields.sex_label || ocr.fields.sex)}</div> : null}
                  {ocr.fields.nationality ? <div>Quốc tịch: {String(ocr.fields.nationality)}</div> : null}
                  {ocr.fields.residence ? <div>Nơi thường trú: {String(ocr.fields.residence)}</div> : null}
                  {(ocr.warnings || []).length > 0 && (
                    <ul className="mt-1 list-disc pl-4 break-words text-[#9b2c2c]">
                      {ocr.warnings.map((w) => (
                        <li key={w.code}>{friendlyBackendText(w.message)}</li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
              <button className="btn" type="submit" disabled={busy === "kyc"}>
                Gửi hồ sơ xác minh
              </button>
            </form>
          </Card>
        )}
      </div>
    </>
  );
}

function Banner({ tone = "bad", children }: { tone?: "bad" | "warn"; children: ReactNode }) {
  return (
    <div
      role="alert"
      className={`mb-3 rounded-lg border px-4 py-3 text-[13px] font-medium ${
        tone === "bad"
          ? "border-[var(--danger)] bg-[#fdf1f0] text-[var(--danger)]"
          : "border-[#e0b44a] bg-[#fdf7e8] text-[#7a5a12]"
      }`}
    >
      {children}
    </div>
  );
}
