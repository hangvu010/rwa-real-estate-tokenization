"use client";

import { useEffect, useState } from "react";
import { RefreshCcw } from "lucide-react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, PageHeader, Stat } from "@/components/ui";
import { useLanguage, type TranslateParams } from "@/context/LanguageContext";
import { api, type NetworkStatus } from "@/lib/api";
import { shortAddr } from "@/lib/format";
import { useData } from "@/lib/useData";

type TFn = (key: string, paramsOrFallback?: string | TranslateParams, fallback?: string) => string;

const REFRESH_MS = 3000;

const STATUS_TONE: Record<NetworkStatus["status"], "ok" | "warn" | "bad" | "plain"> = {
  ok: "ok",
  degraded: "warn",
  halted: "bad",
  offline: "bad",
};

function clock(ts: number, lang: string) {
  return new Date(ts * 1000).toLocaleTimeString(lang === "en" ? "en-US" : "vi-VN", { hour12: false });
}

function formatAge(s: number | null, t: TFn) {
  if (s == null) return "—";
  if (s < 60) return t("admin.network.ageSec", { n: Math.round(s) });
  if (s < 3600) return t("admin.network.ageMin", { n: Math.floor(s / 60) });
  return t("admin.network.ageHour", { n: Math.floor(s / 3600) });
}

function explain(r: NetworkStatus, t: TFn): string | null {
  const { n, quorum, alive } = r.bft;
  if (r.status === "offline") return t("admin.network.explain.offline");
  if (!n) return null;
  if (r.status === "halted" && alive != null && alive < quorum) {
    return t("admin.network.explain.haltedQuorum", { alive, n, quorum });
  }
  if (r.status === "halted") {
    return t("admin.network.explain.haltedStale", { age: formatAge(r.last_block_age_s, t) });
  }
  if (r.status === "degraded" && alive != null) {
    return t("admin.network.explain.degraded", {
      alive,
      n,
      quorum,
      margin: alive - quorum + 1,
    });
  }
  return null;
}

function NetworkPage() {
  const { t, lang } = useLanguage();
  const { fail } = useShell();
  const { data: r, reload } = useData(api.network, fail);
  const [live, setLive] = useState(true);

  useEffect(() => {
    if (!live) return;
    const id = window.setInterval(() => void reload(), REFRESH_MS);
    return () => window.clearInterval(id);
  }, [live, reload]);

  const multiNode = !!r && r.bft.n > 0;
  const note = r ? explain(r, t) : null;
  const upNodes = r ? r.nodes.filter((n) => n.up).length : 0;

  return (
    <>
      <PageHeader
        title={t("admin.network.title")}
        subtitle={t("admin.network.subtitle")}
        actions={
          <>
            <label className="btn btn-ghost cursor-pointer select-none">
              <input
                type="checkbox"
                className="accent-[#0D6A5B]"
                checked={live}
                onChange={(e) => setLive(e.target.checked)}
              />
              {t("admin.network.autoRefresh")}
            </label>
            <button className="btn btn-ghost" onClick={() => void reload()}>
              <RefreshCcw className="h-3.5 w-3.5" strokeWidth={1.75} /> {t("admin.refresh")}
            </button>
          </>
        }
      />

      {!r ? (
        <Card>
          <Empty>{t("admin.network.loading")}</Empty>
        </Card>
      ) : (
        <>
          <div className="mb-5 grid gap-3 sm:grid-cols-4">
            <Stat
              label={t("admin.network.stat.status")}
              value={
                <Badge tone={STATUS_TONE[r.status]}>{t(`admin.network.status.${r.status}`)}</Badge>
              }
              hint={
                multiNode
                  ? t("admin.network.stat.nodesSummary", {
                      alive: r.bft.alive ?? upNodes,
                      total: r.bft.n,
                    })
                  : t("admin.network.stat.demoMode")
              }
            />
            <Stat
              label={t("admin.network.stat.latestBlock")}
              value={r.block_number != null ? `#${r.block_number}` : "—"}
              hint={
                r.last_block_time
                  ? `${clock(r.last_block_time, lang)} · ${formatAge(r.last_block_age_s, t)}`
                  : undefined
              }
            />
            <Stat
              label={t("admin.network.stat.faultTolerance")}
              value={
                multiNode
                  ? t("admin.network.stat.faultValue", { f: r.bft.f })
                  : t("admin.network.stat.demoMode")
              }
              hint={
                multiNode
                  ? t("admin.network.stat.faultHint", { quorum: r.bft.quorum, n: r.bft.n })
                  : t("admin.network.stat.demoFaultHint")
              }
            />
            <Stat
              label={t("admin.network.stat.peers")}
              value={r.peer_count ?? "—"}
              hint={
                r.block_period_s ? t("admin.network.stat.periodHint", { s: r.block_period_s }) : undefined
              }
            />
          </div>

          {note && (
            <p
              className={`mb-5 rounded-md border px-4 py-3 text-[13px] ${
                r.status === "degraded"
                  ? "border-[#8A5300]/30 bg-[#8A5300]/[0.06]"
                  : "border-[#AD2417]/30 bg-[#AD2417]/[0.05]"
              }`}
            >
              {note}
            </p>
          )}

          {!multiNode && r.connected && (
            <Card className="mb-5">
              <p className="text-[13px] text-[#142030]/75">{t("admin.network.demoNotice")}</p>
            </Card>
          )}

          {r.nodes.length > 0 && (
            <Card
              title={t("admin.network.nodesTitle", { up: upNodes, total: r.nodes.length })}
              flush
              className="mb-5"
            >
              <table className="table">
                <thead>
                  <tr>
                    <th>{t("admin.network.col.node")}</th>
                    <th>{t("admin.network.col.status")}</th>
                    <th className="text-right">{t("admin.network.col.height")}</th>
                    <th className="text-right">{t("admin.network.col.peers")}</th>
                    <th>{t("admin.network.col.role")}</th>
                  </tr>
                </thead>
                <tbody>
                  {r.nodes.map((n) => (
                    <tr key={n.name}>
                      <td>
                        <div className="font-medium">{n.name}</div>
                      </td>
                      <td>
                        {n.up ? (
                          <Badge tone="ok">{t("admin.network.nodeUp")}</Badge>
                        ) : (
                          <Badge tone="bad">{t("admin.network.nodeDown")}</Badge>
                        )}
                      </td>
                      <td className="text-right tabular-nums">
                        {n.block_number != null ? `#${n.block_number}` : "—"}
                        {n.up &&
                          r.block_number != null &&
                          n.block_number != null &&
                          n.block_number < r.block_number - 1 && (
                            <div className="text-xs text-[#8A5300]">
                              {t("admin.network.behindBlocks", { n: r.block_number - n.block_number })}
                            </div>
                          )}
                      </td>
                      <td className="text-right tabular-nums">{n.peer_count ?? "—"}</td>
                      <td>
                        {n.is_validator
                          ? t("admin.network.roleValidator")
                          : t("admin.network.roleFull")}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          )}

          <div className="grid gap-5 xl:grid-cols-2">
            {multiNode && (
              <Card
                title={t("admin.network.validatorsTitle", { block: r.block_number ?? "—" })}
                flush
              >
                <table className="table">
                  <thead>
                    <tr>
                      <th>{t("admin.network.col.validator")}</th>
                      <th className="text-right">{t("admin.network.col.proposed")}</th>
                      <th className="text-right">{t("admin.network.col.lastBlock")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {r.validators.map((v) => (
                      <tr key={v.address}>
                        <td>
                          <div className="font-medium">
                            {v.name ?? t("admin.network.externalNode")}
                            {v.up === false && (
                              <span className="ml-2 text-xs font-normal text-[#AD2417]">
                                {t("admin.network.nodeOfflineTag")}
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="text-right tabular-nums">{v.proposed}</td>
                        <td className="text-right tabular-nums">
                          {v.last_proposed_block != null ? `#${v.last_proposed_block}` : "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Card>
            )}

            <Card title={t("admin.network.blocksTitle")} flush className={multiNode ? "" : "xl:col-span-2"}>
              {r.recent_blocks.length === 0 ? (
                <Empty>{t("admin.network.noBlocks")}</Empty>
              ) : (
                <table className="table">
                  <thead>
                    <tr>
                      <th>{t("admin.network.col.block")}</th>
                      <th>{t("admin.network.col.time")}</th>
                      <th className="text-right" title={t("admin.network.col.gapTooltip")}>
                        {t("admin.network.col.gap")}
                      </th>
                      {multiNode && <th>{t("admin.network.col.proposer")}</th>}
                      <th className="text-right">{t("admin.network.col.txCount")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {r.recent_blocks.map((b, i) => {
                      const prev = r.recent_blocks[i + 1];
                      const gap = prev && prev.number === b.number - 1 ? b.timestamp - prev.timestamp : null;
                      const slow = gap != null && r.block_period_s != null && gap > r.block_period_s + 1;
                      return (
                        <tr key={b.number}>
                          <td className="tabular-nums font-medium">#{b.number}</td>
                          <td className="whitespace-nowrap tabular-nums">{clock(b.timestamp, lang)}</td>
                          <td
                            className={`text-right whitespace-nowrap tabular-nums ${slow ? "font-semibold text-[#8A5300]" : ""}`}
                          >
                            {gap != null ? t("admin.network.gapSeconds", { s: gap }) : "—"}
                          </td>
                          {multiNode && (
                            <td className="whitespace-nowrap">{b.proposer_name ?? shortAddr(b.proposer)}</td>
                          )}
                          <td className="text-right tabular-nums">{b.tx_count}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </Card>
          </div>

          <Card className="mt-5">
            <details className="text-xs text-[var(--muted)]">
              <summary className="cursor-pointer select-none font-medium text-[var(--ink)]">
                {t("admin.techDetails")}
              </summary>
              <dl className="mt-3 grid gap-2 sm:grid-cols-3">
                <div>
                  <dt className="text-[var(--muted)]">{t("admin.network.techConsensus")}</dt>
                  <dd className="mono">{r.consensus ?? "—"}</dd>
                </div>
                <div>
                  <dt className="text-[var(--muted)]">{t("admin.network.techChainId")}</dt>
                  <dd className="mono">{r.chain_id ?? "—"}</dd>
                </div>
                <div>
                  <dt className="text-[var(--muted)]">{t("admin.network.techEndpoint")}</dt>
                  <dd className="mono break-all">{r.rpc_url}</dd>
                </div>
              </dl>
              {r.nodes.length > 0 && (
                <ul className="mt-3 grid gap-1 border-t border-[var(--line)] pt-2">
                  {r.nodes.map((n) => (
                    <li key={`tech-${n.name}`} className="mono flex flex-wrap gap-3">
                      <span className="font-medium text-[var(--ink)]">{n.name}</span>
                      <span>
                        {t("admin.network.techNodeAddress")}: {n.address ?? "—"}
                      </span>
                      <span>{n.rpc_url}</span>
                    </li>
                  ))}
                </ul>
              )}
              {multiNode && r.validators.length > 0 && (
                <ul className="mt-3 grid gap-1 border-t border-[var(--line)] pt-2">
                  {r.validators.map((v) => (
                    <li key={`tech-v-${v.address}`} className="mono flex flex-wrap gap-3">
                      <span className="font-medium text-[var(--ink)]">
                        {v.name ?? t("admin.network.externalNode")}
                      </span>
                      <span>{v.address}</span>
                    </li>
                  ))}
                </ul>
              )}
            </details>
          </Card>
        </>
      )}
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["admin", "compliance", "issuer", "investor", "appraiser", "property_manager", "auditor"]}>
      <NetworkPage />
    </AppShell>
  );
}
