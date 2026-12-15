"use client";

/*
 * Đợt chào bán. Câu hỏi: đợt nào đang mở, đã ký quỹ được bao nhiêu so với soft cap, đợt nào sắp đóng?
 * Số liệu: số đợt đang mở, tổng mUSDC đang ký quỹ, số đợt đóng trong 48 giờ (vạch cảnh báo), từng đợt so với soft cap.
 * Màu: xanh lam khi chưa tới soft cap, xanh ngọc khi đã đạt; chỉ "đóng trong 48 giờ" dùng màu nhắc việc.
 */
import Link from "next/link";
import { useMemo, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Tag } from "@/components/ds/primitives";
import { MiniCap, OfferingStateTag, PageHead, musdc, n0 } from "@/components/ds/workflow";
import { api } from "@/lib/api";
import { isoTime } from "@/lib/format";
import { useData } from "@/lib/useData";

const TABS = [
  { key: "live", label: "Đang mở", states: ["open", "paused"] },
  { key: "soon", label: "Sắp mở", states: ["scheduled"] },
  { key: "done", label: "Đã kết thúc", states: ["succeeded", "settled", "failed", "cancelled"] },
] as const;

const H48 = 48 * 3600 * 1000;
const ms = (iso: string | null) => {
  if (!iso) return NaN;
  const norm = /[zZ]$|[+-]\d{2}:\d{2}$/.test(iso) ? iso : `${iso}Z`;
  return new Date(norm).getTime();
};

function OfferingsPage() {
  const { role, fail } = useShell();
  const list = useData(() => api.offerings(), fail);
  const [tab, setTab] = useState<(typeof TABS)[number]["key"]>("live");
  const all = list.data;

  const figures = useMemo(() => {
    const now = Date.now();
    const rows = all ?? [];
    const live = rows.filter((o) => o.state === "open" || o.state === "paused");
    return {
      live: live.length,
      escrow: live.reduce((s, o) => s + o.sold_tokens * Number(o.price_raw), 0),
      closing: live.filter((o) => {
        const delta = ms(o.closes_at) - now;
        return delta > 0 && delta < H48;
      }).length,
      investors: live.reduce((s, o) => s + o.investor_count, 0),
    };
  }, [all]);

  const rows = (all ?? []).filter((o) => (TABS.find((t) => t.key === tab)!.states as readonly string[]).includes(o.state));

  return (
    <>
      <PageHead
        title="Đợt chào bán"
        sub={role === "investor" ? "Tiền đăng ký nằm trong hợp đồng ký quỹ; không đạt soft cap thì được hoàn 100%." : undefined}
      />
      <dl className="ds-figures" style={{ marginBottom: 24 }}>
        <div>
          <dt>Đang mở</dt>
          <dd>
            {all ? n0(figures.live) : "—"}
            <small>đợt</small>
          </dd>
        </div>
        <div>
          <dt>Đang ký quỹ</dt>
          <dd>
            {all ? musdc(figures.escrow) : "—"}
            <small>mUSDC</small>
          </dd>
        </div>
        <div>
          <dt>Nhà đầu tư</dt>
          <dd>{all ? n0(figures.investors) : "—"}</dd>
        </div>
        <div>
          <dt>Đóng trong 48 giờ</dt>
          <dd style={figures.closing ? { color: "var(--ds-amber)" } : undefined}>{all ? n0(figures.closing) : "—"}</dd>
        </div>
      </dl>
      <section className="ds-panel" aria-label="Danh sách đợt chào bán">
        <div className="ds-filter" role="group" aria-label="Lọc theo trạng thái">
          {TABS.map((t) => (
            <button key={t.key} type="button" aria-pressed={tab === t.key} onClick={() => setTab(t.key)}>
              {t.label}
              <span className="num">{(all ?? []).filter((o) => (t.states as readonly string[]).includes(o.state)).length}</span>
            </button>
          ))}
        </div>
        {all == null ? (
          <p className="ds-empty">Đang tải đợt chào bán…</p>
        ) : rows.length === 0 ? (
          <p className="ds-empty">
            {tab === "live" ? "Chưa có đợt nào đang nhận đăng ký." : tab === "soon" ? "Chưa có đợt nào lên lịch." : "Chưa có đợt nào kết thúc."}
          </p>
        ) : (
          <table className="ds-table">
            <thead>
              <tr>
                <th>Tài sản</th>
                <th>Trạng thái</th>
                <th className="r">Giá / token</th>
                <th>Đăng ký so với soft cap</th>
                <th className="r">Nhà đầu tư</th>
                <th>{tab === "soon" ? "Mở lúc" : "Đóng lúc"}</th>
                <th>
                  <span className="sr-only">Mở</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((o) => {
                const delta = ms(o.closes_at) - Date.now();
                const closing = (o.state === "open" || o.state === "paused") && delta > 0 && delta < H48;
                return (
                  <tr key={o.id}>
                    <td>
                      <Link className="ds-asset-name" href={`/dashboard/offerings/${o.id}`}>
                        {o.title}
                      </Link>
                      <div className="ds-parcel">
                        {o.symbol ?? "—"}
                        {o.foreign_only ? ", chỉ nhà đầu tư nước ngoài" : ""}
                      </div>
                    </td>
                    <td>
                      <OfferingStateTag state={o.state} />
                    </td>
                    <td className="r num">{musdc(o.price_raw)}</td>
                    <td>
                      <MiniCap o={o} />
                    </td>
                    <td className="r num">{n0(o.investor_count)}</td>
                    <td className="nowrap">
                      {isoTime(tab === "soon" ? o.opens_at : o.closes_at)}
                      {closing && (
                        <>
                          {" "}
                          <Tag tone="action">Sắp đóng</Tag>
                        </>
                      )}
                    </td>
                    <td className="r">
                      <Link href={`/dashboard/offerings/${o.id}`} className="ds-btn ds-btn-secondary ds-btn-sm">
                        {role === "investor" && o.state === "open" ? "Xem và đăng ký" : "Chi tiết"}
                      </Link>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["admin", "compliance", "issuer", "investor", "property_manager", "auditor"]}>
      <OfferingsPage />
    </AppShell>
  );
}
