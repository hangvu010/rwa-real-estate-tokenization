"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field, PageHeader, Stat, Who } from "@/components/ui";
import { api, type AssetRules } from "@/lib/api";
import { ROLE_LABEL, duration, pct, shortAddr, tokens } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

const UNITS: { value: number; label: string }[] = [
  { value: 86400, label: "ngày" },
  { value: 3600, label: "giờ" },
  { value: 60, label: "phút" },
  { value: 1, label: "giây" },
];

function splitLockup(seconds: number): { n: number; unit: number } {
  if (!seconds) return { n: 0, unit: 86400 };
  const unit = UNITS.find((u) => seconds % u.value === 0)?.value ?? 1;
  return { n: seconds / unit, unit };
}

function Meter({ value, max }: { value: number; max: number }) {
  const ratio = max <= 0 ? (value > 0 ? 1 : 0) : Math.min(value / max, 1);
  const over = max <= 0 ? value > 0 : value > max;
  return (
    <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-[#E4E8ED]">
      <div
        className="h-full rounded-full"
        style={{ width: `${ratio * 100}%`, background: over ? "var(--danger)" : "var(--accent)" }}
      />
    </div>
  );
}

function RulesPage() {
  const { notify, fail } = useShell();
  const assets = useData(async () => (await api.listAssets()).filter((a) => a.token_address), fail);
  const wallets = useData(api.labWallets, fail);
  const [assetId, setAssetId] = useState<number | null>(null);
  const [rules, setRules] = useState<AssetRules | null>(null);
  const { busy, run } = useBusy();

  useEffect(() => {
    const first = assets.data?.[0]?.id;
    if (first != null) setAssetId((cur) => cur ?? first);
  }, [assets.data]);

  const load = useCallback(async () => {
    if (assetId == null) return;
    setRules(await api.rules(assetId));
  }, [assetId]);

  useEffect(() => {
    if (assetId == null) return;
    let live = true;
    setRules(null);
    api
      .rules(assetId)
      .then((r) => live && setRules(r))
      .catch(fail);
    return () => {
      live = false;
    };
  }, [assetId, fail]);

  function onSave(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!rules) return;
    const target = rules.asset_id;
    const fd = new FormData(e.currentTarget);
    const cap = Number(String(fd.get("cap") || "0").replace(",", "."));
    const maxHolders = Number(fd.get("max_holders") || 0);
    const lockN = Number(String(fd.get("lock_n") || "0").replace(",", "."));
    const unit = Number(fd.get("lock_unit") || 1);
    void run("save", async () => {
      try {
        const next = await api.setRules(target, {
          foreign_cap_bps: Math.round(cap * 100),
          max_holders: Math.round(maxHolders),
          lockup_seconds: Math.round(lockN * unit),
        });
        setRules(next);
        notify("Đã lưu luật tuân thủ");
      } catch (err) {
        fail(err);
      }
    });
  }

  const setForeign = (userId: number, name: string, foreign: boolean) =>
    run(`n-${userId}`, async () => {
      try {
        await api.setNationality(userId, foreign);
        notify(`${name}: ${foreign ? "nhà đầu tư nước ngoài" : "nhà đầu tư trong nước"}`);
        await Promise.all([wallets.reload(), load()]);
      } catch (err) {
        fail(err);
      }
    });

  const toggleForeignOnly = () => {
    if (!rules) return;
    const target = rules.asset_id;
    const nextVal = !rules.foreign_only;
    void run("nq05", async () => {
      try {
        const next = await api.setForeignOnly(target, nextVal);
        setRules(next);
        notify(nextVal ? "Đã bật chế độ NQ05 (chỉ nhà đầu tư nước ngoài)" : "Đã tắt chế độ NQ05");
      } catch (err) {
        fail(err);
      }
    });
  };

  const toggleTrustedEscrow = () => {
    if (!rules?.trusted_escrow) return;
    const target = rules.asset_id;
    const { address, allowed } = rules.trusted_escrow;
    const nextVal = !allowed;
    void run("escrow", async () => {
      try {
        const next = await api.setTrustedEscrow(target, address, nextVal);
        setRules(next);
        notify(nextVal ? "Đã bật ví ký quỹ tin cậy (Trusted Escrow)" : "Đã tắt ví ký quỹ tin cậy");
      } catch (err) {
        fail(err);
      }
    });
  };

  const asset = assets.data?.find((a) => a.id === (rules?.asset_id ?? assetId));
  const lock = splitLockup(rules?.lockup_seconds ?? 0);
  const people = (wallets.data ?? []).filter((w) => w.role_label === "investor" || w.role_label === "issuer");

  return (
    <>
      <PageHeader
        title="Luật tuân thủ"
        actions={
          <select
            className="input w-72"
            value={assetId ?? ""}
            onChange={(e) => setAssetId(Number(e.target.value))}
            aria-label="Tài sản"
          >
            {(assets.data ?? []).map((a) => (
              <option key={a.id} value={a.id}>
                {a.title} ({a.symbol})
              </option>
            ))}
          </select>
        }
      />

      {assets.data && assets.data.length === 0 ? (
        <Card>
          <Empty>Chưa có token</Empty>
        </Card>
      ) : !rules ? (
        <Card>
          <Empty>Đang tải…</Empty>
        </Card>
      ) : (
        <>
          <div className="mb-5 grid gap-3 sm:grid-cols-3">
            <div>
              <Stat
                label="Sở hữu nước ngoài"
                value={pct(rules.foreign_share_bps)}
                hint={`Trần ${pct(rules.foreign_cap_bps)} · ${tokens(rules.foreign_held)} / ${tokens(rules.foreign_cap, asset?.symbol)}`}
              />
              <Meter value={rules.foreign_share_bps} max={rules.foreign_cap_bps} />
            </div>
            <div>
              <Stat
                label="Người nắm giữ"
                value={`${rules.holder_count} / ${rules.max_holders || "∞"}`}
                hint={rules.max_holders ? `Còn ${Math.max(rules.max_holders - rules.holder_count, 0)} chỗ` : "Không giới hạn"}
              />
              <Meter value={rules.holder_count} max={rules.max_holders || Number.MAX_SAFE_INTEGER} />
            </div>
            <Stat
              label="Khóa sau mua sơ cấp"
              value={duration(rules.lockup_seconds)}
              hint={`Tổng cung còn lưu hành ${tokens(rules.total_supply, asset?.symbol)}`}
            />
          </div>

          <div className="grid items-start gap-5 lg:grid-cols-5">
            <Card className="lg:col-span-2" title="Thiết lập">
              <form
                key={`${rules.asset_id}-${rules.foreign_cap_bps}-${rules.max_holders}-${rules.lockup_seconds}`}
                className="grid gap-3"
                onSubmit={onSave}
              >
                <Field label="Trần sở hữu nước ngoài (%)">
                  <input
                    className="input"
                    name="cap"
                    type="number"
                    min={0}
                    max={100}
                    step={0.01}
                    required
                    defaultValue={rules.foreign_cap_bps / 100}
                  />
                </Field>
                <Field label="Số người nắm giữ tối đa (0 = không giới hạn)">
                  <input
                    className="input"
                    name="max_holders"
                    type="number"
                    min={0}
                    step={1}
                    required
                    defaultValue={rules.max_holders}
                  />
                </Field>
                <div className="grid grid-cols-[1fr_7rem] gap-3">
                  <Field label="Khóa token mua sơ cấp">
                    <input
                      className="input"
                      name="lock_n"
                      type="number"
                      min={0}
                      step={1}
                      required
                      defaultValue={lock.n}
                    />
                  </Field>
                  <Field label="Đơn vị">
                    <select className="input" name="lock_unit" defaultValue={lock.unit}>
                      {UNITS.map((u) => (
                        <option key={u.value} value={u.value}>
                          {u.label}
                        </option>
                      ))}
                    </select>
                  </Field>
                </div>
                <button className="btn" type="submit" disabled={busy === "save"}>
                  {busy === "save" ? "Đang lưu…" : "Lưu luật"}
                </button>
                <p className="text-xs leading-relaxed text-[var(--muted)]">
                  Mô hình giản lược theo Luật Nhà ở 2023 (Điều 19): người nước ngoài sở hữu tối đa 30% số căn hộ của
                  một tòa chung cư. Hợp đồng token tự chặn mọi giao dịch vi phạm.
                </p>

                <div className="mt-2 space-y-3 border-t border-[var(--line)] pt-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <div className="text-xs font-medium text-[var(--ink)]">
                        Chế độ NQ05 (chỉ nhà đầu tư nước ngoài)
                      </div>
                      <div className="text-xs text-[var(--muted)]">
                        {rules.foreign_only ? (
                          <Badge tone="info">Đang bật</Badge>
                        ) : rules.foreign_cap_bps < 10000 ? (
                          "Cần nâng trần sở hữu nước ngoài lên 100% trước khi bật"
                        ) : (
                          "Đang tắt (giao dịch thông thường)"
                        )}
                      </div>
                    </div>
                    <button
                      className="btn btn-ghost btn-sm"
                      type="button"
                      disabled={busy === "nq05" || (!rules.foreign_only && rules.foreign_cap_bps < 10000)}
                      onClick={toggleForeignOnly}
                    >
                      {busy === "nq05" ? "Đang lưu…" : rules.foreign_only ? "Tắt NQ05" : "Bật NQ05"}
                    </button>
                  </div>

                  {rules.trusted_escrow && (
                    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--line)] pt-3">
                      <div className="min-w-0">
                        <div className="text-xs font-medium text-[var(--ink)]">
                          Ví ký quỹ tin cậy (Trusted Escrow)
                        </div>
                        <div className="mono text-xs text-[var(--muted)]" title={rules.trusted_escrow.address}>
                          {shortAddr(rules.trusted_escrow.address)} ·{" "}
                          {rules.trusted_escrow.allowed ? <Badge tone="ok">Được miễn kiểm tra NQ05 khi nhận token</Badge> : <Badge tone="warn">Chưa cấp miễn trừ NQ05</Badge>}
                        </div>
                      </div>
                      <button
                        className="btn btn-ghost btn-sm"
                        type="button"
                        disabled={busy === "escrow"}
                        onClick={toggleTrustedEscrow}
                      >
                        {busy === "escrow" ? "Đang lưu…" : rules.trusted_escrow.allowed ? "Thu hồi" : "Cho phép"}
                      </button>
                    </div>
                  )}
                </div>
              </form>
            </Card>

            <Card className="lg:col-span-3" title="Quốc tịch nhà đầu tư" flush>
              {!wallets.data ? (
                <Empty>Đang tải…</Empty>
              ) : (
                <table className="table">
                  <thead>
                    <tr>
                      <th>Ví</th>
                      <th>Vai trò</th>
                      <th>KYC</th>
                      <th className="text-right">Quốc tịch</th>
                    </tr>
                  </thead>
                  <tbody>
                    {people.map((w) => (
                      <tr key={w.id}>
                        <td>
                          <Who name={w.display_name} address={w.address} />
                        </td>
                        <td>{ROLE_LABEL[w.role_label] ?? w.role_label}</td>
                        <td>{w.verified ? <Badge tone="ok">Đã whitelist</Badge> : <Badge>Chưa</Badge>}</td>
                        <td className="text-right">
                          <div className="inline-flex overflow-hidden rounded-md border border-[var(--line)] text-xs font-medium">
                            {[false, true].map((f) => (
                              <button
                                key={String(f)}
                                type="button"
                                disabled={busy === `n-${w.id}` || w.foreign === f}
                                onClick={() => void setForeign(w.id, w.display_name, f)}
                                className={`px-2.5 py-1 ${
                                  w.foreign === f
                                    ? "bg-[var(--accent-soft)] text-[var(--accent)]"
                                    : "text-[var(--muted)] hover:text-[var(--ink)]"
                                }`}
                              >
                                {f ? "Nước ngoài" : "Việt Nam"}
                              </button>
                            ))}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>
          </div>
        </>
      )}
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["compliance"]}>
      <RulesPage />
    </AppShell>
  );
}
