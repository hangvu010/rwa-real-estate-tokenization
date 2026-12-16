"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field, PageHeader, Stat, Who } from "@/components/ui";
import { useLanguage, type TranslateParams } from "@/context/LanguageContext";
import { api, type AssetRules } from "@/lib/api";
import { shortAddr, tokens } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

type TFn = (key: string, paramsOrFallback?: string | TranslateParams, fallback?: string) => string;

const UNIT_DEFS = [
  { value: 86400, key: "comp.rules.unit.day" },
  { value: 3600, key: "comp.rules.unit.hour" },
  { value: 60, key: "comp.rules.unit.minute" },
  { value: 1, key: "comp.rules.unit.second" },
] as const;

function splitLockup(seconds: number): { n: number; unit: number } {
  if (!seconds) return { n: 0, unit: 86400 };
  const unit = UNIT_DEFS.find((u) => seconds % u.value === 0)?.value ?? 1;
  return { n: seconds / unit, unit };
}

function formatDuration(seconds: number, t: TFn): string {
  if (!seconds) return t("comp.rules.noLockup");
  const parts: string[] = [];
  let left = seconds;
  for (const u of UNIT_DEFS) {
    const n = Math.floor(left / u.value);
    if (n > 0) parts.push(`${n} ${t(u.key)}`);
    left -= n * u.value;
    if (parts.length === 2) break;
  }
  return parts.join(" ");
}

function formatPct(bps: number, lang: string): string {
  return `${(bps / 100).toLocaleString(lang === "en" ? "en-US" : "vi-VN", { maximumFractionDigits: 2 })}%`;
}

function roleText(role: string, t: TFn): string {
  const known = ["admin", "compliance", "issuer", "investor", "appraiser", "property_manager", "auditor"];
  return known.includes(role) ? t(`admin.role.${role}`) : role;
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
  const { t, lang } = useLanguage();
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
        notify(t("comp.rules.savedNotify"));
      } catch (err) {
        fail(err);
      }
    });
  }

  const setForeign = (userId: number, name: string, foreign: boolean) =>
    run(`n-${userId}`, async () => {
      try {
        await api.setNationality(userId, foreign);
        notify(
          t("comp.rules.notifyNationality", {
            name,
            kind: foreign ? t("comp.rules.investorForeign") : t("comp.rules.investorVn"),
          }),
        );
        await Promise.all([wallets.reload(), load()]);
      } catch (err) {
        fail(err);
      }
    });

  const toggleForeignOnly = () => {
    if (!rules) return;
    const target = rules.asset_id;
    const nextVal = !rules.foreign_only;
    void run("foreignOnly", async () => {
      try {
        const next = await api.setForeignOnly(target, nextVal);
        setRules(next);
        notify(nextVal ? t("comp.rules.foreignOnly.notifyOn") : t("comp.rules.foreignOnly.notifyOff"));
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
        notify(nextVal ? t("comp.rules.escrow.notifyOn") : t("comp.rules.escrow.notifyOff"));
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
        title={t("comp.rules.title")}
        actions={
          <select
            className="input w-72"
            value={assetId ?? ""}
            onChange={(e) => setAssetId(Number(e.target.value))}
            aria-label={t("comp.rules.assetAria")}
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
          <Empty>{t("comp.rules.noToken")}</Empty>
        </Card>
      ) : !rules ? (
        <Card>
          <Empty>{t("admin.loading")}</Empty>
        </Card>
      ) : (
        <>
          <div className="mb-5 grid gap-3 sm:grid-cols-3">
            <div>
              <Stat
                label={t("comp.rules.stat.foreign")}
                value={formatPct(rules.foreign_share_bps, lang)}
                hint={t("comp.rules.stat.foreignHint", {
                  cap: formatPct(rules.foreign_cap_bps, lang),
                  held: tokens(rules.foreign_held),
                  limit: tokens(rules.foreign_cap, asset?.symbol),
                })}
              />
              <Meter value={rules.foreign_share_bps} max={rules.foreign_cap_bps} />
            </div>
            <div>
              <Stat
                label={t("comp.rules.stat.holders")}
                value={`${rules.holder_count} / ${rules.max_holders || "∞"}`}
                hint={
                  rules.max_holders
                    ? t("comp.rules.stat.slotsLeft", { n: Math.max(rules.max_holders - rules.holder_count, 0) })
                    : t("comp.rules.stat.unlimited")
                }
              />
              <Meter value={rules.holder_count} max={rules.max_holders || Number.MAX_SAFE_INTEGER} />
            </div>
            <Stat
              label={t("comp.rules.stat.lockup")}
              value={formatDuration(rules.lockup_seconds, t)}
              hint={t("comp.rules.stat.supplyHint", {
                supply: tokens(rules.total_supply, asset?.symbol),
              })}
            />
          </div>

          <div className="grid items-start gap-5 lg:grid-cols-5">
            <Card className="lg:col-span-2" title={t("comp.rules.settingsTitle")}>
              <form
                key={`${rules.asset_id}-${rules.foreign_cap_bps}-${rules.max_holders}-${rules.lockup_seconds}`}
                className="grid gap-3"
                onSubmit={onSave}
              >
                <Field label={t("comp.rules.field.foreignCap")}>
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
                <Field label={t("comp.rules.field.maxHolders")}>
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
                  <Field label={t("comp.rules.field.lockup")}>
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
                  <Field label={t("comp.rules.field.unit")}>
                    <select className="input" name="lock_unit" defaultValue={lock.unit}>
                      {UNIT_DEFS.map((u) => (
                        <option key={u.value} value={u.value}>
                          {t(u.key)}
                        </option>
                      ))}
                    </select>
                  </Field>
                </div>
                <button className="btn" type="submit" disabled={busy === "save"}>
                  {busy === "save" ? t("admin.saving") : t("comp.rules.saveBtn")}
                </button>
                <p className="text-xs leading-relaxed text-[var(--muted)]">{t("comp.rules.lawNote")}</p>

                <div className="mt-2 space-y-3 border-t border-[var(--line)] pt-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <div className="text-xs font-medium text-[var(--ink)]">
                        {t("comp.rules.foreignOnly.title")}
                      </div>
                      <div className="text-xs text-[var(--muted)]">
                        {rules.foreign_only ? (
                          <Badge tone="info">{t("comp.rules.foreignOnly.on")}</Badge>
                        ) : rules.foreign_cap_bps < 10000 ? (
                          t("comp.rules.foreignOnly.needCap")
                        ) : (
                          t("comp.rules.foreignOnly.off")
                        )}
                      </div>
                    </div>
                    <button
                      className="btn btn-ghost btn-sm"
                      type="button"
                      disabled={busy === "foreignOnly" || (!rules.foreign_only && rules.foreign_cap_bps < 10000)}
                      onClick={toggleForeignOnly}
                    >
                      {busy === "foreignOnly"
                        ? t("admin.saving")
                        : rules.foreign_only
                          ? t("comp.rules.foreignOnly.disable")
                          : t("comp.rules.foreignOnly.enable")}
                    </button>
                  </div>

                  {rules.trusted_escrow && (
                    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--line)] pt-3">
                      <div className="min-w-0">
                        <div className="text-xs font-medium text-[var(--ink)]">
                          {t("comp.rules.escrow.title")}
                        </div>
                        <div className="mono text-xs text-[var(--muted)]" title={rules.trusted_escrow.address}>
                          {shortAddr(rules.trusted_escrow.address)} ·{" "}
                          {rules.trusted_escrow.allowed ? (
                            <Badge tone="ok">{t("comp.rules.escrow.allowed")}</Badge>
                          ) : (
                            <Badge tone="warn">{t("comp.rules.escrow.denied")}</Badge>
                          )}
                        </div>
                      </div>
                      <button
                        className="btn btn-ghost btn-sm"
                        type="button"
                        disabled={busy === "escrow"}
                        onClick={toggleTrustedEscrow}
                      >
                        {busy === "escrow"
                          ? t("admin.saving")
                          : rules.trusted_escrow.allowed
                            ? t("comp.rules.escrow.revoke")
                            : t("comp.rules.escrow.allow")}
                      </button>
                    </div>
                  )}
                </div>
              </form>
            </Card>

            <Card className="lg:col-span-3" title={t("comp.rules.nationalityTitle")} flush>
              {!wallets.data ? (
                <Empty>{t("admin.loading")}</Empty>
              ) : (
                <table className="table">
                  <thead>
                    <tr>
                      <th>{t("comp.rules.col.wallet")}</th>
                      <th>{t("comp.rules.col.role")}</th>
                      <th>{t("comp.rules.col.kyc")}</th>
                      <th className="text-right">{t("comp.rules.col.nationality")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {people.map((w) => (
                      <tr key={w.id}>
                        <td>
                          <Who name={w.display_name} address={w.address} />
                        </td>
                        <td>{roleText(w.role_label, t)}</td>
                        <td>
                          {w.verified ? (
                            <Badge tone="ok">{t("comp.rules.verified")}</Badge>
                          ) : (
                            <Badge>{t("comp.rules.unverified")}</Badge>
                          )}
                        </td>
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
                                {f ? t("comp.rules.foreign") : t("comp.rules.vn")}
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
