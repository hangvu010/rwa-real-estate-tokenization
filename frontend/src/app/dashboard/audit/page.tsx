"use client";

import { useMemo, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader } from "@/components/ui";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { api } from "@/lib/api";
import { ROLE_LABEL, isoTime, shortAddr } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { Button, Tag } from "@/components/ds/primitives";
import { n0 } from "@/components/ds/workflow";

/** Hash-chained workflow log vs the head last anchored on RiskAnchor (compliance anchors; admin reads). */
function AnchorPanel() {
  const { role, notify, fail } = useShell();
  const status = useData(api.auditAnchorStatus, fail);
  const { busy, run } = useBusy();
  const s = status.data;
  const tone = !s ? "neutral" : !s.chain_ok ? "legal" : s.matches === false ? "legal" : s.anchored ? "good" : "action";
  const verdict = !s
    ? "Đang kiểm tra…"
    : !s.chain_ok
      ? `Chuỗi băm bị đứt tại bản ghi #${s.first_bad_id}`
      : !s.anchored
        ? "Chưa neo lên chain"
        : s.matches === false
          ? "Bản ghi đã neo không còn khớp"
          : "Khớp với bản neo trên chain";
  return (
    <section className="ds-panel" aria-labelledby="anchor" style={{ marginBottom: 24 }}>
      <div className="ds-panel-head">
        <h2 id="anchor">Neo nhật ký trạng thái lên RiskAnchor</h2>
        <Tag tone={tone}>{verdict}</Tag>
      </div>
      <div className="ds-panel-body">
        <dl className="ds-figures" style={{ border: 0 }}>
          <div>
            <dt>Bản ghi chuyển trạng thái</dt>
            <dd>{s ? n0(s.entries) : "—"}</dd>
          </div>
          <div>
            <dt>Đã neo</dt>
            <dd>{s?.anchored ? n0(s.anchored.entries) : "—"}</dd>
          </div>
          <div>
            <dt>Chưa neo</dt>
            <dd style={s?.entries_since_anchor ? { color: "var(--ds-amber)" } : undefined}>{s?.entries_since_anchor != null ? n0(s.entries_since_anchor) : s ? n0(s.entries) : "—"}</dd>
          </div>
          <div>
            <dt>Lần neo gần nhất</dt>
            <dd style={{ fontSize: 15 }}>{s?.anchored ? isoTime(s.anchored.anchored_at) : "—"}</dd>
          </div>
        </dl>
        {s?.anchored && (
          <p className="ds-faint ds-hash" title={s.anchored.head}>
            head {s.anchored.head}
          </p>
        )}
        {role === "compliance" && (
          <Button
            variant="primary"
            disabled={!s || !s.chain_ok || busy === "anchor" || s.entries_since_anchor === 0}
            onClick={() =>
              void run("anchor", async () => {
                try {
                  await api.anchorAudit();
                  notify("Đã neo đầu chuỗi nhật ký lên RiskAnchor");
                  await status.reload();
                } catch (err) {
                  fail(err);
                }
              })
            }
          >
            {busy === "anchor" ? "Đang neo…" : "Neo bản ghi mới nhất"}
          </Button>
        )}
        {s && s.history.length > 0 && (
          <table className="ds-table" style={{ marginTop: 16 }}>
            <thead>
              <tr>
                <th>Thời điểm</th>
                <th className="r">Số bản ghi</th>
                <th>Head</th>
                <th>Tx</th>
              </tr>
            </thead>
            <tbody>
              {s.history.slice(0, 5).map((h) => (
                <tr key={h.tx_hash}>
                  <td className="nowrap">{isoTime(h.created_at)}</td>
                  <td className="r num">{n0(h.entries)}</td>
                  <td className="ds-hash" title={h.head}>{shortAddr(h.head)}</td>
                  <td className="ds-hash" title={h.tx_hash}>{shortAddr(h.tx_hash)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}

function AuditPage() {
  const { notify, fail } = useShell();
  const rows = useData(() => api.auditLog(500), fail).data;
  const [q, setQ] = useState("");
  const [role, setRole] = useState("");

  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return (rows ?? []).filter(
      (r) =>
        (!role || r.role_label === role) &&
        (!needle ||
          [r.action, r.contract, r.tx_hash, r.username ?? "", r.payload].some((v) => v.toLowerCase().includes(needle)))
    );
  }, [rows, q, role]);

  return (
    <>
      <PageHeader
        title="Nhật ký kiểm toán"
        subtitle="Mọi thao tác ký giao dịch hoặc thay đổi off-chain nhạy cảm (xóa bản nháp, xem CCCD, đồng bộ cache)."
        actions={<ExportCsvButton path="/export/audit.csv" filename="audit.csv" onError={(m) => notify(m, "err")} />}
      />
      <AnchorPanel />
      <Card
        title={`Bản ghi (${filtered.length})`}
        actions={
          <div className="flex gap-2">
            <select className="input h-8 w-36 text-xs" value={role} onChange={(e) => setRole(e.target.value)}>
              <option value="">Tất cả vai trò</option>
              {Object.entries(ROLE_LABEL).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
            <input className="input h-8 w-56 text-xs" placeholder="Tìm hành động, hợp đồng, tx…" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
        }
        flush
      >
        {!rows ? (
          <Empty>Đang tải…</Empty>
        ) : filtered.length === 0 ? (
          <Empty>Không có bản ghi</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Thời điểm</th>
                <th>Người thực hiện</th>
                <th>Hành động</th>
                <th>Hợp đồng</th>
                <th>Tx</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((r) => (
                <tr key={r.id}>
                  <td className="whitespace-nowrap text-[13px]">{isoTime(r.created_at)}</td>
                  <td>
                    <div className="font-medium">{r.username ?? "—"}</div>
                    <div className="text-xs text-[var(--muted)]">{ROLE_LABEL[r.role_label] ?? r.role_label}</div>
                  </td>
                  <td>
                    <span className="mono font-semibold" data-no-i18n="true">
                      {r.action}
                    </span>
                    {r.payload && r.payload !== "{}" && (
                      <div className="mono max-w-[360px] truncate text-[var(--muted)]" title={r.payload} data-no-i18n="true">
                        {formatAuditPayload(r.payload)}
                      </div>
                    )}
                  </td>
                  <td>{r.contract === "off-chain" ? <Badge tone="warn">off-chain</Badge> : <span className="mono">{r.contract}</span>}</td>
                  <td className="mono" title={r.tx_hash}>
                    {r.tx_hash ? shortAddr(r.tx_hash) : "—"}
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

export default function Page() {
  return (
    <AppShell allow={["admin", "compliance", "auditor"]}>
      <AuditPage />
    </AppShell>
  );
}

const MAX_UINT256 = "115792089237316195423570985008687907853269984665640564039457584007913129639935";

/** C11: readable audit parameters — drop the raw tuple parentheses and name an unlimited allowance. */
function formatAuditPayload(payload: string): string {
  let out = payload.trim();
  if (out.startsWith("(") && out.endsWith(")")) out = out.slice(1, -1);
  out = out.split(MAX_UINT256).join("không giới hạn (uint256 tối đa)");
  return out;
}
