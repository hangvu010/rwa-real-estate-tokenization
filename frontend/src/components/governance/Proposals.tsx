"use client";

import { FormEvent, useMemo, useState } from "react";
import { useShell } from "@/components/AppShell";
import { SaleAppraisalNotice } from "@/components/governance/SaleAppraisalNotice";
import { Badge, Card, Empty, Field, Who } from "@/components/ui";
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

export const STATE_LABEL: Record<ProposalState, string> = {
  Pending: "Chờ snapshot",
  Active: "Đang bỏ phiếu",
  Canceled: "Đã hủy",
  Defeated: "Không thông qua",
  Succeeded: "Đã thông qua",
  Queued: "Trong timelock",
  Expired: "Hết hạn",
  Executed: "Đã thực thi",
};

export function stateTone(s: ProposalState) {
  if (s === "Executed" || s === "Succeeded") return "ok" as const;
  if (s === "Active" || s === "Queued") return "info" as const;
  if (s === "Defeated" || s === "Canceled" || s === "Expired") return "bad" as const;
  return "warn" as const;
}

export const STATUS_OPTIONS: { value: PropertyStatus; label: string }[] = [
  { value: "Active", label: "Đang khai thác" },
  { value: "ForSale", label: "Rao bán" },
  { value: "UnderRenovation", label: "Đang sửa chữa" },
  { value: "Sold", label: "Đã bán" },
];

const big = (x: string | null | undefined) => BigInt(x || "0");
const share = (part: bigint, whole: bigint) => (whole === BigInt(0) ? 0 : Number((part * BigInt(10000)) / whole) / 100);

/** For / against / abstain against the votable supply at the snapshot, with the quorum line. */
function Tally({ p }: { p: Proposal }) {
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
        aria-label={`Tán thành ${share(f, total)}%, phản đối ${share(a, total)}%, trắng ${share(ab, total)}%, ngưỡng ${q}%`}
      >
        <div className="h-full bg-[var(--ok)]" style={{ width: `${share(f, total)}%` }} />
        <div className="h-full bg-[var(--danger)]" style={{ width: `${share(a, total)}%` }} />
        <div className="h-full bg-[var(--bronze-light)]" style={{ width: `${share(ab, total)}%` }} />
        {q > 0 && <div className="absolute inset-y-0 w-px bg-[var(--ink)]" style={{ left: `${q}%` }} title={`Ngưỡng ${q}%`} />}
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-0.5 text-xs text-[var(--muted)] tabular-nums">
        <span>
          <span className="font-medium text-[var(--ok)]">Tán thành</span> {tokens(p.for_votes)}
        </span>
        <span>
          <span className="font-medium text-[var(--danger)]">Phản đối</span> {tokens(p.against_votes)}
        </span>
        <span>Trắng {tokens(p.abstain_votes)}</span>
        <span>
          Ngưỡng {tokens(p.quorum)} {p.quorum_reached ? "· đã đạt" : "· chưa đạt"}
        </span>
      </div>
    </div>
  );
}

function ActionLine({ a }: { a: Proposal["actions"][number] }) {
  if (a.type === "require_fresh_appraisal")
    return (
      <>
        Kiểm tra on-chain: tài sản phải có <b>bản thẩm định còn hạn, không bị gắn cờ</b> trên ValuationOracle (tự thêm trước lệnh rao bán)
      </>
    );
  if (a.type === "treasury_payout")
    return (
      <>
        Chi <b className="tabular-nums">{a.amount_display ?? usdc(a.amount)}</b> từ quỹ cho{" "}
        {a.recipient_name ?? <span className="mono">{shortAddr(a.recipient)}</span>}
      </>
    );
  if (a.type === "set_status")
    return (
      <>
        Đổi trạng thái tài sản thành <b>{a.status_label ?? a.status}</b>
        {a.note ? ` · ${a.note}` : ""}
      </>
    );
  if (a.type === "set_manager")
    return (
      <>
        Đổi đơn vị quản lý thành <b>{a.name || a.manager_name || shortAddr(a.manager)}</b>
      </>
    );
  return (
    <>
      Ghi biên bản <span className="mono">{shortAddr(a.document_hash)}</span>
      {a.note ? ` · ${a.note}` : ""}
    </>
  );
}

function timing(p: Proposal) {
  if (p.state === "Pending") return `Mở bỏ phiếu sau ${p.blocks_until_start} khối (snapshot khối #${p.snapshot_block})`;
  if (p.state === "Active")
    return `Còn ${p.blocks_until_end} khối (đến khối #${p.deadline_block}) · snapshot #${p.snapshot_block}`;
  if (p.state === "Queued" && p.eta) {
    const left = p.eta - p.now;
    return left > 0 ? `Thực thi được sau ${duration(left)} (${dateTime(p.eta)})` : "Đã hết thời gian khóa, thực thi được";
  }
  return `Snapshot khối #${p.snapshot_block}`;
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
        // e.g. 409 duplicate vote: refresh so the list shows "Bạn đã bỏ phiếu" instead of the vote buttons.
        await list.reload().catch(() => {});
        onChanged();
      }
    });

  const rows = list.data;
  return (
    <Card
      title="Đề xuất"
      flush
      actions={
        <button className="btn btn-ghost btn-sm" onClick={() => void list.reload()}>
          Tải lại
        </button>
      }
    >
      {!rows ? (
        <Empty>Đang tải…</Empty>
      ) : rows.length === 0 ? (
        <Empty>Chưa có đề xuất nào. Người giữ token của tài sản đã bật biểu quyết có thể tạo đề xuất đầu tiên.</Empty>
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
                      <Badge tone={stateTone(p.state)}>{STATE_LABEL[p.state]}</Badge>
                    </div>
                    <h3 className="mt-1 text-[15px] font-semibold text-[var(--ink)]">{p.title}</h3>
                    <div className="mt-0.5 text-xs text-[var(--muted)]">
                      {p.proposer_name ?? shortAddr(p.proposer)} đề xuất · {timing(p)}
                    </div>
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
                            () => "Đã đưa vào timelock; chờ hết thời gian khóa rồi thực thi",
                          )
                        }
                      >
                        {busy === `queue-${p.id}` ? "Đang xếp hàng…" : "Đưa vào timelock"}
                      </button>
                    )}
                    {p.state === "Queued" && (
                      <button
                        className="btn btn-sm"
                        disabled={!!busy || (readyAt != null && readyAt > 0)}
                        title={readyAt != null && readyAt > 0 ? `Còn ${duration(readyAt)}` : undefined}
                        onClick={() =>
                          void act(
                            `exec-${p.id}`,
                            () => governanceApi.execute(p.id),
                            () => "Đã thực thi: lệnh trong đề xuất đã chạy on-chain",
                          ).then(refreshUsdc)
                        }
                      >
                        {busy === `exec-${p.id}` ? "Đang thực thi…" : "Thực thi"}
                      </button>
                    )}
                    {p.state === "Queued" && readyAt != null && readyAt > 0 && onAdvance && (
                      <button
                        className="btn btn-ghost btn-sm"
                        disabled={!!busy}
                        onClick={() => void run("advance", () => onAdvance(1, readyAt + 1).then(() => list.reload()))}
                      >
                        Tua {duration(readyAt)} (lab)
                      </button>
                    )}
                    {p.state === "Active" && onAdvance && (
                      <button
                        className="btn btn-ghost btn-sm"
                        disabled={!!busy}
                        onClick={() => void run("advance", () => onAdvance(p.blocks_until_end).then(() => list.reload()))}
                      >
                        Kết thúc kỳ bỏ phiếu (lab)
                      </button>
                    )}
                    {p.state === "Pending" && onAdvance && (
                      <button
                        className="btn btn-ghost btn-sm"
                        disabled={!!busy}
                        onClick={() => void run("advance", () => onAdvance(p.blocks_until_start).then(() => list.reload()))}
                      >
                        Mở bỏ phiếu (lab)
                      </button>
                    )}
                    <button
                      className="btn btn-ghost btn-sm"
                      aria-expanded={open === p.id}
                      onClick={() => setOpen(open === p.id ? null : p.id)}
                    >
                      {open === p.id ? "Thu gọn" : "Chi tiết"}
                    </button>
                  </div>
                </div>

                {p.missing_valuation_guard && (
                  <p className="mt-2 rounded-md bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)]">
                    Đề xuất rao bán này được tạo thẳng trên Governor, thiếu bước kiểm tra giá thẩm định on-chain. Hội đồng quản trị
                    nên phủ quyết bằng multisig (Phủ quyết đề xuất) khi nó đang chờ trong timelock.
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
                      <span className="text-xs text-[var(--muted)]">Bạn đã bỏ phiếu cho đề xuất này.</span>
                    ) : big(p.my_votes) === BigInt(0) ? (
                      <span className="text-xs text-[var(--muted)]">
                        Ví của bạn không giữ token tại khối snapshot #{p.snapshot_block}, nên không có phiếu.
                      </span>
                    ) : (
                      <div className="grid w-full max-w-xl gap-2">
                        <span className="text-xs text-[var(--muted)]">
                          Phiếu của bạn tại snapshot: {tokens(p.my_votes, p.symbol)}
                        </span>
                        <input
                          className="input h-8 py-1 text-sm"
                          placeholder="Lý do (tùy chọn)"
                          aria-label="Lý do bỏ phiếu"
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
                                  () => "Đã ghi phiếu on-chain",
                                )
                              }
                            >
                              {busy === voteKey(s)
                                ? "Đang gửi…"
                                : s === "for"
                                  ? "Tán thành"
                                  : s === "against"
                                    ? "Phản đối"
                                    : "Bỏ phiếu trắng"}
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
  const d = useData(() => governanceApi.proposal(id), fail).data;
  if (!d) return <div className="mt-3 text-xs text-[var(--muted)]">Đang tải…</div>;
  return (
    <div className="mt-3 space-y-3 rounded-lg border border-[var(--line)] bg-[var(--bg)]/60 p-4 text-sm">
      {d.body && <p className="whitespace-pre-wrap text-[var(--ink)]">{d.body}</p>}
      <dl className="grid gap-x-6 gap-y-1 text-xs sm:grid-cols-2">
        <div>
          <dt className="inline text-[var(--muted)]">Proposal ID </dt>
          <dd className="mono inline break-all">{d.proposal_id.slice(0, 18)}…</dd>
        </div>
        <div>
          <dt className="inline text-[var(--muted)]">Governor </dt>
          <dd className="mono inline">{shortAddr(d.governor)}</dd>
        </div>
        <div>
          <dt className="inline text-[var(--muted)]">Timelock (quỹ) </dt>
          <dd className="mono inline">{shortAddr(d.timelock)}</dd>
        </div>
        <div>
          <dt className="inline text-[var(--muted)]">Phiếu có thể bầu tại snapshot </dt>
          <dd className="inline tabular-nums">{tokens(d.votable_supply_at_snapshot, d.symbol)}</dd>
        </div>
        {d.create_tx && (
          <div>
            <dt className="inline text-[var(--muted)]">Tx tạo </dt>
            <dd className="mono inline">{shortAddr(d.create_tx)}</dd>
          </div>
        )}
        {d.execute_tx && (
          <div>
            <dt className="inline text-[var(--muted)]">Tx thực thi </dt>
            <dd className="mono inline">{shortAddr(d.execute_tx)}</dd>
          </div>
        )}
      </dl>
      {(d.votes ?? []).length === 0 ? (
        <div className="text-xs text-[var(--muted)]">Chưa có phiếu.</div>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Người bỏ phiếu</th>
              <th>Lựa chọn</th>
              <th className="text-right">Số phiếu</th>
              <th>Lý do</th>
            </tr>
          </thead>
          <tbody>
            {(d.votes ?? []).map((v) => (
              <tr key={v.tx_hash + v.voter}>
                <td>
                  <Who name={v.voter_name ?? "—"} address={v.voter} />
                </td>
                <td>
                  <Badge tone={v.support === 1 ? "ok" : v.support === 0 ? "bad" : "plain"}>{v.support_label}</Badge>
                </td>
                <td className="text-right tabular-nums">{v.weight_display}</td>
                <td className="text-xs text-[var(--muted)]">{v.reason || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {isAdmin && d.state === "Queued" && (
        <p className="text-xs text-[var(--muted)]">
          Admin không bỏ phiếu. Nếu đề xuất gây hại (ví dụ ai đó mua gom token khi mới bán ít), multisig có thể phủ quyết trong
          thời gian khóa: tab Multisig → «Phủ quyết đề xuất».
        </p>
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
  return (
    <div className="grid gap-2">
      <select className="input" required aria-label="Ví nhận" value={value} onChange={(e) => onChange(e.target.value, address)}>
        <option value="" disabled>
          Chọn ví nhận
        </option>
        {accounts.map((u) => (
          <option key={u.id} value={u.id}>
            {u.display_name} · {shortAddr(u.address)}
          </option>
        ))}
        <option value="other">Địa chỉ khác (nhà thầu…)</option>
      </select>
      {value === "other" && (
        <input
          className="input mono"
          required
          aria-label="Địa chỉ ví nhận"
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
        notify(`Đã tạo đề xuất #${p.id}; bỏ phiếu mở sau ${p.blocks_until_start} khối`, "ok");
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
      <Card title="Đề xuất mới">
        <p className="text-sm text-[var(--muted)]">
          Chưa có tài sản nào bật biểu quyết. Đơn vị phát hành bật ở bảng «Tài sản» bên cạnh.
        </p>
      </Card>
    );

  return (
    <Card title="Đề xuất mới">
      <form className="grid gap-3" onSubmit={submit}>
        <Field label="Tài sản">
          <select className="input" required value={assetId} onChange={(e) => setAssetId(e.target.value)}>
            <option value="" disabled>
              Chọn tài sản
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
            Quỹ {usdc(asset.treasury_musdc)} · phiếu của bạn hiện có {tokens(asset.my_votes, asset.symbol)} · cần tối thiểu{" "}
            {tokens(threshold, asset.symbol)} để đề xuất
          </p>
        )}
        <Field label="Tiêu đề">
          <input
            className="input"
            required
            minLength={4}
            maxLength={160}
            placeholder="Thay thang máy block A"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
        </Field>
        <Field label="Lý do, báo giá (tùy chọn)">
          <textarea className="input min-h-[72px]" maxLength={4000} value={body} onChange={(e) => setBody(e.target.value)} />
        </Field>

        <div className="space-y-3">
          {drafts.map((d, i) => (
            <fieldset key={i} className="space-y-2 rounded-lg border border-[var(--line)] p-3">
              <div className="flex items-center justify-between gap-2">
                <legend className="text-xs font-semibold text-[var(--ink)]">Lệnh {i + 1}</legend>
                {drafts.length > 1 && (
                  <button
                    type="button"
                    className="text-xs text-[var(--danger)] underline-offset-2 hover:underline"
                    onClick={() => setDrafts(drafts.filter((_, j) => j !== i))}
                  >
                    Bỏ lệnh
                  </button>
                )}
              </div>
              <select
                className="input"
                aria-label={`Loại lệnh ${i + 1}`}
                value={d.type}
                onChange={(e) => set(i, emptyDraft(e.target.value as Draft["type"]))}
              >
                <option value="treasury_payout">Chi tiền từ quỹ (mUSDC)</option>
                <option value="set_status">Đổi trạng thái tài sản</option>
                <option value="set_manager">Đổi đơn vị quản lý</option>
                <option value="record_decision">Ghi biên bản (hash tài liệu)</option>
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
                    aria-label="Số mUSDC chi"
                    placeholder="Số mUSDC, ví dụ 1500"
                    value={d.amount}
                    onChange={(e) => set(i, { ...d, amount: e.target.value })}
                  />
                </>
              )}
              {d.type === "set_status" && (
                <>
                  <select
                    className="input"
                    aria-label="Trạng thái mới"
                    value={d.status}
                    onChange={(e) => set(i, { ...d, status: e.target.value as PropertyStatus })}
                  >
                    {STATUS_OPTIONS.map((o) => (
                      <option key={o.value} value={o.value}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                  <input
                    className="input"
                    aria-label="Ghi chú"
                    placeholder="Ghi chú"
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
                    aria-label="Tên đơn vị quản lý"
                    placeholder="Tên đơn vị quản lý"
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
                    aria-label="SHA-256 của biên bản"
                    placeholder="SHA-256 của biên bản (64 ký tự hex)"
                    value={d.document_hash}
                    onChange={(e) => set(i, { ...d, document_hash: e.target.value })}
                  />
                  <input
                    className="input"
                    aria-label="Ghi chú"
                    placeholder="Ghi chú"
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
              Thêm lệnh
            </button>
          )}
        </div>
        <button className="btn" type="submit" disabled={!!busy || !assetId}>
          {busy === "propose" ? "Đang gửi…" : "Gửi đề xuất"}
        </button>
        <p className="text-xs text-[var(--muted)]">
          Mọi lệnh chạy cùng lúc, tất cả hoặc không, và chỉ sau khi thông qua và hết thời gian khóa của timelock.
        </p>
      </form>
    </Card>
  );
}
