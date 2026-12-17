"use client";

import { FormEvent, useState } from "react";
import { useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field } from "@/components/ui";
import { useLanguage } from "@/context/LanguageContext";
import {
  governanceApi,
  type GovAsset,
  type GovOverview,
  type LabUser,
  type MultisigAction,
  type MultisigTx,
  type Proposal,
} from "@/lib/api";
import { dateTime, duration, friendlyError, shortAddr } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

type Ready = Extract<GovOverview, { available: true }>;

const ALL_ACTIONS: MultisigAction[] = [
  "pause",
  "unpause",
  "grant_role",
  "revoke_role",
  "emergency_revoke",
  "set_governance_config",
  "cancel_proposal",
  "suspend_appraiser",
  "add_appraiser",
  "remove_appraiser",
];

/** Fast path (runs as soon as 2-of-3 approve) vs slow path (scheduled with waiting period). */
const FAST: MultisigAction[] = ["pause", "emergency_revoke", "cancel_proposal", "suspend_appraiser"];

const KNOWN_SIGNERS = new Set(["admin", "board1", "board2"]);

function Handover({ ov, onDone }: { ov: Ready; onDone: () => void }) {
  const { notify } = useShell();
  const { t } = useLanguage();
  const { busy, run } = useBusy();
  const [sure, setSure] = useState(false);
  const h = ov.handover;
  if (!h) return null;
  const go = () =>
    run("handover", async () => {
      try {
        const res = await governanceApi.handover();
        notify(t("gov.ms.handover.ok", { count: res.transactions.length }), "ok");
        onDone();
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });
  return (
    <Card title={t("gov.ms.handover.title")} flush>
      <div className="space-y-2 px-5 pt-4 text-sm text-[var(--ink)]">
        {h.done ? (
          <p>
            <Badge tone="ok">{t("gov.ms.handover.doneBadge")}</Badge>{" "}
            {t("gov.ms.handover.doneDesc", {
              threshold: ov.multisig.threshold,
              total: ov.multisig.owners.length,
              delay: duration(ov.admin_timelock.delay_seconds),
            })}
          </p>
        ) : (
          <p className="text-[var(--muted)]">{t("gov.ms.handover.pendingDesc")}</p>
        )}
      </div>
      <details className="px-5 py-3 text-xs text-[var(--muted)]" open={!h.done}>
        <summary className="cursor-pointer">
          {h.done ? t("gov.ms.handover.showAll", { count: h.contracts.length }) : t("ops.techDetails")}
        </summary>
        <table className="table mt-3">
          <thead>
            <tr>
              <th>{t("gov.ms.handover.colModule")}</th>
              <th>{t("gov.ms.handover.colAdminWallet")}</th>
              <th>{t("gov.ms.handover.colBoard")}</th>
            </tr>
          </thead>
          <tbody>
            {h.contracts.map((c) => (
              <tr key={c.contract + c.address}>
                <td>
                  <div className="font-medium text-[var(--ink)]">{c.contract}</div>
                  <div className="mono text-xs text-[var(--muted)]">{shortAddr(c.address)}</div>
                </td>
                {c.error ? (
                  <td colSpan={2} className="text-xs text-[var(--danger)]">
                    {c.error}
                  </td>
                ) : (
                  <>
                    <td>
                      {c.admin_eoa ? (
                        <Badge tone="warn">{t("gov.ms.handover.stillHas")}</Badge>
                      ) : (
                        <span className="text-xs text-[var(--muted)]">{t("gov.ms.handover.none")}</span>
                      )}
                    </td>
                    <td>
                      {c.admin_timelock ? (
                        <Badge tone="ok">{t("gov.ms.handover.holds")}</Badge>
                      ) : (
                        <span className="text-xs text-[var(--muted)]">{t("gov.ms.handover.notYet")}</span>
                      )}
                    </td>
                  </>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </details>
      {!h.done && (
        <div className="flex flex-wrap items-center gap-3 border-t border-[var(--line)] px-5 py-3">
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} />
            {t("gov.ms.handover.confirmCheck")}
          </label>
          <button className="btn btn-danger btn-sm" disabled={!sure || !!busy} onClick={() => void go()}>
            {busy === "handover" ? t("gov.ms.handover.busy") : t("gov.ms.handover.submit")}
          </button>
        </div>
      )}
    </Card>
  );
}

function NewMultisigTx({
  assets,
  accounts,
  proposals,
  ov,
  onCreated,
}: {
  assets: GovAsset[];
  accounts: LabUser[];
  proposals: Proposal[];
  ov: Ready;
  onCreated: () => void;
}) {
  const { notify } = useShell();
  const { t } = useLanguage();
  const { busy, run } = useBusy();
  const [action, setAction] = useState<MultisigAction>("pause");
  const [assetId, setAssetId] = useState("");
  const [userId, setUserId] = useState("");
  const [role, setRole] = useState<"issuer" | "compliance">("issuer");
  const [proposalId, setProposalId] = useState("");
  const [cfg, setCfg] = useState({
    voting_period_blocks: String(ov.config.voting_period_blocks),
    quorum_percent: String(ov.config.quorum_percent),
    timelock_delay_seconds: String(ov.config.timelock_delay_seconds),
  });
  const [appraiser, setAppraiser] = useState("");
  const [licenseId, setLicenseId] = useState("");
  const [note, setNote] = useState("");
  const queued = proposals.filter((p) => p.state === "Queued");

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void run("submit", async () => {
      try {
        const body =
          action === "pause" || action === "unpause"
            ? { action, asset_id: Number(assetId), note }
            : action === "cancel_proposal"
              ? { action, proposal_row_id: Number(proposalId), note }
              : action === "set_governance_config"
                ? {
                    action,
                    voting_period_blocks: Number(cfg.voting_period_blocks),
                    quorum_percent: Number(cfg.quorum_percent),
                    timelock_delay_seconds: Number(cfg.timelock_delay_seconds),
                    note,
                  }
                : action === "add_appraiser" || action === "remove_appraiser" || action === "suspend_appraiser"
                  ? { action, appraiser: appraiser.trim(), license_id: licenseId.trim() || undefined, note }
                  : { action, user_id: Number(userId), role, note };
        const tx = await governanceApi.submitMultisig(body);
        notify(
          t("gov.ms.new.createdOk", {
            id: tx.tx_id,
            confirmations: tx.confirmations,
            threshold: tx.threshold,
          }),
          "ok",
        );
        setNote("");
        onCreated();
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });
  };

  return (
    <Card title={t("gov.ms.new.title")}>
      <form className="grid gap-3" onSubmit={submit}>
        <Field label={t("gov.ms.new.action")}>
          <select className="input" value={action} onChange={(e) => setAction(e.target.value as MultisigAction)}>
            {ALL_ACTIONS.map((a) => (
              <option key={a} value={a}>
                {t(`gov.ms.action.${a}`, a)}{" "}
                {FAST.includes(a) ? t("gov.ms.new.fastSuffix") : t("gov.ms.new.slowSuffix")}
              </option>
            ))}
          </select>
        </Field>
        {(action === "pause" || action === "unpause") && (
          <Field label={t("gov.ms.new.asset")}>
            <select className="input" required value={assetId} onChange={(e) => setAssetId(e.target.value)}>
              <option value="" disabled>
                {t("gov.ms.new.pickAsset")}
              </option>
              {assets.map((a) => (
                <option key={a.asset_id} value={a.asset_id}>
                  {a.symbol} · {a.title}
                </option>
              ))}
            </select>
          </Field>
        )}
        {(action === "grant_role" || action === "revoke_role" || action === "emergency_revoke") && (
          <>
            <Field label={t("gov.ms.new.account")}>
              <select className="input" required value={userId} onChange={(e) => setUserId(e.target.value)}>
                <option value="" disabled>
                  {t("gov.ms.new.pickAccount")}
                </option>
                {accounts.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.display_name} · {t(`role.${u.role_label}.short`, u.role_label)} · {shortAddr(u.address)}
                  </option>
                ))}
              </select>
            </Field>
            <Field label={t("gov.ms.new.role")}>
              <select className="input" value={role} onChange={(e) => setRole(e.target.value as "issuer" | "compliance")}>
                <option value="issuer">{t("gov.ms.new.roleIssuer")}</option>
                <option value="compliance">{t("gov.ms.new.roleCompliance")}</option>
              </select>
            </Field>
          </>
        )}
        {(action === "add_appraiser" || action === "remove_appraiser" || action === "suspend_appraiser") && (
          <div className="grid gap-3 sm:grid-cols-[2fr_1fr]">
            <Field label={t("gov.ms.new.appraiserWallet")}>
              <input
                className="input mono"
                required
                pattern="^0x[0-9a-fA-F]{40}$"
                placeholder="0x…"
                value={appraiser}
                onChange={(e) => setAppraiser(e.target.value)}
              />
            </Field>
            {action === "add_appraiser" && (
              <Field label={t("gov.ms.new.licenseId")}>
                <input className="input" required value={licenseId} onChange={(e) => setLicenseId(e.target.value)} />
              </Field>
            )}
          </div>
        )}
        {action === "cancel_proposal" && (
          <Field label={t("gov.ms.new.queuedProposal")}>
            <select className="input" required value={proposalId} onChange={(e) => setProposalId(e.target.value)}>
              <option value="" disabled>
                {queued.length ? t("gov.ms.new.pickProposal") : t("gov.ms.new.noQueuedProposal")}
              </option>
              {queued.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.symbol} #{p.id} · {p.title}
                </option>
              ))}
            </select>
          </Field>
        )}
        {action === "set_governance_config" && (
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label={t("gov.ms.new.votingBlocks")}>
              <input
                className="input"
                inputMode="numeric"
                value={cfg.voting_period_blocks}
                onChange={(e) => setCfg({ ...cfg, voting_period_blocks: e.target.value })}
              />
            </Field>
            <Field label={t("gov.ms.new.quorumPct")}>
              <input
                className="input"
                inputMode="numeric"
                value={cfg.quorum_percent}
                onChange={(e) => setCfg({ ...cfg, quorum_percent: e.target.value })}
              />
            </Field>
            <Field label={t("gov.ms.new.delaySeconds")}>
              <input
                className="input"
                inputMode="numeric"
                value={cfg.timelock_delay_seconds}
                onChange={(e) => setCfg({ ...cfg, timelock_delay_seconds: e.target.value })}
              />
            </Field>
          </div>
        )}
        <Field label={t("gov.ms.new.note")}>
          <input
            className="input"
            placeholder={t("gov.ms.new.notePh")}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </Field>
        <button className="btn" type="submit" disabled={!!busy}>
          {busy === "submit" ? t("gov.ms.new.submitting") : t("gov.ms.new.submit")}
        </button>
        <p className="text-xs text-[var(--muted)]">
          {t("gov.ms.new.hint", {
            threshold: ov.multisig.threshold,
            delay: duration(ov.admin_timelock.delay_seconds),
          })}
        </p>
      </form>
    </Card>
  );
}

function TxRow({
  tx,
  now,
  canSubmit,
  onChanged,
  onAdvance,
}: {
  tx: MultisigTx;
  now: number;
  canSubmit: boolean;
  onChanged: () => void;
  onAdvance?: (blocks: number, seconds?: number) => Promise<void>;
}) {
  const { notify } = useShell();
  const { t } = useLanguage();
  const { busy, run } = useBusy();
  const signerName = (label: string) => (KNOWN_SIGNERS.has(label) ? t(`gov.ms.signer.${label}`, label) : label);
  const act = (key: string, fn: () => Promise<MultisigTx>, ok: string) =>
    run(key, async () => {
      try {
        await fn();
        notify(ok, "ok");
        onChanged();
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });
  const enough = tx.confirmations >= tx.threshold;
  const tl = tx.timelock;
  const wait = tl?.state === "Waiting" && tl.ready_at ? tl.ready_at - now : 0;
  return (
    <li className="px-5 py-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="mono text-xs text-[var(--muted)]">#{tx.tx_id}</span>
            {tx.executed ? (
              tl && tl.state !== "Done" ? (
                <Badge tone="info">{tl.state === "Ready" ? t("gov.ms.tx.ready") : t("gov.ms.tx.waiting")}</Badge>
              ) : (
                <Badge tone="ok">{t("gov.ms.tx.executed")}</Badge>
              )
            ) : (
              <Badge tone={enough ? "info" : "warn"}>
                {t("gov.ms.tx.sigCount", { count: tx.confirmations, threshold: tx.threshold })}
              </Badge>
            )}
          </div>
          <div className="mt-1 text-sm font-medium text-[var(--ink)]">{tx.description}</div>
          <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs text-[var(--muted)]">
            {tx.signers.map((s) => (
              <span key={s.address} title={s.address}>
                {signerName(s.label)}:{" "}
                {s.confirmed ? (
                  <b className="text-[var(--ok)]">{t("gov.ms.tx.signed")}</b>
                ) : (
                  t("gov.ms.tx.unsigned")
                )}
              </span>
            ))}
            {tl?.state === "Waiting" && tl.ready_at && (
              <span>{t("gov.ms.tx.readyAt", { time: dateTime(tl.ready_at) })}</span>
            )}
          </div>
        </div>
        {canSubmit && (
          <div className="flex flex-wrap items-center gap-2">
            {!tx.executed &&
              tx.signers
                .filter((s) => !s.confirmed && KNOWN_SIGNERS.has(s.label))
                .map((s) => {
                  const name = signerName(s.label);
                  return (
                    <button
                      key={s.label}
                      className="btn btn-ghost btn-sm"
                      disabled={!!busy}
                      title={s.label === "admin" ? t("gov.ms.tx.signAdminTip") : t("gov.ms.tx.signBoardTip")}
                      onClick={() =>
                        void act(
                          `c-${s.label}`,
                          () => governanceApi.confirmMultisig(tx.id, s.label as "admin" | "board1" | "board2"),
                          t("gov.ms.tx.signedOk", { name }),
                        )
                      }
                    >
                      {busy === `c-${s.label}` ? t("gov.ms.tx.signing") : t("gov.ms.tx.signBtn", { name })}
                    </button>
                  );
                })}
            {!tx.executed && (
              <button
                className="btn btn-sm"
                disabled={!enough || !!busy}
                onClick={() =>
                  void act(
                    "exec",
                    () => governanceApi.executeMultisig(tx.id),
                    tl ? t("gov.ms.tx.scheduledOk") : t("gov.ms.tx.executedOk"),
                  )
                }
              >
                {busy === "exec"
                  ? t("gov.ms.tx.executing")
                  : tl
                    ? t("gov.ms.tx.execScheduleBtn")
                    : t("gov.ms.tx.execBtn")}
              </button>
            )}
            {tx.executed && tl && tl.state !== "Done" && (
              <>
                <button
                  className="btn btn-sm"
                  disabled={tl.state !== "Ready" || !!busy}
                  onClick={() => void act("tl", () => governanceApi.executeTimelock(tx.id), t("gov.ms.tx.executedOk"))}
                >
                  {busy === "tl" ? t("gov.ms.tx.executing") : t("gov.ms.tx.execQueuedBtn")}
                </button>
                {wait > 0 && onAdvance && (
                  <button
                    className="btn btn-ghost btn-sm"
                    disabled={!!busy}
                    onClick={() => void run("adv", () => onAdvance(1, wait + 1).then(onChanged))}
                  >
                    {t("gov.ms.tx.demoSkip", { left: duration(wait) })}
                  </button>
                )}
              </>
            )}
          </div>
        )}
      </div>
    </li>
  );
}

export function MultisigPanel({
  ov,
  assets,
  accounts,
  proposals,
  canSubmit,
  onAdvance,
  onChanged,
}: {
  ov: Ready;
  assets: GovAsset[];
  accounts: LabUser[];
  proposals: Proposal[];
  canSubmit: boolean;
  onAdvance?: (blocks: number, seconds?: number) => Promise<void>;
  onChanged: () => void;
}) {
  const { fail } = useShell();
  const { t } = useLanguage();
  const list = useData(() => governanceApi.multisigTxs(), fail);
  const refresh = () => {
    void list.reload();
    onChanged();
  };
  const pending = (list.data ?? []).filter((tx) => !tx.executed || (tx.timelock && tx.timelock.state !== "Done"));
  const done = (list.data ?? []).filter((tx) => !pending.includes(tx));
  const signerName = (label: string) => (KNOWN_SIGNERS.has(label) ? t(`gov.ms.signer.${label}`, label) : label);
  return (
    <div className="grid items-start gap-5 lg:grid-cols-3">
      <div className="space-y-5 lg:col-span-2">
        <Card
          title={t("gov.ms.pendingTitle", { threshold: ov.multisig.threshold, total: ov.multisig.owners.length })}
          flush
        >
          {!list.data ? (
            <Empty>{t("ops.common.loading")}</Empty>
          ) : pending.length === 0 ? (
            <Empty>{t("gov.ms.pendingEmpty")}</Empty>
          ) : (
            <ul className="divide-y divide-[var(--line)]">
              {pending.map((tx) => (
                <TxRow
                  key={tx.id}
                  tx={tx}
                  now={ov.now}
                  canSubmit={canSubmit}
                  onChanged={refresh}
                  onAdvance={canSubmit ? onAdvance : undefined}
                />
              ))}
            </ul>
          )}
        </Card>
        {done.length > 0 && (
          <Card title={t("gov.ms.doneTitle")} flush>
            <table className="table">
              <thead>
                <tr>
                  <th>{t("gov.ms.colId")}</th>
                  <th>{t("gov.ms.colDesc")}</th>
                  <th>{t("gov.ms.colSigs")}</th>
                  <th>{t("gov.ms.colProof")}</th>
                </tr>
              </thead>
              <tbody>
                {done.map((tx) => (
                  <tr key={tx.id}>
                    <td className="mono">{tx.tx_id}</td>
                    <td className="text-sm">{tx.description}</td>
                    <td className="tabular-nums">
                      {tx.confirmations}/{tx.threshold}
                    </td>
                    <td className="text-xs text-[var(--muted)]">
                      <details>
                        <summary className="cursor-pointer">{t("ops.techDetails")}</summary>
                        <div className="mono mt-1">{shortAddr(tx.timelock_execute_tx ?? tx.execute_tx)}</div>
                      </details>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        )}
        {canSubmit && <Handover ov={ov} onDone={refresh} />}
      </div>
      <div className="space-y-5">
        {canSubmit && <NewMultisigTx assets={assets} accounts={accounts} proposals={proposals} ov={ov} onCreated={refresh} />}
        <Card title={t("gov.ms.signersTitle")}>
          <ul className="space-y-2 text-sm">
            {ov.multisig.owners.map((o) => (
              <li key={o.address} className="flex items-center justify-between gap-2">
                <span>{signerName(o.label)}</span>
                <span className="mono text-xs text-[var(--muted)]" title={o.address}>
                  {shortAddr(o.address)}
                </span>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-xs text-[var(--muted)]">{t("gov.ms.demoNote")}</p>
        </Card>
      </div>
    </div>
  );
}
