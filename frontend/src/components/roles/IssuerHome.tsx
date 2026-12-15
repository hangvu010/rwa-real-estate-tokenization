"use client";

/*
 * Tài sản (issuer), approved preview 02. Question on this screen: which of my assets needs me, and
 * where is each one on the road from draft to operating?
 * One full-width list covers dossiers in every state and tokenized assets; new assets only enter
 * through the 7-step dossier wizard, so nothing can skip legal review, valuation and listing approval.
 */
import Link from "next/link";
import { useMemo, useState } from "react";
import { useShell } from "@/components/AppShell";
import { Tag } from "@/components/ds/primitives";
import { AssetStateTag, DossierTrack, PageHead, issuerNext, musdc } from "@/components/ds/workflow";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { api, type Dossier } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { SUBTYPE_LABEL, isoTime } from "@/lib/format";
import { useData } from "@/lib/useData";

type Row =
  | { kind: "dossier"; key: string; d: Dossier; title: string; sub: string; ref: string; updated: string | null }
  | {
      kind: "legacy";
      key: string;
      id: number;
      title: string;
      sub: string;
      ref: string;
      valuation: string;
      updated: string | null;
    };

const GROUPS: { key: string; label: string; match: (r: Row) => boolean }[] = [
  { key: "all", label: "Tất cả", match: () => true },
  { key: "mine", label: "Cần bạn xử lý", match: (r) => r.kind === "dossier" && issuerNext(r.d).mine },
  {
    key: "review",
    label: "Đang thẩm định",
    match: (r) => r.kind === "dossier" && ["submitted", "legal_review", "needs_info", "listing_review"].includes(r.d.state),
  },
  {
    key: "live",
    label: "Chào bán và vận hành",
    match: (r) => r.kind === "legacy" || ["approved", "offering", "operating", "liquidating"].includes(r.d.state),
  },
  {
    key: "closed",
    label: "Đã đóng",
    match: (r) => r.kind === "dossier" && ["rejected", "offering_failed", "closed"].includes(r.d.state),
  },
];

const NEW_DOSSIER = "/dashboard/dossiers/new";

export function IssuerHome() {
  const { user } = useAuth();
  const { notify, fail } = useShell();
  const dossiers = useData(() => api.dossiers(), fail);
  const assets = useData(api.listAssets, fail);
  const [group, setGroup] = useState("all");
  const [q, setQ] = useState("");

  const rows = useMemo<Row[] | null>(() => {
    if (!dossiers.data || !assets.data) return null;
    const fromDossier = new Set(dossiers.data.map((d) => d.real_estate_id).filter((x): x is number => x != null));
    const symbols = new Map(assets.data.map((a) => [a.id, a.symbol]));
    const out: Row[] = dossiers.data.map((d) => ({
      kind: "dossier",
      key: `d${d.id}`,
      d,
      title: d.title,
      sub: [SUBTYPE_LABEL[d.subtype] ?? d.subtype, d.address].filter(Boolean).join(", "),
      ref: [d.certificate_no && `GCN ${d.certificate_no}`, d.real_estate_id && symbols.get(d.real_estate_id)]
        .filter(Boolean)
        .join(" · "),
      updated: d.updated_at,
    }));
    // Tokens issued before the dossier flow existed (lab fixtures): shown so the list is complete, never creatable.
    for (const a of assets.data) {
      if (a.issuer_id !== user?.id || a.status === "draft" || !a.token_address || fromDossier.has(a.id)) continue;
      out.push({
        kind: "legacy",
        key: `a${a.id}`,
        id: a.id,
        title: a.title,
        sub: [SUBTYPE_LABEL[a.subtype] ?? a.subtype, a.location].filter(Boolean).join(", "),
        ref: a.symbol,
        valuation: a.valuation ?? "0",
        updated: a.created_at ?? null,
      });
    }
    const t = (s: string | null) => (s ? new Date(/[zZ]$/.test(s) ? s : `${s}Z`).getTime() : 0);
    return out.sort((x, y) => t(y.updated) - t(x.updated));
  }, [dossiers.data, assets.data, user?.id]);

  const needle = q.trim().toLowerCase();
  const g = GROUPS.find((x) => x.key === group)!;
  const shown = (rows ?? []).filter(
    (r) => g.match(r) && (!needle || `${r.title} ${r.sub} ${r.ref}`.toLowerCase().includes(needle)),
  );

  return (
    <>
      <PageHead
        title="Tài sản"
        sub="Mỗi bất động sản đi qua thẩm định pháp lý, định giá độc lập, SPV và hai khóa duyệt trước khi được phát hành token. Token chỉ được mint khi đợt chào bán đạt soft cap."
        actions={
          <>
            <ExportCsvButton path="/export/assets.csv" filename="assets.csv" onError={(m) => notify(m, "err")} />
            <Link href={NEW_DOSSIER} className="ds-btn ds-btn-primary">
              Hồ sơ phát hành mới
            </Link>
          </>
        }
      />

      <section className="ds-panel" aria-labelledby="assets-h">
        <div className="ds-panel-head">
          <h2 id="assets-h">Hồ sơ và tài sản của bạn</h2>
          <input
            className="ds-input ds-search"
            type="search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Tìm theo tên, mã token hoặc số GCN…"
            aria-label="Tìm tài sản"
          />
        </div>
        <div className="ds-filter" role="group" aria-label="Lọc theo trạng thái">
          {GROUPS.map((x) => (
            <button key={x.key} type="button" aria-pressed={group === x.key} onClick={() => setGroup(x.key)}>
              {x.label}
              <span className="num">{(rows ?? []).filter(x.match).length}</span>
            </button>
          ))}
        </div>

        {rows == null ? (
          <p className="ds-empty">Đang tải tài sản…</p>
        ) : rows.length === 0 ? (
          <div className="ds-empty">
            <p>Chưa có tài sản. Bắt đầu bằng hồ sơ phát hành: thông tin tài sản, giấy chứng nhận, SPV, rồi nộp duyệt.</p>
            <Link href={NEW_DOSSIER} className="ds-btn ds-btn-primary">
              Hồ sơ phát hành mới
            </Link>
          </div>
        ) : shown.length === 0 ? (
          <p className="ds-empty">Không có tài sản nào khớp bộ lọc.</p>
        ) : (
          <table className="ds-table">
            <thead>
              <tr>
                <th>Tài sản</th>
                <th>Trạng thái</th>
                <th>Tiến trình</th>
                <th className="r">Định giá (mUSDC)</th>
                <th>Việc tiếp theo</th>
                <th>Cập nhật</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((r) => {
                const next =
                  r.kind === "dossier"
                    ? issuerNext(r.d)
                    : { label: "Vận hành tài sản", who: "Bạn", href: `/dashboard/assets/${r.id}`, mine: false };
                const href = r.kind === "dossier" ? `/dashboard/dossiers/${r.d.id}` : `/dashboard/assets/${r.id}`;
                const valuation = r.kind === "dossier" ? r.d.valuation_raw : r.valuation;
                return (
                  <tr key={r.key}>
                    <td>
                      <Link className="ds-asset-name" href={href}>
                        {r.title}
                      </Link>
                      <div className="ds-faint" style={{ fontSize: 12 }}>
                        {r.sub}
                      </div>
                      {r.ref && <div className="ds-parcel">{r.ref}</div>}
                    </td>
                    <td>{r.kind === "dossier" ? <AssetStateTag state={r.d.state} /> : <Tag tone="closed">Phát hành trước P0</Tag>}</td>
                    <td>
                      {r.kind === "dossier" ? (
                        <DossierTrack d={r.d} />
                      ) : (
                        <span className="ds-faint" style={{ fontSize: 12 }}>
                          Không qua hồ sơ
                        </span>
                      )}
                    </td>
                    <td className="r num">
                      {valuation && valuation !== "0" ? musdc(valuation) : <span className="ds-faint">Chưa định giá</span>}
                    </td>
                    <td>
                      <Link
                        href={next.href}
                        className={`ds-btn ds-btn-sm ${next.mine ? "ds-btn-primary" : "ds-btn-secondary"}`}
                      >
                        {next.label}
                      </Link>
                      {next.who && (
                        <div className="ds-faint" style={{ fontSize: 12, marginTop: 4 }}>
                          {next.mine ? "Đến lượt bạn" : `Bên xử lý: ${next.who}`}
                        </div>
                      )}
                    </td>
                    <td className="nowrap num ds-muted">{isoTime(r.updated)}</td>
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
