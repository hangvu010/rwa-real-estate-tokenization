"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field, PageHeader, Stat, Who } from "@/components/ui";
import { api, type AssetRules } from "@/lib/api";
import { ROLE_LABEL, duration, pct, tokens } from "@/lib/format";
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
    <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-[#eceeea]">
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
        notify("Đã lưu quy định đầu tư");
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

  const asset = assets.data?.find((a) => a.id === (rules?.asset_id ?? assetId));
  const lock = splitLockup(rules?.lockup_seconds ?? 0);
  const people = (wallets.data ?? []).filter((w) => w.role_label === "investor" || w.role_label === "issuer");

  return (
    <>
      <PageHeader
        title="Quy định đầu tư"
        actions={
          <select
            className="input w-72"
            value={assetId ?? ""}
            onChange={(e) => setAssetId(Number(e.target.value))}
            aria-label="Bất động sản"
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
          <Empty>Chưa có bất động sản nào được phát hành</Empty>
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
                label="Tỷ lệ sở hữu nước ngoài"
                value={pct(rules.foreign_share_bps)}
                hint={`Hạn mức ${pct(rules.foreign_cap_bps)} · ${tokens(rules.foreign_held)} / ${tokens(rules.foreign_cap, asset?.symbol)}`}
              />
              <Meter value={rules.foreign_share_bps} max={rules.foreign_cap_bps} />
            </div>
            <div>
              <Stat
                label="Số nhà đầu tư nắm giữ"
                value={`${rules.holder_count} / ${rules.max_holders || "∞"}`}
                hint={rules.max_holders ? `Còn trống: ${Math.max(rules.max_holders - rules.holder_count, 0)} suất` : "Không giới hạn"}
              />
              <Meter value={rules.holder_count} max={rules.max_holders || Number.MAX_SAFE_INTEGER} />
            </div>
            <Stat
              label="Thời gian hạn chế chuyển nhượng"
              value={duration(rules.lockup_seconds)}
              hint={`Tổng cổ phần ${tokens(rules.total_supply, asset?.symbol)}`}
            />
          </div>

          <div className="grid items-start gap-5 lg:grid-cols-5">
            <Card className="lg:col-span-2" title="Thiết lập quy định">
              <form
                key={`${rules.asset_id}-${rules.foreign_cap_bps}-${rules.max_holders}-${rules.lockup_seconds}`}
                className="grid gap-3"
                onSubmit={onSave}
              >
                <Field label="Hạn mức sở hữu nước ngoài (%)">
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
                <Field label="Số nhà đầu tư tối đa (0 = không giới hạn)">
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
                  <Field label="Hạn chế chuyển nhượng sau mua đợt đầu">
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
                  {busy === "save" ? "Đang lưu…" : "Lưu quy định"}
                </button>
                <p className="text-xs leading-relaxed text-[var(--muted)]">
                  Tham chiếu theo Luật Nhà ở 2023 (Điều 19): nhà đầu tư nước ngoài sở hữu tối đa 30%. Hệ thống tự động
                  từ chối mọi giao dịch vượt quá quy định đã thiết lập.
                </p>
              </form>
            </Card>

            <Card className="lg:col-span-3" title="Quốc tịch nhà đầu tư" flush>
              {!wallets.data ? (
                <Empty>Đang tải…</Empty>
              ) : (
                <table className="table">
                  <thead>
                    <tr>
                      <th>Tài khoản</th>
                      <th>Vai trò</th>
                      <th>Xác minh danh tính</th>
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
                        <td>{w.verified ? <Badge tone="ok">Đã xác minh</Badge> : <Badge>Chưa xác minh</Badge>}</td>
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
