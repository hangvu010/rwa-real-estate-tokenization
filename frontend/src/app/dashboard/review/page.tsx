"use client";

/*
 * Duyệt hồ sơ tài sản (Compliance, Admin). Câu hỏi: hồ sơ nào đang chờ tôi, chờ bao lâu rồi?
 * Số liệu: số hồ sơ chờ vai trò của tôi, hồ sơ chờ lâu nhất (nhắc việc khi quá 3 ngày), số hồ sơ chờ issuer.
 */
import Link from "next/link";
import { useMemo, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { ProcessTrack, Tag } from "@/components/ds/primitives";
import type { AssetState } from "@/components/ds/states";
import { AssetStateTag, PageHead, n0, nextStep } from "@/components/ds/workflow";
import { api, type Dossier } from "@/lib/api";
import { isoTime } from "@/lib/format";
import { useData } from "@/lib/useData";

const TABS = [
  { key: "submitted", label: "Chờ nhận", states: ["submitted"] },
  { key: "legal_review", label: "Thẩm định pháp lý", states: ["legal_review"] },
  { key: "listing_review", label: "Duyệt niêm yết", states: ["listing_review"] },
  { key: "needs_info", label: "Chờ issuer bổ sung", states: ["needs_info"] },
  { key: "done", label: "Đã duyệt", states: ["approved", "offering", "operating", "offering_failed", "liquidating", "closed"] },
  { key: "rejected", label: "Từ chối", states: ["rejected"] },
] as const;
type TabKey = (typeof TABS)[number]["key"];

const DAY = 86400 * 1000;
const age = (iso: string | null | undefined) => (iso ? Date.now() - new Date(/[zZ]$/.test(iso) ? iso : `${iso}Z`).getTime() : 0);

function ReviewPage() {
  const { role, fail } = useShell();
  const list = useData(() => api.dossiers(), fail);
  const mine: string[] = role === "admin" ? ["listing_review"] : ["submitted", "legal_review"];
  const [picked, setTab] = useState<TabKey | null>(null);
  const all = list.data;
  // Until the user picks a filter, open the first of my own queues that has work in it.
  const tab: TabKey = picked ?? ((mine.find((k) => (all ?? []).some((d) => d.state === k)) ?? mine[0]) as TabKey);

  const figures = useMemo(() => {
    const rows = all ?? [];
    const waiting = rows.filter((d) => mine.includes(d.state));
    const oldest = waiting.reduce((m, d) => Math.max(m, age(d.updated_at)), 0);
    return { waiting: waiting.length, oldestDays: Math.floor(oldest / DAY), issuer: rows.filter((d) => d.state === "needs_info").length };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [all, role]);

  const states = TABS.find((t) => t.key === tab)!.states as readonly string[];
  const rows = (all ?? []).filter((d) => states.includes(d.state)).sort((a, b) => age(b.updated_at) - age(a.updated_at));

  return (
    <>
      <PageHead title={role === "admin" ? "Duyệt niêm yết" : "Duyệt hồ sơ tài sản"} />
      <dl className="ds-figures" style={{ marginBottom: 24 }}>
        <div>
          <dt>Chờ bạn xử lý</dt>
          <dd>{all ? n0(figures.waiting) : "—"}</dd>
        </div>
        <div>
          <dt>Chờ lâu nhất</dt>
          <dd style={figures.oldestDays >= 3 ? { color: "var(--ds-amber)" } : undefined}>
            {all && figures.waiting ? n0(figures.oldestDays) : "—"}
            <small>ngày</small>
          </dd>
        </div>
        <div>
          <dt>Chờ issuer bổ sung</dt>
          <dd>{all ? n0(figures.issuer) : "—"}</dd>
        </div>
      </dl>
      <section className="ds-panel" aria-label="Hàng đợi hồ sơ">
        <div className="ds-filter" role="group" aria-label="Lọc theo bước">
          {TABS.map((t) => (
            <button key={t.key} type="button" aria-pressed={tab === t.key} onClick={() => setTab(t.key)}>
              {t.label}
              <span className="num">{(all ?? []).filter((d) => (t.states as readonly string[]).includes(d.state)).length}</span>
            </button>
          ))}
        </div>
        {all == null ? (
          <p className="ds-empty">Đang tải hồ sơ…</p>
        ) : rows.length === 0 ? (
          <p className="ds-empty">Không có hồ sơ nào ở bước này.</p>
        ) : (
          <table className="ds-table">
            <thead>
              <tr>
                <th>Tài sản</th>
                <th>Trạng thái</th>
                <th>Tiến trình</th>
                <th className="r">Tổng cung</th>
                <th>Cập nhật</th>
                <th>
                  <span className="sr-only">Hành động</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((d: Dossier) => {
                const days = Math.floor(age(d.updated_at) / DAY);
                return (
                  <tr key={d.id}>
                    <td>
                      <Link className="ds-asset-name" href={`/dashboard/dossiers/${d.id}`}>
                        {d.title}
                      </Link>
                      <div className="ds-parcel">{d.certificate_no ? `GCN ${d.certificate_no}` : "Chưa có GCN"}</div>
                    </td>
                    <td>
                      <AssetStateTag state={d.state} />
                    </td>
                    <td>
                      <ProcessTrack state={d.state as AssetState} />
                    </td>
                    <td className="r num">{n0(d.max_supply_tokens)}</td>
                    <td className="nowrap">
                      <span className="ds-muted">{isoTime(d.updated_at)}</span>
                      {mine.includes(d.state) && days >= 3 && (
                        <>
                          {" "}
                          <Tag tone="action">{days} ngày</Tag>
                        </>
                      )}
                    </td>
                    <td className="r">
                      <Link href={`/dashboard/dossiers/${d.id}`} className={`ds-btn ds-btn-sm ${mine.includes(d.state) ? "ds-btn-primary" : "ds-btn-secondary"}`}>
                        {nextStep(d, role)}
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
    <AppShell allow={["compliance", "admin"]}>
      <ReviewPage />
    </AppShell>
  );
}
