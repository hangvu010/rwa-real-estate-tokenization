"use client";

import { FormEvent, useMemo, useState } from "react";
import { useShell } from "@/components/AppShell";
import { SaleAppraisalNotice } from "@/components/governance/SaleAppraisalNotice";
import { Badge, Card, Empty, Field, Who } from "@/components/ui";
import { useLanguage } from "@/context/LanguageContext";
import {
  governanceApi,
  type GovActionInput,
  type GovAsset,
  type LabUser,
  type PropertyStatus,
  type Proposal,
  type ProposalState,
} from "@/lib/api";
import { USDC_DECIMALS, dateTime, duration, friendlyError, shortAddr, toRaw, tokens, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

export function stateTone(s: ProposalState) {
  if (s === "Executed" || s === "Succeeded") return "ok" as const;
  if (s === "Active" || s === "Queued") return "info" as const;
  if (s === "Defeated" || s === "Canceled" || s === "Expired") return "bad" as const;
  return "warn" as const;
}

const PROPERTY_STATUSES: PropertyStatus[] = ["Active", "ForSale", "UnderRenovation", "Sold"];

const big = (x: string | null | undefined) => BigInt(x || "0");
const share = (part: bigint, whole: bigint) => (whole === BigInt(0) ? 0 : Number((part * BigInt(10000)) / whole) / 100);

/** For / against / abstain against the votable supply at the snapshot, with the quorum line. */
function Tally({ p }: { p: Proposal }) {
  const { t } = useLanguage();
  const total = big(p.votable_supply_at_snapshot);
  const f = big(p.for_votes);
  const a = big(p.against_votes);
  const ab = big(p.abstain_votes);
  const q = share(big(p.quorum), total);
  return (
    <div className="space-y-1.5">
      <div
        className="relative flex h-2 overflow-hidden rounded-full bg-[var(--surface-muted)]"
        role="img"
        aria-label={t("gov.prop.tallyAria", {
          forPct: share(f, total),
          againstPct: share(a, total),
          abstainPct: share(ab, total),
          quorumPct: q,
        })}
      >
        <div className="h-full bg-[var(--ok)]" style={{ width: `${share(f, total)}%` }} />
        <div className="h-full bg-[var(--danger)]" style={{ width: `${share(a, total)}%` }} />
        <div className="h-full bg-[var(--bronze-light)]" style={{ width: `${share(ab, total)}%` }} />
        {q > 0 && (
          <div
            className="absolute inset-y-0 w-px bg-[var(--ink)]"
            style={{ left: `${q}%` }}
            title={t("gov.prop.quorumTip", { pct: q })}
          />
        )}
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-0.5 text-xs text-[var(--muted)] tabular-nums">
        <span>
          <span className="font-medium text-[var(--ok)]">{t("gov.prop.voteFor")}</span> {tokens(p.for_votes)}
        </span>
        <span>
          <span className="font-medium text-[var(--danger)]">{t("gov.prop.voteAgainst")}</span> {tokens(p.against_votes)}
        </span>
        <span>
          {t("gov.prop.voteAbstain")} {tokens(p.abstain_votes)}
        </span>
        <span>
          {t("gov.prop.quorumLine", { amount: tokens(p.quorum) })}
          {p.quorum_reached ? t("gov.prop.quorumReached") : t("gov.prop.quorumPending")}
        </span>
      </div>
    </div>
  );
}

function ActionLine({ a }: { a: Proposal["actions"][number] }) {
  const { t } = useLanguage();
  if (a.type === "require_fresh_appraisal") {
    return <>{t("gov.prop.action.appraisal")}</>;
  }
  if (a.type === "treasury_payout") {
    return (
      <>
        {t("gov.prop.action.payout", {
          amount: a.amount_display ?? usdc(a.amount),
          recipient: a.recipient_name ?? shortAddr(a.recipient),
        })}
      </>
    );
  }
  if (a.type === "set_status") {
    const statusText = a.status
      ? t(`gov.prop.status.${a.status}`, a.status_label ?? a.status)
      : (a.status_label ?? "");
    return (
      <>
        {t("gov.prop.action.setStatus", { status: statusText })}
        {a.note ? ` · ${a.note}` : ""}
      </>
    );
  }
  if (a.type === "set_manager") {
    return (
      <>
        {t("gov.prop.action.setManager", { name: a.name || a.manager_name || shortAddr(a.manager) })}
      </>
    );
  }
  return (
    <>
      {t("gov.prop.action.recordDecision", { docRef: shortAddr(a.document_hash) })}
      {a.note ? ` · ${a.note}` : ""}
    </>
  );
}

function useTimingText(p: Proposal) {
  const { t } = useLanguage();
  if (p.state === "Pending") {
    return t("gov.prop.timing.pending", { blocks: p.blocks_until_start, snapshot: p.snapshot_block });
  }
  if (p.state === "Active") {
    return t("gov.prop.timing.active", { blocks: p.blocks_until_end, deadline: p.deadline_block });
  }
  if (p.state === "Queued" && p.eta) {
    const left = p.eta - p.now;
    return left > 0
      ? t("gov.prop.timing.queuedWait", { left: duration(left), eta: dateTime(p.eta) })
      : t("gov.prop.timing.queuedReady");
  }
  return t("gov.prop.timing.snapshot", { snapshot: p.snapshot_block });
}

function ProposalTiming({ p }: { p: Proposal }) {
  const { t } = useLanguage();
  const text = useTimingText(p);
  return (
    <div className="mt-0.5 text-xs text-[var(--muted)]">
      {t("gov.prop.proposedBy", { who: p.proposer_name ?? shortAddr(p.proposer), timing: text })}
    </div>
  );
}

export function ProposalList({
  canVote,
  isAdmin,
  onAdvance,
  refreshKey,
  onChanged,
}: {
  canVote: boolean;
  isAdmin: boolean;
  onAdvance?: (blocks: number, seconds?: number) => Promise<void>;
  refreshKey: number;
  onChanged: () => void;
}) {
  const { notify, fail, refreshUsdc } = useShell();
  const { t } = useLanguage();
  const list = useData(() => governanceApi.proposals(), fail, refreshKey);
  const { busy, run } = useBusy();
  const [open, setOpen] = useState<number | null>(null);
  const [reason, setReason] = useState<Record<number, string>>({});

  const act = (key: string, fn: () => Promise<Proposal>, ok: (p: Proposal) => string) =>
    run(key, async () => {
      try {
        const p = await fn();
        notify(ok(p), "ok");
        await list.reload();
        onChanged();
      } catch (err) {
        notify(friendlyError(err), "err");
        await list.reload().catch(() => {});
        onChanged();
      }
    });

  const rows = list.data;
  return (
    <Card
      title={t("gov.prop.listTitle")}
      flush
      actions={
        <button className="btn btn-ghost btn-sm" onClick={() => void list.reload()}>
          {t("ops.common.reload")}
        </button>
      }
    >
      {!rows ? (
        <Empty>{t("ops.common.loading")}</Empty>
      ) : rows.length === 0 ? (
        <Empty>{t("gov.prop.listEmpty")}</Empty>
      ) : (
        <ul className="divide-y divide-[var(--line)]">
          {rows.map((p) => {
            const voteKey = (s: string) => `vote-${p.id}-${s}`;
            const canCast = canVote && p.state === "Active" && !p.my_has_voted && big(p.my_votes) > BigInt(0);
            const readyAt = p.eta ? p.eta - p.now : null;
            return (
              <li key={p.id} className="px-5 py-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="mono text-xs text-[var(--muted)]">
                        {p.symbol} · #{p.id}
                      </span>
                      <Badge tone={stateTone(p.state)}>{t(`gov.prop.state.${p.state}`, p.state)}</Badge>
                    </div>
                    <h3 className="mt-1 text-[15px] font-semibold text-[var(--ink)]">{p.title}</h3>
                    <ProposalTiming p={p} />
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {p.state === "Succeeded" && (
                      <button
                        className="btn btn-sm"
                        disabled={!!busy}
                        onClick={() =>
                          void act(
                            `queue-${p.id}`,
                            () => governanceApi.queue(p.id),
                            () => t("gov.prop.queuedOk"),
                          )
                        }
                      >
                        {busy === `queue-${p.id}` ? t("gov.prop.queuing") : t("gov.prop.queueBtn")}
                      </button>
                    )}
                    {p.state === "Queued" && (
                      <button
                        className="btn btn-sm"
                        disabled={!!busy || (readyAt != null && readyAt > 0)}
                        title={readyAt != null && readyAt > 0 ? t("gov.prop.timeLeft", { left: duration(readyAt) }) : undefined}
                        onClick={() =>
                          void act(
                            `exec-${p.id}`,
                            () => governanceApi.execute(p.id),
                            () => t("gov.prop.executedOk"),
                          ).then(refreshUsdc)
                        }
                      >
                        {busy === `exec-${p.id}` ? t("gov.prop.executing") : t("gov.prop.executeBtn")}
                      </button>
                    )}
                    {p.state === "Queued" && readyAt != null && readyAt > 0 && onAdvance && (
                      <button
                        className="btn btn-ghost btn-sm"
                        disabled={!!busy}
                        onClick={() => void run("advance", () => onAdvance(1, readyAt + 1).then(() => list.reload()))}
                      >
                        {t("gov.prop.demoSkipWait", { left: duration(readyAt) })}
                      </button>
                    )}
                    {p.state === "Active" && onAdvance && (
                      <button
                        className="btn btn-ghost btn-sm"
                        disabled={!!busy}
                        onClick={() => void run("advance", () => onAdvance(p.blocks_until_end).then(() => list.reload()))}
                      >
                        {t("gov.prop.demoEndVoting")}
                      </button>
                    )}
                    {p.state === "Pending" && onAdvance && (
                      <button
                        className="btn btn-ghost btn-sm"
                        disabled={!!busy}
                        onClick={() => void run("advance", () => onAdvance(p.blocks_until_start).then(() => list.reload()))}
                      >
                        {t("gov.prop.demoOpenVoting")}
                      </button>
                    )}
                    <button
                      className="btn btn-ghost btn-sm"
                      aria-expanded={open === p.id}
                      onClick={() => setOpen(open === p.id ? null : p.id)}
                    >
                      {open === p.id ? t("gov.prop.collapse") : t("gov.prop.details")}
                    </button>
                  </div>
                </div>

                {p.missing_valuation_guard && (
                  <p className="mt-2 rounded-md bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)]">
                    {t("gov.prop.missingValGuard")}
                  </p>
                )}
                {(p.state === "Queued" || p.state === "Succeeded") && p.sale_appraisal && p.sale_appraisal.ok === false && (
                  <div className="mt-2">
                    <SaleAppraisalNotice appraisal={p.sale_appraisal} assetId={p.asset_id} compact />
                  </div>
                )}
                <ol className="mt-2 list-decimal space-y-0.5 pl-5 text-sm text-[var(--ink)]">
                  {p.actions.map((a, i) => (
                    <li key={i}>
                      <ActionLine a={a} />
                    </li>
                  ))}
                </ol>

                <div className="mt-3 max-w-xl">
                  <Tally p={p} />
                </div>

                {canVote && p.state === "Active" && (
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    {p.my_has_voted ? (
                      <span className="text-xs text-[var(--muted)]">{t("gov.prop.alreadyVoted")}</span>
                    ) : big(p.my_votes) === BigInt(0) ? (
                      <span className="text-xs text-[var(--muted)]">
                        {t("gov.prop.noVotesAtSnap", { snapshot: p.snapshot_block })}
                      </span>
                    ) : (
                      <div className="grid w-full max-w-xl gap-2">
                        <span className="text-xs text-[var(--muted)]">
                          {t("gov.prop.yourVotes", { votes: tokens(p.my_votes, p.symbol) })}
                        </span>
                        <input
                          className="input h-8 py-1 text-sm"
                          placeholder={t("gov.prop.reasonPh")}
                          aria-label={t("gov.prop.reasonAria")}
                          value={reason[p.id] ?? ""}
                          onChange={(e) => setReason({ ...reason, [p.id]: e.target.value })}
                        />
                        <div className="flex flex-wrap gap-2">
                          {(["for", "against", "abstain"] as const).map((s) => (
                            <button
                              key={s}
                              className={
                                s === "for" ? "btn btn-sm" : s === "against" ? "btn btn-danger btn-sm" : "btn btn-ghost btn-sm"
                              }
                              disabled={!canCast || !!busy}
                              onClick={() =>
                                void act(
                                  voteKey(s),
                                  () => governanceApi.vote(p.id, s, reason[p.id] ?? ""),
                                  () => t("gov.prop.votedOk"),
                                )
                              }
                            >
                              {busy === voteKey(s)
                                ? t("gov.prop.sending")
                                : s === "for"
                                  ? t("gov.prop.voteFor")
                                  : s === "against"
                                    ? t("gov.prop.voteAgainst")
                                    : t("gov.prop.voteAbstainBtn")}
                            </button>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {open === p.id && <ProposalDetail id={p.id} isAdmin={isAdmin} />}
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}

function ProposalDetail({ id, isAdmin }: { id: number; isAdmin: boolean }) {
  const { fail } = useShell();
  const { t } = useLanguage();
  const d = useData(() => governanceApi.proposal(id), fail).data;
  if (!d) return <div className="mt-3 text-xs text-[var(--muted)]">{t("ops.common.loading")}</div>;
  return (
    <div className="mt-3 space-y-3 rounded-lg border border-[var(--line)] bg-[var(--bg)]/60 p-4 text-sm">
      {d.body && <p className="whitespace-pre-wrap text-[var(--ink)]">{d.body}</p>}
      <div className="text-xs text-[var(--muted)] tabular-nums">
        {t("gov.prop.detail.votableSupply")}:{" "}
        <strong className="text-[var(--ink)]">{tokens(d.votable_supply_at_snapshot, d.symbol)}</strong>
      </div>
      {(d.votes ?? []).length === 0 ? (
        <div className="text-xs text-[var(--muted)]">{t("gov.prop.detail.noVotes")}</div>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>{t("gov.prop.detail.colVoter")}</th>
              <th>{t("gov.prop.detail.colChoice")}</th>
              <th className="text-right">{t("gov.prop.detail.colWeight")}</th>
              <th>{t("gov.prop.detail.colReason")}</th>
            </tr>
          </thead>
          <tbody>
            {(d.votes ?? []).map((v) => (
              <tr key={v.tx_hash + v.voter}>
                <td>
                  <Who name={v.voter_name ?? "—"} address={v.voter} />
                </td>
                <td>
                  <Badge tone={v.support === 1 ? "ok" : v.support === 0 ? "bad" : "plain"}>
                    {v.support === 1
                      ? t("gov.prop.voteFor")
                      : v.support === 0
                        ? t("gov.prop.voteAgainst")
                        : t("gov.prop.voteAbstain")}
                  </Badge>
                </td>
                <td className="text-right tabular-nums">{v.weight_display}</td>
                <td className="text-xs text-[var(--muted)]">{v.reason || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <details className="text-xs text-[var(--muted)]">
        <summary className="cursor-pointer">{t("ops.techDetails")}</summary>
        <dl className="mt-2 grid gap-x-6 gap-y-1 sm:grid-cols-2">
          <div>
            <dt className="inline">{t("gov.prop.detail.propRef")}: </dt>
            <dd className="mono inline break-all">{d.proposal_id.slice(0, 18)}…</dd>
          </div>
          <div>
            <dt className="inline">{t("gov.prop.detail.votingContract")}: </dt>
            <dd className="mono inline">{shortAddr(d.governor)}</dd>
          </div>
          <div>
            <dt className="inline">{t("gov.prop.detail.treasuryContract")}: </dt>
            <dd className="mono inline">{shortAddr(d.timelock)}</dd>
          </div>
          {d.create_tx && (
            <div>
              <dt className="inline">{t("gov.prop.detail.createTx")}: </dt>
              <dd className="mono inline">{shortAddr(d.create_tx)}</dd>
            </div>
          )}
          {d.execute_tx && (
            <div>
              <dt className="inline">{t("gov.prop.detail.executeTx")}: </dt>
              <dd className="mono inline">{shortAddr(d.execute_tx)}</dd>
            </div>
          )}
        </dl>
      </details>
      {isAdmin && d.state === "Queued" && (
        <p className="text-xs text-[var(--muted)]">{t("gov.prop.detail.adminVetoHint")}</p>
      )}
    </div>
  );
}

type Draft =
  | { type: "treasury_payout"; who: string; address: string; amount: string }
  | { type: "set_status"; status: PropertyStatus; note: string }
  | {
      type: "set_manager";
      who: string;
      address: string;
      name: string;
      note: string;
    }
  | { type: "record_decision"; document_hash: string; note: string };

const emptyDraft = (type: Draft["type"]): Draft =>
  type === "treasury_payout"
    ? { type, who: "", address: "", amount: "" }
    : type === "set_status"
      ? { type, status: "UnderRenovation", note: "" }
      : type === "set_manager"
        ? { type, who: "", address: "", name: "", note: "" }
        : { type, document_hash: "", note: "" };

function toInput(d: Draft): GovActionInput {
  if (d.type === "treasury_payout")
    return d.who === "other"
      ? {
          type: d.type,
          recipient: d.address.trim(),
          amount: toRaw(d.amount, USDC_DECIMALS),
        }
      : {
          type: d.type,
          recipient_user_id: Number(d.who),
          amount: toRaw(d.amount, USDC_DECIMALS),
        };
  if (d.type === "set_status") return { type: d.type, status: d.status, note: d.note };
  if (d.type === "set_manager")
    return d.who === "other"
      ? { type: d.type, manager: d.address.trim(), name: d.name, note: d.note }
      : {
          type: d.type,
          manager_user_id: Number(d.who),
          name: d.name,
          note: d.note,
        };
  return { type: d.type, document_hash: d.document_hash.trim(), note: d.note };
}

function WhoPicker({
  value,
  address,
  accounts,
  onChange,
}: {
  value: string;
  address: string;
  accounts: LabUser[];
  onChange: (who: string, address: string) => void;
}) {
  const { t } = useLanguage();
  return (
    <div className="grid gap-2">
      <select
        className="input"
        required
        aria-label={t("gov.prop.new.recipientAria")}
        value={value}
        onChange={(e) => onChange(e.target.value, address)}
      >
        <option value="" disabled>
          {t("gov.prop.new.pickRecipient")}
        </option>
        {accounts.map((u) => (
          <option key={u.id} value={u.id}>
            {u.display_name} · {shortAddr(u.address)}
          </option>
        ))}
        <option value="other">{t("gov.prop.new.otherAddr")}</option>
      </select>
      {value === "other" && (
        <input
          className="input mono"
          required
          aria-label={t("gov.prop.new.otherAddrAria")}
          placeholder="0x…"
          value={address}
          onChange={(e) => onChange(value, e.target.value)}
        />
      )}
    </div>
  );
}

export function NewProposal({
  assets,
  accounts,
  threshold,
  onCreated,
}: {
  assets: GovAsset[];
  accounts: LabUser[];
  threshold: string;
  onCreated: () => void;
}) {
  const { notify } = useShell();
  const { t } = useLanguage();
  const { busy, run } = useBusy();
  const enabled = useMemo(() => assets.filter((a) => a.enabled), [assets]);
  const [assetId, setAssetId] = useState("");
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [drafts, setDrafts] = useState<Draft[]>([emptyDraft("treasury_payout"), emptyDraft("set_status")]);
  const asset = enabled.find((a) => String(a.asset_id) === assetId);

  const set = (i: number, d: Draft) => setDrafts(drafts.map((x, j) => (j === i ? d : x)));
  const submit = (e: FormEvent) => {
    e.preventDefault();
    void run("propose", async () => {
      try {
        const p = await governanceApi.propose({
          asset_id: Number(assetId),
          title: title.trim(),
          body: body.trim(),
          actions: drafts.map(toInput),
        });
        notify(t("gov.prop.new.createdOk", { id: p.id, blocks: p.blocks_until_start }), "ok");
        setTitle("");
        setBody("");
        onCreated();
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });
  };

  if (enabled.length === 0)
    return (
      <Card title={t("gov.prop.new.title")}>
        <p className="text-sm text-[var(--muted)]">{t("gov.prop.new.noAssets")}</p>
      </Card>
    );

  return (
    <Card title={t("gov.prop.new.title")}>
      <form className="grid gap-3" onSubmit={submit}>
        <Field label={t("gov.prop.new.asset")}>
          <select className="input" required value={assetId} onChange={(e) => setAssetId(e.target.value)}>
            <option value="" disabled>
              {t("gov.prop.new.pickAsset")}
            </option>
            {enabled.map((a) => (
              <option key={a.asset_id} value={a.asset_id}>
                {a.symbol} · {a.title}
              </option>
            ))}
          </select>
        </Field>
        {asset && (
          <p className="-mt-1 text-xs text-[var(--muted)]">
            {t("gov.prop.new.summary", {
              treasury: usdc(asset.treasury_musdc),
              votes: tokens(asset.my_votes, asset.symbol),
              threshold: tokens(threshold, asset.symbol),
            })}
          </p>
        )}
        <Field label={t("gov.prop.new.titleField")}>
          <input
            className="input"
            required
            minLength={4}
            maxLength={160}
            placeholder={t("gov.prop.new.titlePh")}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
        </Field>
        <Field label={t("gov.prop.new.bodyField")}>
          <textarea className="input min-h-[72px]" maxLength={4000} value={body} onChange={(e) => setBody(e.target.value)} />
        </Field>

        <div className="space-y-3">
          {drafts.map((d, i) => (
            <fieldset key={i} className="space-y-2 rounded-lg border border-[var(--line)] p-3">
              <div className="flex items-center justify-between gap-2">
                <legend className="text-xs font-semibold text-[var(--ink)]">
                  {t("gov.prop.new.actionLegend", { index: i + 1 })}
                </legend>
                {drafts.length > 1 && (
                  <button
                    type="button"
                    className="text-xs text-[var(--danger)] underline-offset-2 hover:underline"
                    onClick={() => setDrafts(drafts.filter((_, j) => j !== i))}
                  >
                    {t("gov.prop.new.removeAction")}
                  </button>
                )}
              </div>
              <select
                className="input"
                aria-label={t("gov.prop.new.actionTypeAria", { index: i + 1 })}
                value={d.type}
                onChange={(e) => set(i, emptyDraft(e.target.value as Draft["type"]))}
              >
                <option value="treasury_payout">{t("gov.prop.new.optPayout")}</option>
                <option value="set_status">{t("gov.prop.new.optStatus")}</option>
                <option value="set_manager">{t("gov.prop.new.optManager")}</option>
                <option value="record_decision">{t("gov.prop.new.optDecision")}</option>
              </select>
              {d.type === "treasury_payout" && (
                <>
                  <WhoPicker
                    value={d.who}
                    address={d.address}
                    accounts={accounts}
                    onChange={(who, address) => set(i, { ...d, who, address })}
                  />
                  <input
                    className="input"
                    required
                    inputMode="decimal"
                    aria-label={t("gov.prop.new.amountAria")}
                    placeholder={t("gov.prop.new.amountPh")}
                    value={d.amount}
                    onChange={(e) => set(i, { ...d, amount: e.target.value })}
                  />
                </>
              )}
              {d.type === "set_status" && (
                <>
                  <select
                    className="input"
                    aria-label={t("gov.prop.new.newStatusAria")}
                    value={d.status}
                    onChange={(e) => set(i, { ...d, status: e.target.value as PropertyStatus })}
                  >
                    {PROPERTY_STATUSES.map((st) => (
                      <option key={st} value={st}>
                        {t(`gov.prop.status.${st}`, st)}
                      </option>
                    ))}
                  </select>
                  <input
                    className="input"
                    aria-label={t("gov.prop.new.notePh")}
                    placeholder={t("gov.prop.new.notePh")}
                    value={d.note}
                    onChange={(e) => set(i, { ...d, note: e.target.value })}
                  />
                </>
              )}
              {d.type === "set_manager" && (
                <>
                  <WhoPicker
                    value={d.who}
                    address={d.address}
                    accounts={accounts}
                    onChange={(who, address) => set(i, { ...d, who, address })}
                  />
                  <input
                    className="input"
                    required
                    aria-label={t("gov.prop.new.managerNamePh")}
                    placeholder={t("gov.prop.new.managerNamePh")}
                    value={d.name}
                    onChange={(e) => set(i, { ...d, name: e.target.value })}
                  />
                </>
              )}
              {d.type === "record_decision" && (
                <>
                  <input
                    className="input mono"
                    required
                    aria-label={t("gov.prop.new.docHashAria")}
                    placeholder={t("gov.prop.new.docHashPh")}
                    value={d.document_hash}
                    onChange={(e) => set(i, { ...d, document_hash: e.target.value })}
                  />
                  <input
                    className="input"
                    aria-label={t("gov.prop.new.notePh")}
                    placeholder={t("gov.prop.new.notePh")}
                    value={d.note}
                    onChange={(e) => set(i, { ...d, note: e.target.value })}
                  />
                </>
              )}
            </fieldset>
          ))}
          {drafts.length < 5 && (
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => setDrafts([...drafts, emptyDraft("record_decision")])}
            >
              {t("gov.prop.new.addAction")}
            </button>
          )}
        </div>
        <button className="btn" type="submit" disabled={!!busy || !assetId}>
          {busy === "propose" ? t("gov.prop.sending") : t("gov.prop.new.submit")}
        </button>
        <p className="text-xs text-[var(--muted)]">{t("gov.prop.new.footHint")}</p>
      </form>
    </Card>
  );
}
