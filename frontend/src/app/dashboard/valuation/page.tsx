"use client";

import Link from "next/link";
import { FormEvent, useEffect, useMemo, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Badge, Card, Empty, Field, PageHeader, Stat } from "@/components/ui";
import { Factors, ModelFacts, RangeBar, usdcWhole, vnd } from "@/components/valuation/parts";
import { useLanguage } from "@/context/LanguageContext";
import {
  valuationApi,
  type AiValuation,
  type AppraisalRow,
  type ModelCard,
  type OnchainValuation,
  type SignedAppraisal,
  type ValuationAsset,
  type ValuationInputs,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { USDC_DECIMALS, dateTime, duration, friendlyError, fromRaw, shortAddr, toRaw, usdc } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

type Tone = "plain" | "ok" | "bad" | "warn" | "info";

function valuationStateKey(on: OnchainValuation | null): { tone: Tone; key: string } {
  if (!on) return { tone: "plain", key: "ops.val.state.none" };
  if (on.flagged) return { tone: "bad", key: "ops.val.state.flagged" };
  if (!on.fresh) return { tone: "warn", key: "ops.val.state.expired" };
  return { tone: "ok", key: "ops.val.state.fresh" };
}

const STATUS_TONE: Record<string, Tone> = {
  draft: "plain",
  pending: "info",
  recorded: "ok",
  rejected: "bad",
  superseded: "plain",
};

function guessInputs(asset: ValuationAsset | undefined, last: AiValuation | null | undefined): ValuationInputs {
  if (last) return { ...last.inputs };
  const loc = (asset?.location ?? "").toLowerCase();
  const hanoi = /hà nội|ha noi|hn\b|cầu giấy|đống đa|ba đình|hoàn kiếm|tây hồ|thanh xuân/.test(loc);
  const q = /q\.?\s?(\d{1,2})\b|quận\s?(\d{1,2})/.exec(loc);
  return {
    property_type: ["house", "land", "apartment", "villa", "shophouse"].includes(asset?.subtype ?? "") ? asset!.subtype : "apartment",
    province: hanoi ? "Hà Nội" : "Hồ Chí Minh",
    district: hanoi ? "Cầu Giấy" : q ? `Quận ${q[1] ?? q[2]}` : "Quận 7",
    area_m2: asset?.area_m2 ?? 75,
    legal_status: "so_do_hong",
    location_kind: "khong_ro",
    bedrooms: 2,
  };
}

function AiPanel({
  card,
  asset,
  last,
  appraised,
  readOnly = false,
  onDone,
}: {
  card: ModelCard;
  asset: ValuationAsset;
  last: AiValuation | null;
  appraised: string | null;
  readOnly?: boolean;
  onDone: (v: AiValuation) => void;
}) {
  const { fail, notify } = useShell();
  const { t, lang } = useLanguage();
  const locale = lang === "en" ? "en-US" : "vi-VN";
  const { busy, run } = useBusy();
  const [form, setForm] = useState<ValuationInputs>(() => guessInputs(asset, last));
  const [result, setResult] = useState<AiValuation | null>(last);
  useEffect(() => {
    setForm(guessInputs(asset, last));
    setResult(last);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [asset.asset_id, last?.id]);
  const districts = card.options.districts[form.province] ?? [];
  const set = (k: keyof ValuationInputs, v: string) => setForm((f) => ({ ...f, [k]: v }));
  const numeric = (k: keyof ValuationInputs, label: string, hint: string) => (
    <Field label={label}>
      <input
        className="input"
        inputMode="decimal"
        placeholder={hint}
        value={(form[k] as string | number | null | undefined) ?? ""}
        onChange={(e) => set(k, e.target.value)}
      />
    </Field>
  );

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (readOnly) return;
    void run("estimate", async () => {
      try {
        const clean: ValuationInputs = { ...form };
        for (const k of ["floors", "bedrooms", "frontage_m", "road_width_m"] as const) if (clean[k] === "") clean[k] = null;
        const r = await valuationApi.estimate(clean, asset.asset_id);
        setResult(r);
        notify(t("ops.val.ai.notified", { vnd: vnd(r.estimate_vnd, lang), usdc: usdc(r.estimate_usdc) }));
        onDone(r);
      } catch (err) {
        fail(err);
      }
    });
  };

  return (
    <Card title={t("ops.val.ai.title")} actions={<span className="mono text-[var(--muted)]">{card.version}</span>}>
      <div className="grid gap-6 xl:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
        <form className="grid content-start gap-3" onSubmit={submit}>
          <fieldset disabled={readOnly} className="m-0 grid grid-cols-2 gap-3 border-0 p-0">
            <Field label={t("ops.val.ai.propertyType")}>
              <select className="input" value={form.property_type} onChange={(e) => set("property_type", e.target.value)}>
                {Object.entries(card.options.property_types).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </Field>
            <Field label={t("ops.val.ai.area")}>
              <input className="input" inputMode="decimal" required value={form.area_m2} onChange={(e) => set("area_m2", e.target.value)} />
            </Field>
            <Field label={t("ops.val.ai.province")}>
              <select
                className="input"
                value={form.province}
                onChange={(e) => setForm((f) => ({ ...f, province: e.target.value, district: card.options.districts[e.target.value]?.[0] ?? "" }))}
              >
                {Object.keys(card.options.districts).map((p) => (
                  <option key={p}>{p}</option>
                ))}
              </select>
            </Field>
            <Field label={t("ops.val.ai.district")}>
              <select className="input" value={form.district} onChange={(e) => set("district", e.target.value)}>
                {!districts.includes(form.district) && (
                  <option value={form.district}>{t("ops.val.ai.districtUnknown", { name: form.district })}</option>
                )}
                {districts.map((d) => (
                  <option key={d}>{d}</option>
                ))}
              </select>
            </Field>
            <Field label={t("ops.val.ai.legal")}>
              <select className="input" value={form.legal_status} onChange={(e) => set("legal_status", e.target.value)}>
                {Object.entries(card.options.legal_statuses).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </Field>
            <Field label={t("ops.val.ai.locationKind")}>
              <select className="input" value={form.location_kind} onChange={(e) => set("location_kind", e.target.value)}>
                {Object.entries(card.options.location_kinds).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </Field>
            {numeric("bedrooms", t("ops.val.ai.bedrooms"), t("ops.val.ai.optionalPh"))}
            {numeric("floors", t("ops.val.ai.floors"), t("ops.val.ai.optionalPh"))}
            {numeric("frontage_m", t("ops.val.ai.frontage"), t("ops.val.ai.optionalPh"))}
            {numeric("road_width_m", t("ops.val.ai.roadWidth"), t("ops.val.ai.optionalPh"))}
          </fieldset>
          {!readOnly ? (
            <button className="btn" type="submit" disabled={!!busy}>
              {busy === "estimate" ? t("ops.val.ai.running") : t("ops.val.ai.runBtn")}
            </button>
          ) : (
            <p className="text-xs text-[var(--muted)]">{t("ops.val.ai.readOnly")}</p>
          )}
          <p className="text-xs text-[var(--muted)]">{t("ops.val.ai.localHint")}</p>
        </form>

        <div className="min-w-0">
          {!result ? (
            <Empty>{t("ops.val.ai.empty")}</Empty>
          ) : (
            <div className="grid gap-5">
              <div>
                <div className="text-[13px] text-[var(--muted)]">{t("ops.val.ai.pointEst")}</div>
                <div className="mt-0.5 flex flex-wrap items-baseline gap-x-3">
                  <span className="text-2xl font-bold tabular-nums">{vnd(result.estimate_vnd, lang)}</span>
                  <span className="text-[var(--muted)] tabular-nums">≈ {usdcWhole(result.estimate_usdc, lang)}</span>
                </div>
                <div className="mt-1 text-xs text-[var(--muted)]">
                  {t("ops.val.ai.rangeMeta", {
                    low: vnd(result.low_vnd, lang),
                    high: vnd(result.high_vnd, lang),
                    rate: result.vnd_per_usdc.toLocaleString(locale),
                  })}
                  {result.created_at
                    ? t("ops.val.ai.runAt", { time: new Date(result.created_at).toLocaleString(locale) })
                    : ""}
                </div>
              </div>
              <RangeBar ai={result} appraised={appraised} />
              <Factors items={result.contributions} baselineVnd={result.baseline_vnd} />
            </div>
          )}
        </div>
      </div>
    </Card>
  );
}

function SignPanel({
  asset,
  ai,
  canLabSign,
  lab,
  registry,
  onDone,
}: {
  asset: ValuationAsset;
  ai: AiValuation | null;
  canLabSign: boolean;
  lab: { index: number; label: string; address: string }[];
  registry: Record<string, string>;
  onDone: () => void;
}) {
  const { fail, notify } = useShell();
  const { t, lang } = useLanguage();
  const { busy, run } = useBusy();
  const [who, setWho] = useState(0);
  const [value, setValue] = useState("");
  const [days, setDays] = useState("90");
  const [note, setNote] = useState("");
  const [wallet, setWallet] = useState("");
  const [prepared, setPrepared] = useState<SignedAppraisal | null>(null);
  const [sig, setSig] = useState("");
  useEffect(() => {
    setValue(ai ? fromRaw(ai.estimate_usdc, USDC_DECIMALS) : "");
    setPrepared(null);
  }, [ai]);

  if (!ai) {
    return (
      <Card title={t("ops.val.sign.title")}>
        <Empty>{t("ops.val.sign.needAi")}</Empty>
      </Card>
    );
  }

  const raw = () => toRaw(value, USDC_DECIMALS);
  const outside = (() => {
    try {
      const v = BigInt(raw());
      return v < BigInt(ai.low_usdc) || v > BigInt(ai.high_usdc);
    } catch {
      return false;
    }
  })();

  const labSign = (e: FormEvent) => {
    e.preventDefault();
    void run("lab", async () => {
      try {
        const r = await valuationApi.labSign({
          asset_id: asset.asset_id,
          ai_valuation_id: ai.id,
          appraiser_index: who,
          value_usdc: raw(),
          valid_days: Number(days),
          note,
        });
        notify(
          t("ops.val.sign.signedOk", {
            who: r.appraisal.appraiser_label ?? shortAddr(r.appraisal.appraiser),
            val: usdcWhole(r.appraisal.value_usdc, lang),
          }),
        );
        setNote("");
        onDone();
      } catch (err) {
        fail(err);
      }
    });
  };
  const prepare = () =>
    run("prepare", async () => {
      try {
        const r = await valuationApi.prepare({
          asset_id: asset.asset_id,
          ai_valuation_id: ai.id,
          appraiser: wallet.trim(),
          value_usdc: raw(),
          valid_days: Number(days),
          note,
        });
        setPrepared(r);
        setSig("");
      } catch (err) {
        fail(err);
      }
    });
  const browserWallet = () =>
    run("wallet", async () => {
      try {
        const eth = (window as unknown as { ethereum?: { request: (a: { method: string; params: unknown[] }) => Promise<string> } }).ethereum;
        if (!eth || !prepared) throw new Error(t("ops.val.sign.noBrowserWallet"));
        setSig(await eth.request({ method: "eth_signTypedData_v4", params: [prepared.appraisal.appraiser, JSON.stringify(prepared.typed_data)] }));
      } catch (err) {
        fail(err);
      }
    });
  const attach = () =>
    run("attach", async () => {
      try {
        if (!prepared) return;
        await valuationApi.attachSignature(prepared.appraisal.id, sig.trim());
        notify(t("ops.val.sign.attachedOk"));
        setPrepared(null);
        onDone();
      } catch (err) {
        fail(err);
      }
    });

  return (
    <Card title={t("ops.val.sign.title")}>
      <div className="grid gap-5 xl:grid-cols-2">
        <form className="grid content-start gap-3" onSubmit={labSign}>
          <div className="grid grid-cols-[3fr_2fr] gap-3">
            <Field label={t("ops.val.sign.value")}>
              <input className="input tabular-nums" inputMode="decimal" required value={value} onChange={(e) => setValue(e.target.value)} />
            </Field>
            <Field label={t("ops.val.sign.days")}>
              <input className="input" inputMode="numeric" required value={days} onChange={(e) => setDays(e.target.value)} />
            </Field>
          </div>
          {outside && (
            <p className="rounded-md bg-[var(--warn-soft)] px-3 py-2 text-xs text-[var(--warn)]">
              {t("ops.val.sign.outsideWarn", {
                low: usdcWhole(ai.low_usdc, lang),
                high: usdcWhole(ai.high_usdc, lang),
              })}
            </p>
          )}
          <Field label={t("ops.val.sign.note")}>
            <input className="input" placeholder={t("ops.val.sign.notePh")} value={note} onChange={(e) => setNote(e.target.value)} />
          </Field>
          {canLabSign ? (
            <>
              <Field label={t("ops.val.sign.demoKey")}>
                <select className="input" value={who} onChange={(e) => setWho(Number(e.target.value))}>
                  {lab.map((l) => (
                    <option key={l.index} value={l.index}>
                      {l.label} · {shortAddr(l.address)} · {registry[l.address] ?? "?"}
                    </option>
                  ))}
                </select>
              </Field>
              <button className="btn" type="submit" disabled={!!busy || !value}>
                {busy === "lab" ? t("ops.val.sign.busy") : t("ops.val.sign.submit")}
              </button>
              <p className="text-xs text-[var(--muted)]">{t("ops.val.sign.demoHint")}</p>
            </>
          ) : (
            <p className="text-xs text-[var(--muted)]">{t("ops.val.sign.noDemoKey")}</p>
          )}
        </form>

        <div className="grid content-start gap-3 border-t border-[var(--line)] pt-4 xl:border-t-0 xl:border-l xl:pt-0 xl:pl-5">
          <div className="text-[13px] font-semibold">{t("ops.val.sign.extTitle")}</div>
          <Field label={t("ops.val.sign.extWallet")}>
            <input className="input mono" placeholder="0x…" value={wallet} onChange={(e) => setWallet(e.target.value)} />
          </Field>
          <button className="btn btn-ghost" type="button" disabled={!!busy || !wallet || !value} onClick={() => void prepare()}>
            {busy === "prepare" ? t("ops.val.sign.preparing") : t("ops.val.sign.prepareBtn")}
          </button>
          {prepared && (
            <>
              <p className="text-xs text-[var(--muted)]">{t("ops.val.sign.extHint")}</p>
              <details className="text-xs">
                <summary className="cursor-pointer text-[var(--muted)]">
                  {t("ops.techDetails")} · {shortAddr(prepared.digest)}
                </summary>
                <pre className="mono mt-2 max-h-56 overflow-auto rounded-md bg-[var(--surface-muted)] p-3 whitespace-pre-wrap">
                  {JSON.stringify(prepared.typed_data, null, 2)}
                </pre>
              </details>
              <div className="flex gap-2">
                <button className="btn btn-ghost btn-sm" type="button" disabled={!!busy} onClick={() => void browserWallet()}>
                  {t("ops.val.sign.browserWalletBtn")}
                </button>
              </div>
              <Field label={t("ops.val.sign.sigField")}>
                <input className="input mono" placeholder="0x…" value={sig} onChange={(e) => setSig(e.target.value)} />
              </Field>
              <button className="btn" type="button" disabled={!!busy || !sig} onClick={() => void attach()}>
                {busy === "attach" ? t("ops.val.sign.attaching") : t("ops.val.sign.attachBtn")}
              </button>
            </>
          )}
        </div>
      </div>
    </Card>
  );
}

function PendingPanel({
  asset,
  rows,
  now,
  minAppraisers,
  readOnly = false,
  onDone,
}: {
  asset: ValuationAsset;
  rows: AppraisalRow[];
  now: number;
  minAppraisers: number;
  readOnly?: boolean;
  onDone: () => void;
}) {
  const { notify } = useShell();
  const { t, lang } = useLanguage();
  const { busy, run } = useBusy();
  const pending = rows.filter((r) => r.status === "pending");
  const [relayError, setRelayError] = useState<string | null>(null);
  const relay = () =>
    run("relay", async () => {
      setRelayError(null);
      try {
        const r = await valuationApi.relay(asset.asset_id);
        notify(
          r.onchain.flagged
            ? t("ops.val.pending.recordedFlagged", { val: usdcWhole(r.onchain.value_usdc, lang), count: r.appraisers })
            : t("ops.val.pending.recordedOk", { val: usdcWhole(r.onchain.value_usdc, lang), count: r.appraisers }),
          r.onchain.flagged ? "err" : "ok",
        );
        onDone();
      } catch (err) {
        const msg = friendlyError(err);
        const gas = /gas|insufficient funds|không đủ eth/i.test(err instanceof Error ? err.message : String(err));
        setRelayError(gas ? `${msg} — ${t("ops.val.pending.gasHint")}` : msg);
      }
    });
  return (
    <Card
      title={t("ops.val.pending.title")}
      actions={
        !readOnly ? (
          <button className="btn btn-sm" type="button" disabled={!!busy || pending.length === 0} onClick={() => void relay()}>
            {busy === "relay"
              ? t("ops.val.pending.submitting")
              : pending.length > 0
                ? t("ops.val.pending.submitBtn", { count: pending.length })
                : t("ops.val.pending.submitBtnEmpty")}
          </button>
        ) : undefined
      }
      flush
    >
      {relayError && (
        <p role="alert" className="mx-4 mt-3 rounded-md bg-[var(--danger-soft)] px-3 py-2 text-sm text-[var(--danger)]">
          {t("ops.val.pending.failed")}: {relayError}
        </p>
      )}
      {rows.length === 0 ? (
        <Empty>{t("ops.val.pending.empty")}</Empty>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>{t("ops.val.pending.colAppraiser")}</th>
              <th className="text-right">{t("ops.val.pending.colPrice")}</th>
              <th>{t("ops.val.pending.colVsAi")}</th>
              <th>{t("ops.val.pending.colValid")}</th>
              <th>{t("ops.val.pending.colStatus")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, 12).map((r) => {
              const tone = STATUS_TONE[r.status] ?? "plain";
              const left = r.valid_until - now;
              return (
                <tr key={r.id}>
                  <td>
                    <div className="font-medium">{r.appraiser_label ?? t("ops.val.pending.extWallet")}</div>
                    <div className="mono text-[var(--muted)]">{shortAddr(r.appraiser)}</div>
                  </td>
                  <td className="text-right tabular-nums">{usdcWhole(r.value_usdc, lang)}</td>
                  <td>
                    {r.outside_ai_range ? (
                      <Badge tone="warn">{t("ops.val.pending.outside")}</Badge>
                    ) : (
                      <span className="text-xs text-[var(--muted)]">{t("ops.val.pending.inside")}</span>
                    )}
                  </td>
                  <td className="text-xs tabular-nums">
                    {left > 0 ? t("ops.val.pending.left", { left: duration(left) }) : t("ops.val.pending.expired")}
                  </td>
                  <td>
                    <Badge tone={tone}>{t(`ops.val.status.${r.status}`, r.status)}</Badge>
                    {r.error && <div className="mt-1 max-w-[260px] text-xs text-[var(--danger)]">{r.error}</div>}
                    {r.report_cid && (
                      <details className="mt-1 text-xs text-[var(--muted)]">
                        <summary className="cursor-pointer">{t("ops.techDetails")}</summary>
                        <div className="mono break-all" title={r.report_cid}>
                          {t("ops.val.pending.reportId")}: {r.report_cid.slice(0, 14)}…
                        </div>
                      </details>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      <p className="border-t border-[var(--line)] px-5 py-3 text-xs text-[var(--muted)]">
        {t("ops.val.pending.footnote", { min: minAppraisers })}
      </p>
    </Card>
  );
}

function ValuationPage() {
  const { user } = useAuth();
  const { role, fail, notify } = useShell();
  const { t, lang } = useLanguage();
  const locale = lang === "en" ? "en-US" : "vi-VN";
  const card = useData(valuationApi.model, fail);
  const assets = useData(valuationApi.assets, fail);
  const reg = useData(() => valuationApi.appraisers().catch(() => ({ oracle: null, appraisers: [], lab: [] })), fail);
  const [selected, setSelected] = useState<number | null>(null);
  const detail = useData(() => (selected == null ? Promise.resolve(null) : valuationApi.asset(selected)), fail);
  const { busy, run } = useBusy();
  const [addr, setAddr] = useState({ address: "", license_id: "" });

  useEffect(() => {
    if (selected == null && assets.data?.length) {
      const wanted = Number(new URLSearchParams(window.location.search).get("asset"));
      if (wanted && assets.data.some((a) => a.asset_id === wanted)) {
        setSelected(wanted);
        return;
      }
      const withData = assets.data.find((a) => a.onchain || a.ai);
      setSelected((withData ?? assets.data[0]).asset_id);
    }
  }, [assets.data, selected]);
  useEffect(() => {
    void detail.reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected]);

  const asset = assets.data?.find((a) => a.asset_id === selected);
  const d = detail.data && detail.data.asset_id === selected ? detail.data : null;
  const lastAi = d?.ai_valuations[0] ?? null;
  const registry = useMemo(
    () =>
      Object.fromEntries(
        (reg.data?.appraisers ?? []).map((r) => [
          r.address,
          r.status === "active"
            ? t("ops.val.reg.status.active")
            : r.status === "suspended"
              ? t("ops.val.reg.status.suspended")
              : r.status === "expired"
                ? t("ops.val.reg.status.expired")
                : t("ops.val.reg.status.none"),
        ]),
      ),
    [reg.data, t],
  );
  const refresh = () => Promise.all([detail.reload(), assets.reload(), reg.reload()]);

  const st = valuationStateKey(d?.onchain ?? null);
  const canSign = role === "admin" || role === "issuer" || role === "compliance" || role === "appraiser";
  const isIssuerOfAsset = role === "issuer" && asset && user && d && asset.issuer_id === user.id;

  const sync = () =>
    run("sync", async () => {
      try {
        const r = await valuationApi.syncToken(selected!);
        notify(t("ops.val.syncOk", { val: usdcWhole(r.valuation, lang) }));
        await refresh();
      } catch (err) {
        fail(err);
      }
    });
  const addAppraiser = (e: FormEvent) => {
    e.preventDefault();
    void run("add", async () => {
      try {
        await valuationApi.addAppraiser(addr.address.trim(), addr.license_id.trim());
        notify(t("ops.val.reg.addedOk"));
        setAddr({ address: "", license_id: "" });
        await reg.reload();
      } catch (err) {
        fail(err);
      }
    });
  };

  return (
    <>
      <PageHeader title={t("ops.val.title")} subtitle={t("ops.val.subtitle")} />
      <div className="grid gap-5 lg:grid-cols-[260px_minmax(0,1fr)]">
        <Card title={t("ops.val.assetsTitle")} flush className="self-start">
          {!assets.data ? (
            <Empty>{t("ops.common.loading")}</Empty>
          ) : assets.data.length === 0 ? (
            <Empty>{t("ops.val.noAssets")}</Empty>
          ) : (
            <ul className="max-h-[70vh] overflow-auto">
              {assets.data.map((a) => {
                const s = valuationStateKey(a.onchain);
                const active = a.asset_id === selected;
                return (
                  <li key={a.asset_id}>
                    <button
                      type="button"
                      onClick={() => setSelected(a.asset_id)}
                      aria-current={active ? "true" : undefined}
                      className={`block w-full border-b border-[var(--line)] px-4 py-2.5 text-left transition-colors ${active ? "bg-[var(--accent-soft)]" : "hover:bg-[var(--bg)]"}`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-[13px] font-medium">{a.title}</span>
                        <span className="mono shrink-0 text-[var(--muted)]">{a.symbol}</span>
                      </div>
                      <div
                        className={`mt-0.5 text-xs ${s.tone === "ok" ? "text-[var(--ok)]" : s.tone === "bad" ? "text-[var(--danger)]" : s.tone === "warn" ? "text-[var(--warn)]" : "text-[var(--muted)]"}`}
                      >
                        {a.onchain
                          ? `${usdcWhole(a.onchain.value_usdc, lang)} · ${t(s.key)}`
                          : a.ai
                            ? t("ops.val.assetAiOnly", { val: usdcWhole(a.ai.estimate_usdc, lang) })
                            : t("ops.val.assetNone")}
                        {a.pending > 0 ? t("ops.val.pendingSuffix", { count: a.pending }) : ""}
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </Card>

        <div className="grid min-w-0 content-start gap-5">
          {assets.data && assets.data.length === 0 ? (
            <Card>
              <Empty>{t("ops.val.noAssetsDetail")}</Empty>
            </Card>
          ) : !asset || !card.data ? (
            <Card>
              <Empty>{t("ops.common.loading")}</Empty>
            </Card>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="min-w-0">
                  <Link href={`/dashboard/assets/${asset.asset_id}`} className="text-lg font-semibold hover:text-[var(--accent)]">
                    {asset.title}
                  </Link>
                  <div className="text-xs text-[var(--muted)]">
                    {asset.location} · <span className="mono">{shortAddr(asset.token_address)}</span>
                    {asset.token_valuation
                      ? t("ops.val.tokenValSuffix", { val: usdcWhole(asset.token_valuation, lang) })
                      : ""}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <Badge tone={st.tone} dot>
                    {t(st.key)}
                  </Badge>
                  {isIssuerOfAsset && d?.onchain?.fresh && !d.onchain.flagged && d.onchain.value_usdc !== asset.token_valuation && (
                    <button
                      className="btn btn-ghost btn-sm"
                      type="button"
                      disabled={!!busy}
                      onClick={() => void sync()}
                      title={t("ops.val.syncTip")}
                    >
                      {busy === "sync" ? t("ops.val.syncBusy") : t("ops.val.syncBtn")}
                    </button>
                  )}
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
                <Stat
                  label={t("ops.val.stat.official")}
                  value={d?.onchain ? usdcWhole(d.onchain.value_usdc, lang) : "—"}
                  hint={
                    d?.onchain
                      ? t("ops.val.stat.officialHint", { appraisers: d.onchain.appraisers, count: d.onchain.count })
                      : t("ops.val.stat.noneYet")
                  }
                />
                <Stat
                  label={t("ops.val.stat.aiAtSign")}
                  value={
                    d?.onchain
                      ? usdcWhole(d.onchain.ai_estimate_usdc, lang)
                      : lastAi
                        ? usdcWhole(lastAi.estimate_usdc, lang)
                        : "—"
                  }
                  hint={
                    lastAi
                      ? t("ops.val.stat.aiRangeHint", {
                          low: usdcWhole(lastAi.low_usdc, lang),
                          high: usdcWhole(lastAi.high_usdc, lang),
                        })
                      : t("ops.val.stat.noAiYet")
                  }
                />
                <Stat
                  label={t("ops.val.stat.deviation")}
                  value={
                    d?.onchain?.deviation_from_ai_pct != null
                      ? `${d.onchain.deviation_from_ai_pct > 0 ? "+" : ""}${d.onchain.deviation_from_ai_pct.toLocaleString(locale)}%`
                      : "—"
                  }
                  hint={
                    d?.onchain?.flagged
                      ? t("ops.val.stat.devFlagged")
                      : d?.onchain
                        ? t("ops.val.stat.devOk")
                        : undefined
                  }
                />
                <Stat
                  label={t("ops.val.stat.validUntil")}
                  value={d?.onchain ? dateTime(d.onchain.valid_until) : "—"}
                  hint={
                    d?.onchain && d.now != null
                      ? d.onchain.fresh
                        ? t("ops.val.stat.validLeft", { left: duration(d.onchain.valid_until - d.now) })
                        : t("ops.val.stat.validExpired")
                      : undefined
                  }
                />
              </div>

              <AiPanel card={card.data} asset={asset} last={lastAi} appraised={d?.onchain?.value_usdc ?? null} readOnly={!canSign} onDone={() => void refresh()} />

              {canSign && (
                <SignPanel
                  asset={asset}
                  ai={lastAi}
                  canLabSign={canSign}
                  lab={reg.data?.lab ?? []}
                  registry={registry}
                  onDone={() => void refresh()}
                />
              )}

              {d && (
                <PendingPanel
                  asset={asset}
                  rows={d.appraisals}
                  now={d.now ?? Math.floor(Date.now() / 1000)}
                  minAppraisers={d.oracle?.min_appraisers ?? 1}
                  readOnly={role === "auditor" || role === "property_manager"}
                  onDone={() => void refresh()}
                />
              )}

              <Card title={t("ops.val.hist.title")} flush>
                {!d ? (
                  <Empty>{t("ops.common.loading")}</Empty>
                ) : d.history.length === 0 ? (
                  <Empty>{t("ops.val.hist.empty")}</Empty>
                ) : (
                  <table className="table">
                    <thead>
                      <tr>
                        <th>{t("ops.val.hist.colRound")}</th>
                        <th className="text-right">{t("ops.val.hist.colRecorded")}</th>
                        <th className="text-right">{t("ops.val.hist.colAi")}</th>
                        <th>{t("ops.val.hist.colSigners")}</th>
                        <th>{t("ops.val.hist.colResult")}</th>
                        <th>{t("ops.val.hist.colProof")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.history.map((h) => (
                        <tr key={h.index}>
                          <td className="tabular-nums">
                            #{h.index + 1}
                            <div className="text-xs text-[var(--muted)]">{dateTime(h.timestamp)}</div>
                          </td>
                          <td className="text-right tabular-nums">{usdcWhole(h.value_usdc, lang)}</td>
                          <td className="text-right text-[var(--muted)] tabular-nums">{usdcWhole(h.ai_estimate_usdc, lang)}</td>
                          <td className="text-xs">
                            {h.signed_by.map((s) => (
                              <div key={s.appraiser + s.nonce}>
                                {s.label ?? shortAddr(s.appraiser)}{" "}
                                <span className="text-[var(--muted)] tabular-nums">{usdcWhole(s.value_usdc, lang)}</span>
                                {s.ai_verified === false && (
                                  <span className="ml-1 text-[var(--danger)]" title={t("ops.val.hist.aiMismatchTip")}>
                                    {t("ops.val.hist.aiMismatch")}
                                  </span>
                                )}
                              </div>
                            ))}
                          </td>
                          <td>
                            {h.flagged ? (
                              <Badge tone="bad">{t("ops.val.hist.flagged")}</Badge>
                            ) : (
                              <Badge tone="ok">{t("ops.val.hist.valid")}</Badge>
                            )}
                          </td>
                          <td className="text-xs text-[var(--muted)]">
                            <details>
                              <summary className="cursor-pointer">{t("ops.techDetails")}</summary>
                              <div className="mt-1 space-y-0.5">
                                <div>
                                  {t("ops.val.hist.submittedBy")}: <span className="mono">{shortAddr(h.relayer)}</span>
                                </div>
                                <div title={h.tx_hash}>
                                  {t("ops.val.hist.txHash")}: <span className="mono">{shortAddr(h.tx_hash)}</span>
                                </div>
                              </div>
                            </details>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </Card>
            </>
          )}

          <div className="grid gap-5">
            <Card title={t("ops.val.reg.title")} flush>
              {!reg.data ? (
                <Empty>{t("ops.common.loading")}</Empty>
              ) : (
                <>
                  <table className="table">
                    <thead>
                      <tr>
                        <th>{t("ops.val.reg.colWallet")}</th>
                        <th>{t("ops.val.reg.colLicense")}</th>
                        <th>{t("ops.val.reg.colStatus")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {reg.data.appraisers.map((r) => (
                        <tr key={r.address}>
                          <td>
                            <div className="font-medium">{r.label ?? t("ops.val.pending.extWallet")}</div>
                            <div className="mono text-[var(--muted)]">{shortAddr(r.address)}</div>
                          </td>
                          <td className="text-xs">
                            {r.license_id || "—"}
                            {r.licensed_until > 0 && (
                              <div className="text-[var(--muted)]">
                                {t("ops.val.reg.until", { date: dateTime(r.licensed_until) })}
                              </div>
                            )}
                          </td>
                          <td>
                            <Badge tone={r.status === "active" ? "ok" : r.status === "suspended" ? "bad" : r.status === "expired" ? "warn" : "plain"}>
                              {registry[r.address]}
                            </Badge>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  {role === "admin" && (
                    <form className="grid max-w-3xl grid-cols-[2fr_1fr_auto] items-end gap-2 border-t border-[var(--line)] px-5 py-4" onSubmit={addAppraiser}>
                      <Field label={t("ops.val.reg.grantWallet")}>
                        <input
                          className="input mono"
                          required
                          pattern="^0x[0-9a-fA-F]{40}$"
                          placeholder="0x…"
                          value={addr.address}
                          onChange={(e) => setAddr({ ...addr, address: e.target.value })}
                        />
                      </Field>
                      <Field label={t("ops.val.reg.licenseNo")}>
                        <input
                          className="input"
                          required
                          value={addr.license_id}
                          onChange={(e) => setAddr({ ...addr, license_id: e.target.value })}
                        />
                      </Field>
                      <button className="btn" type="submit" disabled={!!busy}>
                        {busy === "add" ? "…" : t("ops.val.reg.grantBtn")}
                      </button>
                    </form>
                  )}
                  <p className="border-t border-[var(--line)] px-5 py-3 text-xs text-[var(--muted)]">
                    {t("ops.val.reg.handoverNote")}
                    <Link className="underline underline-offset-2" href="/dashboard/governance">
                      {t("ops.val.reg.govLink")}
                    </Link>
                    ).
                  </p>
                </>
              )}
            </Card>
            <Card title={t("ops.val.model.title")}>
              {card.data ? <ModelFacts card={card.data} /> : <Empty>{t("ops.common.loading")}</Empty>}
            </Card>
          </div>
        </div>
      </div>
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["admin", "compliance", "issuer", "investor", "appraiser", "auditor"]}>
      <ValuationPage />
    </AppShell>
  );
}
