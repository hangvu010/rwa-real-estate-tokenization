"use client";

import { useEffect, useMemo, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader, Who } from "@/components/ui";
import { KycRevokeCheckbox, KycRevokeResult } from "@/components/KycRevokeOption";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { api, type AmlAlert, type KycRevocationResult } from "@/lib/api";
import { dateTime, isoTime, shortAddr, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

const KIND_LABEL: Record<string, string> = {
  market_buy: "Mua thứ cấp",
  primary_buy: "Mua sơ cấp",
  p2p_transfer: "Chuyển P2P",
};

const STATUS_TONE: Record<string, "ok" | "bad" | "warn" | "plain"> = {
  open: "warn",
  escalated: "bad",
  frozen: "bad",
  dismissed: "ok",
};

const STATUS_LABEL: Record<string, string> = {
  open: "Chờ xử lý",
  escalated: "Đã nâng cấp",
  frozen: "Đã đóng băng",
  dismissed: "Đã bỏ qua",
};

function scoreTone(score: number): "bad" | "warn" | "ok" {
  if (score >= 75) return "bad";
  if (score >= 55) return "warn";
  return "ok";
}

function FeatureName({ name }: { name: string }) {
  return <span className="font-mono text-[12px]">{name}</span>;
}

function AmlPage() {
  const { notify, fail } = useShell();
  const [filter, setFilter] = useState<string>("open");
  const [kind, setKind] = useState<string>("all");
  const list = useData(
    () => api.amlAlerts({ status: filter === "all" ? undefined : filter, kind: kind === "all" ? undefined : kind }),
    fail,
  );
  const [selected, setSelected] = useState<AmlAlert | null>(null);
  const [note, setNote] = useState("");
  const [revokeKyc, setRevokeKyc] = useState(false);
  const [revokeConfirm, setRevokeConfirm] = useState(false);
  const [revokeResult, setRevokeResult] = useState<KycRevocationResult | null>(null);
  const { busy, run } = useBusy();

  const items = useMemo(() => list.data?.items ?? [], [list.data]);
  const openCount = list.data?.open ?? 0;
  const current = useMemo(() => {
    if (!selected) return null;
    return items.find((a) => a.id === selected.id) ?? selected;
  }, [items, selected]);

  const reload = list.reload;
  useEffect(() => {
    void reload();
  }, [filter, kind, reload]);

  const refresh = async () => {
    await list.reload();
    if (selected) {
      try {
        setSelected(await api.amlAlert(selected.id));
      } catch {
        /* the row may have been filtered out */
      }
    }
  };

  const indexAndScore = () =>
    run("index", async () => {
      try {
        const res = await api.amlIndex();
        notify(`Đã quét ${res.scanned_logs} log, thêm ${res.inserted} event, gắn cờ ${res.scored_new_flagged} giao dịch`);
        await refresh();
      } catch (e) {
        fail(e);
      }
    });

  const freezeFromAlert = () => {
    if (!current) return;
    if (revokeKyc && !revokeConfirm) {
      setRevokeConfirm(true);
      return;
    }
    const id = current.id;
    const withRevoke = revokeKyc;
    void run("freeze", async () => {
      try {
        const row = await api.amlFreeze(id, note, withRevoke);
        const rev = row.kyc_revocation ?? null;
        setRevokeResult(rev);
        notify(
          rev && !rev.ok
            ? "Đã đóng băng ví, nhưng thu hồi KYC chưa hoàn tất"
            : rev
              ? "Đã đóng băng ví và thu hồi KYC (ONCHAINID)"
              : "Đã đóng băng ví (setFrozen) và neo quyết định on-chain",
        );
        setSelected(row);
        setNote("");
        setRevokeKyc(false);
        setRevokeConfirm(false);
        await refresh();
      } catch (e) {
        fail(e);
      }
    });
  };

  const act = (key: string, fn: () => Promise<AmlAlert>, ok: string) =>
    run(key, async () => {
      try {
        const row = await fn();
        notify(ok);
        setSelected(row);
        setNote("");
        await refresh();
      } catch (e) {
        fail(e);
      }
    });

  return (
    <>
      <PageHeader
        title="Cảnh báo AML"
        subtitle="AI chỉ gợi ý, Compliance quyết định. Điểm rủi ro kết hợp rule đỏ và Isolation Forest; đóng băng vẫn gọi AssetToken.setFrozen."
        actions={
          <>
            <select
              className="input w-40"
              value={filter}
              onChange={(e) => {
                setFilter(e.target.value);
                setSelected(null);
              }}
              aria-label="Lọc trạng thái"
            >
              <option value="open">Chờ xử lý ({openCount})</option>
              <option value="escalated">Đã nâng cấp</option>
              <option value="frozen">Đã đóng băng</option>
              <option value="dismissed">Đã bỏ qua</option>
              <option value="all">Tất cả</option>
            </select>
            <select
              className="input w-44"
              value={kind}
              onChange={(e) => {
                setKind(e.target.value);
                setSelected(null);
              }}
              aria-label="Lọc loại giao dịch"
            >
              <option value="all">Mọi loại</option>
              <option value="market_buy">Mua thứ cấp</option>
              <option value="primary_buy">Mua sơ cấp</option>
              <option value="p2p_transfer">Chuyển P2P</option>
            </select>
            <button className="btn btn-sm" disabled={busy === "index"} onClick={() => void indexAndScore()}>
              {busy === "index" ? "Đang quét…" : "Quét chain & chấm điểm"}
            </button>
            <ExportCsvButton path="/export/aml-alerts.csv" filename="aml-alerts.csv" onError={(m) => notify(m, "err")} />
          </>
        }
      />
      {list.data?.model && !list.data.model.model_loaded && (
        <div className="mb-4 rounded-md border border-[#b45309] bg-[#fef3c7] px-4 py-3 text-sm text-[#142030]" role="alert" data-testid="aml-model-status">
          Mô hình Isolation Forest chưa nạp được (scikit-learn {list.data.model.sklearn_version}). Cảnh báo chỉ dựa trên
          rule đỏ; hãy kiểm tra phiên bản scikit-learn hoặc huấn luyện lại bằng scripts/train_aml.py.{" "}
          {list.data.model.error}
        </div>
      )}
      {list.data?.model?.model_loaded && (
        <p className="mb-4 text-xs text-[#142030]/60" data-testid="aml-model-status">
          Mô hình Isolation Forest đã nạp ({list.data.model.model_version}, scikit-learn{" "}
          {list.data.model.sklearn_version}).
        </p>
      )}
      <div className="grid items-start gap-5 lg:grid-cols-5">
        <Card
          className="lg:col-span-3"
          title="Hàng đợi rủi ro"
          flush
          actions={<span className="text-xs text-[#142030]/50">{items.length} cảnh báo</span>}
        >
          {!list.data ? (
            <Empty>Đang tải…</Empty>
          ) : items.length === 0 ? (
            <Empty>Không có cảnh báo trong bộ lọc này. Hãy quét chain & chấm điểm sau các giao dịch mới.</Empty>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Điểm</th>
                  <th>Loại</th>
                  <th>Ví</th>
                  <th>Tài sản</th>
                  <th>Rule</th>
                  <th>Trạng thái</th>
                </tr>
              </thead>
              <tbody>
                {items.map((row) => (
                  <tr
                    key={row.id}
                    className={`cursor-pointer ${current?.id === row.id ? "bg-[#E4E8ED]/80" : ""}`}
                    tabIndex={0}
                    aria-selected={current?.id === row.id}
                    onClick={() => {
                      setSelected(row);
                      setNote(row.note ?? "");
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        setSelected(row);
                        setNote(row.note ?? "");
                      }
                    }}
                  >
                    <td>
                      <Badge tone={scoreTone(row.risk_score)}>{row.risk_score.toFixed(0)}</Badge>
                    </td>
                    <td>{KIND_LABEL[row.kind] ?? row.kind}</td>
                    <td>
                      <Who name={row.wallet_name || shortAddr(row.wallet)} address={row.wallet} />
                    </td>
                    <td>{row.symbol ?? "—"}</td>
                    <td className="max-w-[12rem] truncate text-xs">
                      {row.rule_flags.length ? row.rule_flags.map((f) => f.code).join(", ") : "IF"}
                    </td>
                    <td>
                      <Badge tone={STATUS_TONE[row.status] ?? "plain"}>{STATUS_LABEL[row.status] ?? row.status}</Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
        <Card className="lg:col-span-2" title={current ? `Cảnh báo #${current.id}` : "Chi tiết"}>
          {!current ? (
            <Empty>Chọn một dòng để xem giải thích và ra quyết định.</Empty>
          ) : (
            <div className="space-y-4 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={scoreTone(current.risk_score)}>Điểm {current.risk_score.toFixed(1)} / 100</Badge>
                <Badge tone={STATUS_TONE[current.status] ?? "plain"}>{STATUS_LABEL[current.status] ?? current.status}</Badge>
                <span className="text-xs text-[#142030]/50">{current.model_version}</span>
              </div>
              <dl className="grid grid-cols-[8.5rem_1fr] gap-x-3 gap-y-1.5 text-[13px]">
                <dt className="text-[#142030]/50">Loại</dt>
                <dd>{KIND_LABEL[current.kind] ?? current.kind}</dd>
                <dt className="text-[#142030]/50">Ví</dt>
                <dd>
                  <Who name={current.wallet_name || shortAddr(current.wallet)} address={current.wallet} />
                </dd>
                <dt className="text-[#142030]/50">Đối tác</dt>
                <dd>
                  {current.counterparty ? (
                    <Who name={current.counterparty_name || shortAddr(current.counterparty)} address={current.counterparty} />
                  ) : (
                    "—"
                  )}
                </dd>
                <dt className="text-[#142030]/50">Tài sản</dt>
                <dd>{current.title ? `${current.title} (${current.symbol})` : (current.symbol ?? "—")}</dd>
                <dt className="text-[#142030]/50">Số lượng</dt>
                <dd>{tokens(current.amount, current.symbol ?? "")}</dd>
                <dt className="text-[#142030]/50">Giá trị</dt>
                <dd>{current.cost ? usdc(current.cost) : "—"}</dd>
                <dt className="text-[#142030]/50">Thời điểm</dt>
                <dd>{current.block_timestamp ? dateTime(current.block_timestamp) : "—"}</dd>
                <dt className="text-[#142030]/50">Giao dịch</dt>
                <dd className="break-all font-mono text-[11px]">{current.tx_hash}</dd>
              </dl>

              <div>
                <h3 className="mb-1.5 text-[13px] font-semibold">Rule đã kích hoạt</h3>
                {current.rule_flags.length === 0 ? (
                  <p className="text-[13px] text-[#142030]/60">Không có rule đỏ; Isolation Forest đánh dấu điểm bất thường.</p>
                ) : (
                  <ul className="space-y-1.5">
                    {current.rule_flags.map((f) => (
                      <li key={f.code} className="rounded-md border border-[#E4E8ED] bg-[#EEF1F4] px-2.5 py-1.5">
                        <div className="flex items-center gap-2">
                          <Badge tone={f.severity === "high" ? "bad" : f.severity === "medium" ? "warn" : "plain"}>
                            {f.severity}
                          </Badge>
                          <span className="font-medium">{f.label}</span>
                        </div>
                        <p className="mt-0.5 text-[12px] text-[#142030]/70">{f.detail}</p>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div>
                <h3 className="mb-1.5 text-[13px] font-semibold">Top 5 đặc trưng (z-score)</h3>
                {current.contributions.length === 0 ? (
                  <p className="text-[13px] text-[#142030]/60">Chưa có thống kê train để giải thích.</p>
                ) : (
                  <table className="table text-[12px]">
                    <thead>
                      <tr>
                        <th>Đặc trưng</th>
                        <th className="text-right">Giá trị</th>
                        <th className="text-right">z</th>
                      </tr>
                    </thead>
                    <tbody>
                      {current.contributions.map((c) => (
                        <tr key={c.feature}>
                          <td>
                            <FeatureName name={c.feature} />
                          </td>
                          <td className="text-right tabular-nums">{c.value.toFixed(3)}</td>
                          <td className="text-right tabular-nums">{c.z.toFixed(2)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>

              {current.report_hash && (
                <div className="text-[12px]">
                  <div className="text-[#142030]/50">reportHash (keccak256)</div>
                  <div className="break-all font-mono text-[11px]">{current.report_hash}</div>
                  {current.anchor_tx_hash && (
                    <>
                      <div className="mt-1 text-[#142030]/50">Neo on-chain (RiskAnchor)</div>
                      <div className="break-all font-mono text-[11px]">{current.anchor_tx_hash}</div>
                    </>
                  )}
                </div>
              )}

              {current.reviewer && (
                <p className="text-[12px] text-[#142030]/60">
                  {current.reviewer} · {isoTime(current.reviewed_at)} {current.note ? `· ${current.note}` : ""}
                </p>
              )}

              {current.status === "open" || current.status === "escalated" ? (
                <div className="space-y-2 border-t border-[#E4E8ED] pt-3">
                  <label className="block text-[12px] text-[#142030]/60">
                    Ghi chú quyết định
                    <textarea
                      className="input mt-1 min-h-[4.5rem] w-full"
                      value={note}
                      onChange={(e) => setNote(e.target.value)}
                      maxLength={500}
                      placeholder="Lý do bỏ qua, nâng cấp hoặc đóng băng"
                    />
                  </label>
                  <KycRevokeCheckbox
                    id="aml-revoke-kyc"
                    checked={revokeKyc}
                    disabled={busy != null}
                    onChange={(v) => {
                      setRevokeKyc(v);
                      setRevokeConfirm(false);
                    }}
                  />
                  {revokeConfirm && (
                    <p
                      role="alert"
                      className="rounded-md border border-[var(--danger)] px-3 py-2 text-sm text-[var(--danger)]"
                    >
                      Xác nhận thu hồi KYC: ví này sẽ bị chặn trên mọi tài sản cho đến khi làm lại KYC. Mở băng sau
                      này không khôi phục KYC. Bấm «Xác nhận thu hồi» để tiếp tục.
                    </p>
                  )}
                  <div className="flex flex-wrap gap-2">
                    <button
                      className="btn btn-sm"
                      disabled={busy != null}
                      onClick={() =>
                        void act("dismiss", () => api.amlDismiss(current.id, note), "Đã bỏ qua và neo quyết định trên RiskAnchor")
                      }
                    >
                      {busy === "dismiss" ? "…" : "Bỏ qua"}
                    </button>
                    {current.status === "open" && (
                      <button
                        className="btn btn-sm"
                        disabled={busy != null}
                        onClick={() =>
                          void act("escalate", () => api.amlEscalate(current.id, note), "Đã nâng cấp và neo on-chain")
                        }
                      >
                        {busy === "escalate" ? "…" : "Nâng cấp"}
                      </button>
                    )}
                    <button
                      className="btn btn-danger btn-sm"
                      disabled={busy != null}
                      onClick={freezeFromAlert}
                    >
                      {busy === "freeze" ? "…" : revokeConfirm ? "Xác nhận thu hồi" : "Đóng băng ví"}
                    </button>
                  </div>
                  <KycRevokeResult result={revokeResult} />
                  <p className="text-[11px] text-[#142030]/50">Không tự đóng băng. Mỗi quyết định được neo hash lên RiskAnchor.</p>
                </div>
              ) : null}
            </div>
          )}
        </Card>
      </div>
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["compliance"]}>
      <AmlPage />
    </AppShell>
  );
}
