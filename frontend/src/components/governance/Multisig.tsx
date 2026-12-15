"use client";

import { FormEvent, useState } from "react";
import { useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field } from "@/components/ui";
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

const ACTION_LABEL: Record<MultisigAction, string> = {
  pause: "Tạm dừng khẩn cấp token",
  unpause: "Gỡ tạm dừng token",
  grant_role: "Cấp vai trò",
  revoke_role: "Thu hồi vai trò",
  emergency_revoke: "Thu hồi khẩn cấp vai trò",
  set_governance_config: "Đổi cấu hình biểu quyết",
  cancel_proposal: "Phủ quyết đề xuất",
  suspend_appraiser: "Đình chỉ thẩm định viên",
  add_appraiser: "Cấp quyền thẩm định viên",
  remove_appraiser: "Gỡ quyền thẩm định viên",
};
/** Fast path (runs as soon as 2-of-3 sign) vs slow path (scheduled on AdminTimelock). */
const FAST: MultisigAction[] = ["pause", "emergency_revoke", "cancel_proposal", "suspend_appraiser"];

const SIGNER_NAME: Record<string, string> = {
  admin: "Admin",
  board1: "Thành viên HĐQT 1",
  board2: "Thành viên HĐQT 2",
};

function Handover({ ov, onDone }: { ov: Ready; onDone: () => void }) {
  const { notify } = useShell();
  const { busy, run } = useBusy();
  const [sure, setSure] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const h = ov.handover;
  if (!h) return null;
  const go = () =>
    run("handover", async () => {
      try {
        const res = await governanceApi.handover();
        notify(`Đã bàn giao: ${res.transactions.length} giao dịch; ví admin không còn DEFAULT_ADMIN_ROLE`, "ok");
        onDone();
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });
  return (
    <Card title="Bàn giao quyền admin" flush>
      <div className="space-y-2 px-5 pt-4 text-sm text-[var(--ink)]">
        {h.done ? (
          <p>
            <Badge tone="ok">Đã bàn giao</Badge> DEFAULT_ADMIN_ROLE của mọi hợp đồng nằm ở AdminTimelock (
            {duration(ov.admin_timelock.delay_seconds)}); chỉ multisig {ov.multisig.threshold}-of-{ov.multisig.owners.length} lên
            lịch được. Ví admin chỉ còn là một trong các chữ ký.
          </p>
        ) : (
          <p className="text-[var(--muted)]">
            Hiện ví admin (một khóa) vẫn giữ DEFAULT_ADMIN_ROLE. Bàn giao chuyển quyền này sang AdminTimelock, cấp GUARDIAN/PAUSER
            cho multisig, rồi ví admin tự từ bỏ. Không quay lại được, trừ khi chính multisig + timelock cấp lại.
          </p>
        )}
      </div>
      {h.done && !showAll ? (
        <div className="px-5 py-3">
          <button className="btn btn-ghost btn-sm" aria-expanded={false} onClick={() => setShowAll(true)}>
            Xem {h.contracts.length} hợp đồng đã bàn giao
          </button>
        </div>
      ) : (
        <table className="table mt-3">
          <thead>
            <tr>
              <th>Hợp đồng</th>
              <th>Ví admin</th>
              <th>AdminTimelock</th>
            </tr>
          </thead>
          <tbody>
            {h.contracts.map((c) => (
              <tr key={c.contract + c.address}>
                <td>
                  <div className="font-medium">{c.contract}</div>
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
                        <Badge tone="warn">còn quyền</Badge>
                      ) : (
                        <span className="text-xs text-[var(--muted)]">không</span>
                      )}
                    </td>
                    <td>
                      {c.admin_timelock ? (
                        <Badge tone="ok">giữ quyền</Badge>
                      ) : (
                        <span className="text-xs text-[var(--muted)]">chưa</span>
                      )}
                    </td>
                  </>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {!h.done && (
        <div className="flex flex-wrap items-center gap-3 border-t border-[var(--line)] px-5 py-3">
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} />
            Tôi hiểu bước này không hoàn tác được trên lab hiện tại
          </label>
          <button className="btn btn-danger btn-sm" disabled={!sure || !!busy} onClick={() => void go()}>
            {busy === "handover" ? "Đang bàn giao…" : "Bàn giao cho multisig + timelock"}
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
        notify(`Đã tạo giao dịch multisig #${tx.tx_id} (${tx.confirmations}/${tx.threshold} chữ ký)`, "ok");
        setNote("");
        onCreated();
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });
  };

  return (
    <Card title="Giao dịch multisig mới">
      <form className="grid gap-3" onSubmit={submit}>
        <Field label="Hành động">
          <select className="input" value={action} onChange={(e) => setAction(e.target.value as MultisigAction)}>
            {(Object.keys(ACTION_LABEL) as MultisigAction[]).map((a) => (
              <option key={a} value={a}>
                {ACTION_LABEL[a]} {FAST.includes(a) ? "· chạy ngay" : "· qua timelock"}
              </option>
            ))}
          </select>
        </Field>
        {(action === "pause" || action === "unpause") && (
          <Field label="Tài sản">
            <select className="input" required value={assetId} onChange={(e) => setAssetId(e.target.value)}>
              <option value="" disabled>
                Chọn tài sản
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
            <Field label="Tài khoản">
              <select className="input" required value={userId} onChange={(e) => setUserId(e.target.value)}>
                <option value="" disabled>
                  Chọn tài khoản
                </option>
                {accounts.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.display_name} · {u.role_label} · {shortAddr(u.address)}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Vai trò">
              <select className="input" value={role} onChange={(e) => setRole(e.target.value as "issuer" | "compliance")}>
                <option value="issuer">ISSUER_ROLE (phát hành)</option>
                <option value="compliance">COMPLIANCE_ROLE (KYC, đóng băng)</option>
              </select>
            </Field>
          </>
        )}
        {(action === "add_appraiser" || action === "remove_appraiser" || action === "suspend_appraiser") && (
          <div className="grid gap-3 sm:grid-cols-[2fr_1fr]">
            <Field label="Địa chỉ ví thẩm định viên">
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
              <Field label="Số giấy phép">
                <input className="input" required value={licenseId} onChange={(e) => setLicenseId(e.target.value)} />
              </Field>
            )}
          </div>
        )}
        {action === "cancel_proposal" && (
          <Field label="Đề xuất đang trong timelock">
            <select className="input" required value={proposalId} onChange={(e) => setProposalId(e.target.value)}>
              <option value="" disabled>
                {queued.length ? "Chọn đề xuất" : "Không có đề xuất nào đang chờ"}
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
            <Field label="Kỳ bỏ phiếu (khối)">
              <input
                className="input"
                inputMode="numeric"
                value={cfg.voting_period_blocks}
                onChange={(e) => setCfg({ ...cfg, voting_period_blocks: e.target.value })}
              />
            </Field>
            <Field label="Ngưỡng (%)">
              <input
                className="input"
                inputMode="numeric"
                value={cfg.quorum_percent}
                onChange={(e) => setCfg({ ...cfg, quorum_percent: e.target.value })}
              />
            </Field>
            <Field label="Khóa timelock (giây)">
              <input
                className="input"
                inputMode="numeric"
                value={cfg.timelock_delay_seconds}
                onChange={(e) => setCfg({ ...cfg, timelock_delay_seconds: e.target.value })}
              />
            </Field>
          </div>
        )}
        <Field label="Ghi chú cho người ký">
          <input
            className="input"
            placeholder="Nghi lộ khóa của ví phát hành"
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </Field>
        <button className="btn" type="submit" disabled={!!busy}>
          {busy === "submit" ? "Đang gửi…" : "Tạo và ký (Admin)"}
        </button>
        <p className="text-xs text-[var(--muted)]">
          Thu hồi nhanh, cấp chậm: tạm dừng, thu hồi khẩn cấp và phủ quyết chạy ngay khi đủ {ov.multisig.threshold} chữ ký; cấp
          vai trò, gỡ tạm dừng và đổi cấu hình phải chờ thêm {duration(ov.admin_timelock.delay_seconds)} trong AdminTimelock.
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
  const { busy, run } = useBusy();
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
                <Badge tone="info">{tl.state === "Ready" ? "Hết thời gian khóa" : "Trong timelock"}</Badge>
              ) : (
                <Badge tone="ok">Đã thực thi</Badge>
              )
            ) : (
              <Badge tone={enough ? "info" : "warn"}>
                {tx.confirmations}/{tx.threshold} chữ ký
              </Badge>
            )}
          </div>
          <div className="mt-1 text-sm font-medium text-[var(--ink)]">{tx.description}</div>
          <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs text-[var(--muted)]">
            {tx.signers.map((s) => (
              <span key={s.address} title={s.address}>
                {SIGNER_NAME[s.label] ?? s.label}: {s.confirmed ? <b className="text-[var(--ok)]">đã ký</b> : "chưa ký"}
              </span>
            ))}
            {tl?.state === "Waiting" && tl.ready_at && <span>· chạy được lúc {dateTime(tl.ready_at)}</span>}
          </div>
        </div>
        {canSubmit && (
          <div className="flex flex-wrap items-center gap-2">
            {!tx.executed &&
              tx.signers
                .filter((s) => !s.confirmed && s.label in SIGNER_NAME)
                .map((s) => (
                  <button
                    key={s.label}
                    className="btn btn-ghost btn-sm"
                    disabled={!!busy}
                    title={
                      s.label === "admin"
                        ? "Ký on-chain bằng ví admin"
                        : "Ký EIP-712 bằng khóa lab của thành viên; ví admin chuyển chữ ký lên chain"
                    }
                    onClick={() =>
                      void act(
                        `c-${s.label}`,
                        () => governanceApi.confirmMultisig(tx.id, s.label as "admin" | "board1" | "board2"),
                        `${SIGNER_NAME[s.label]} đã ký`,
                      )
                    }
                  >
                    {busy === `c-${s.label}` ? "Đang ký…" : `Ký: ${SIGNER_NAME[s.label]}`}
                  </button>
                ))}
            {!tx.executed && (
              <button
                className="btn btn-sm"
                disabled={!enough || !!busy}
                onClick={() =>
                  void act(
                    "exec",
                    () => governanceApi.executeMultisig(tx.id),
                    tl ? "Đã lên lịch trong AdminTimelock" : "Đã thực thi",
                  )
                }
              >
                {busy === "exec" ? "Đang thực thi…" : tl ? "Thực thi (lên lịch timelock)" : "Thực thi"}
              </button>
            )}
            {tx.executed && tl && tl.state !== "Done" && (
              <>
                <button
                  className="btn btn-sm"
                  disabled={tl.state !== "Ready" || !!busy}
                  onClick={() => void act("tl", () => governanceApi.executeTimelock(tx.id), "AdminTimelock đã thực thi")}
                >
                  {busy === "tl" ? "Đang thực thi…" : "Thực thi timelock"}
                </button>
                {wait > 0 && onAdvance && (
                  <button
                    className="btn btn-ghost btn-sm"
                    disabled={!!busy}
                    onClick={() => void run("adv", () => onAdvance(1, wait + 1).then(onChanged))}
                  >
                    Tua {duration(wait)} (lab)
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
  const list = useData(() => governanceApi.multisigTxs(), fail);
  const refresh = () => {
    void list.reload();
    onChanged();
  };
  const pending = (list.data ?? []).filter((t) => !t.executed || (t.timelock && t.timelock.state !== "Done"));
  const done = (list.data ?? []).filter((t) => !pending.includes(t));
  return (
    <div className="grid items-start gap-5 lg:grid-cols-3">
      <div className="space-y-5 lg:col-span-2">
        <Card title={`Chờ xử lý · multisig ${ov.multisig.threshold}-of-${ov.multisig.owners.length}`} flush>
          {!list.data ? (
            <Empty>Đang tải…</Empty>
          ) : pending.length === 0 ? (
            <Empty>Không có giao dịch nào chờ chữ ký hoặc chờ timelock.</Empty>
          ) : (
            <ul className="divide-y divide-[var(--line)]">
              {pending.map((t) => (
                <TxRow
                  key={t.id}
                  tx={t}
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
          <Card title="Đã xong" flush>
            <table className="table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Nội dung</th>
                  <th>Chữ ký</th>
                  <th>Tx</th>
                </tr>
              </thead>
              <tbody>
                {done.map((t) => (
                  <tr key={t.id}>
                    <td className="mono">{t.tx_id}</td>
                    <td className="text-sm">{t.description}</td>
                    <td className="tabular-nums">
                      {t.confirmations}/{t.threshold}
                    </td>
                    <td className="mono text-xs">{shortAddr(t.timelock_execute_tx ?? t.execute_tx)}</td>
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
        <Card title="Người ký">
          <ul className="space-y-2 text-sm">
            {ov.multisig.owners.map((o) => (
              <li key={o.address} className="flex items-center justify-between gap-2">
                <span>{SIGNER_NAME[o.label] ?? o.label}</span>
                <span className="mono text-xs text-[var(--muted)]" title={o.address}>
                  {shortAddr(o.address)}
                </span>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-xs text-[var(--muted)]">
            Lab: khóa của 2 thành viên HĐQT nằm ở backend để demo được trên một máy; thực tế mỗi người ký EIP-712 trên ví riêng
            (MetaMask, ví cứng) và chỉ gửi chữ ký.
          </p>
        </Card>
      </div>
    </div>
  );
}
