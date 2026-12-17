"use client";

import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { FormEvent, Suspense, useEffect, useMemo, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { Button, Field, Tag } from "@/components/ds/primitives";
import {
  AssetStateTag,
  DossierTrack,
  LEGAL_ITEMS,
  MOVE_LABEL,
  NEEDS_REASON,
  NEEDS_REASON_CODE,
  Notice,
  OfferingStateTag,
  OWNER_LEGAL_ITEMS,
  PageHead,
  SUBTYPES,
  Timeline,
  localToUtcIso,
  musdc,
  n0,
  sha256File,
  utcToLocalInput,
} from "@/components/ds/workflow";
import { useLanguage } from "@/context/LanguageContext";
import { api, missingLabel, type AppraisalInput, type Dossier, type SpvInput, type TermsDraft, type WfOffering } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { isoTime, shortAddr } from "@/lib/format";
import { useBusy } from "@/lib/useData";

const EDITABLE = ["draft", "needs_info"];
const LIVE = ["scheduled", "open", "paused", "succeeded", "settled"];
const DEFAULT_PRICE_MUSDC = 50;

const STEPS = [
  { key: "info", titleKey: "wizard.step.info", hintKey: "wizard.hint.info" },
  { key: "certificate", titleKey: "wizard.step.certificate", hintKey: "wizard.hint.certificate" },
  { key: "legal", titleKey: "wizard.step.legal", hintKey: "wizard.hint.legal" },
  { key: "photos", titleKey: "wizard.step.photos", hintKey: "wizard.hint.photos" },
  { key: "valuation", titleKey: "wizard.step.valuation", hintKey: "wizard.hint.valuation" },
  { key: "spv", titleKey: "wizard.step.spv", hintKey: "wizard.hint.spv" },
  { key: "terms", titleKey: "wizard.step.terms", hintKey: "wizard.hint.terms" },
] as const;

function liveOffering(d: Dossier | null): WfOffering | undefined {
  return d?.offerings?.find((o) => LIVE.includes(o.state));
}
function draftOffering(d: Dossier | null): WfOffering | undefined {
  return d?.offerings?.find((o) => o.state === "draft");
}

function firstOpenStep(d: Dossier): number {
  const steps = d.completeness?.steps;
  if (steps) {
    const i = steps.findIndex((s) => !s.ok);
    if (i >= 0) return i + 1;
  }
  if (EDITABLE.includes(d.state)) return 7;
  return 1;
}

function DossierPage() {
  const params = useParams<{ id: string }>();
  const search = useSearchParams();
  const router = useRouter();
  const { user } = useAuth();
  const { role, notify, fail } = useShell();
  const { busy, run } = useBusy();
  const { t } = useLanguage();
  const isNew = params.id === "new";
  const dossierId = Number(params.id);
  const validId = isNew || (Number.isInteger(dossierId) && dossierId > 0);
  const [d, setD] = useState<Dossier | null>(null);
  const [step, setStep] = useState<number>(Number(search.get("step")) || 1);
  const [loaded, setLoaded] = useState(isNew || !validId);

  const reload = async (id = d?.id ?? dossierId) => {
    const fresh = await api.dossier(id);
    setD(fresh);
    return fresh;
  };

  useEffect(() => {
    if (isNew || !validId) return;
    let cancelled = false;
    setD(null);
    setLoaded(false);
    void api
      .dossier(dossierId)
      .then((fresh) => {
        if (cancelled) return;
        setD(fresh);
        if (!search.get("step")) setStep(firstOpenStep(fresh));
      })
      .catch((err) => {
        if (!cancelled) fail(err);
      })
      .finally(() => {
        if (!cancelled) setLoaded(true);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params.id]);

  const editable = role === "issuer" && (isNew || (d != null && EDITABLE.includes(d.state)));
  const staff = role === "compliance" || role === "admin";
  const reviewView = staff || role === "auditor" || role === "appraiser";
  const completeness = d?.completeness;
  const ready = !!completeness?.ready_to_submit;

  if (!loaded) return <p className="ds-empty">{t("wizard.loading")}</p>;
  if ((isNew && role !== "issuer") || (!isNew && !d)) return <p className="ds-empty">{t("wizard.unavailable")}</p>;

  const act = (key: string, fn: () => Promise<void>) =>
    void run(key, async () => {
      try {
        await fn();
      } catch (err) {
        fail(err);
      }
    });

  return (
    <>
      <PageHead
        crumbs={
          <>
            <Link href={staff ? "/dashboard/review" : role === "issuer" ? "/dashboard" : "/dashboard/dossiers"}>
              {staff ? t("wizard.crumb.review") : t("wizard.crumb.dossiers")}
            </Link>{" "}
            / {d?.title ?? t("wizard.crumb.new")}
          </>
        }
        title={d?.title ?? t("wizard.title.new")}
        tags={d && <AssetStateTag state={d.state} />}
        sub={
          d
            ? `${d.address || t("wizard.noAddress")}${d.area_m2 ? `, ${n0(d.area_m2)} m²` : ""}. ${t("wizard.updated")} ${isoTime(d.updated_at)}.`
            : t("wizard.sub.new")
        }
        actions={d && <DossierTrack d={d} />}
      />

      {reviewView && d ? (
        <ReviewPanel key={d.id} d={d} reload={reload} act={act} busy={busy} notify={notify} />
      ) : (
        <>
          {role === "issuer" && d && !EDITABLE.includes(d.state) && (
            <ActionBar d={d} busy={busy} act={act} notify={notify} reload={reload} />
          )}
          <div className="ds-wizard-layout">
            <div className="ds-panel ds-wizard">
              <ol className="ds-steps" aria-label={t("wizard.stepsAria")}>
                {STEPS.map((s, i) => {
                  const n = i + 1;
                  const ok = completeness?.steps?.[i]?.ok;
                  const cls = n === step ? "now" : ok ? "done" : "";
                  return (
                    <li key={s.key} className={cls} aria-current={n === step ? "step" : undefined}>
                      <b aria-hidden="true">{n}</b>
                      <button type="button" onClick={() => setStep(n)} disabled={isNew && n > 1}>
                        <span>
                          {t(s.titleKey)}
                          <small>{t(s.hintKey)}</small>
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ol>
              <div className="ds-wizard-body">
                {step === 1 && (
                  <StepInfo
                    key={`info-${d?.id ?? "new"}-${d?.updated_at ?? ""}`}
                    d={d}
                    editable={editable}
                    busy={busy === "info"}
                    onSave={(body) =>
                      act("info", async () => {
                        if (!d) {
                          const created = await api.createDossier(body);
                          notify(t("wizard.notify.created"));
                          setD(created);
                          setStep(2);
                          router.replace(`/dashboard/dossiers/${created.id}?step=2`);
                        } else {
                          await api.patchDossier(d.id, body);
                          await reload();
                          notify(t("wizard.notify.savedInfo"));
                          setStep(2);
                        }
                      })
                    }
                  />
                )}
                {step === 2 && d && (
                  <StepCertificate
                    key={`cert-${d.id}-${d.updated_at ?? ""}`}
                    d={d}
                    editable={editable}
                    busy={busy === "cert"}
                    onPrev={() => setStep(1)}
                    onFail={fail}
                    onSave={(body) =>
                      act("cert", async () => {
                        await api.patchDossier(d.id, body);
                        await reload();
                        notify(t("wizard.notify.savedCert"));
                        setStep(3);
                      })
                    }
                  />
                )}
                {step === 3 && d && (
                  <StepLegal
                    key={`legal-${d.id}-${d.updated_at ?? ""}`}
                    d={d}
                    editable={editable}
                    busy={busy === "legal"}
                    onPrev={() => setStep(2)}
                    onSave={(owner_legal) =>
                      act("legal", async () => {
                        await api.patchDossier(d.id, { owner_legal });
                        await reload();
                        notify(t("wizard.notify.savedLegal"));
                        setStep(4);
                      })
                    }
                  />
                )}
                {step === 4 && d && (
                  <StepPhotos
                    key={`photos-${d.id}`}
                    d={d}
                    editable={editable}
                    busy={busy === "photos"}
                    act={act}
                    onChanged={reload}
                    onPrev={() => setStep(3)}
                    onNext={() => setStep(5)}
                  />
                )}
                {step === 5 && d && (
                  <StepValuation
                    key={`val-${d.id}-${d.updated_at ?? ""}`}
                    d={d}
                    editable={editable}
                    busy={busy === "valuation"}
                    onPrev={() => setStep(4)}
                    onFail={fail}
                    onSave={(appraisals, ai_valuation_raw) =>
                      act("valuation", async () => {
                        await api.putAppraisals(d.id, { appraisals });
                        if (ai_valuation_raw !== undefined) await api.patchDossier(d.id, { ai_valuation_raw });
                        await reload();
                        notify(t("wizard.notify.savedValuation"));
                        setStep(6);
                      })
                    }
                  />
                )}
                {step === 6 && d && (
                  <StepSpv
                    key={`spv-${d.id}-${d.updated_at ?? ""}`}
                    d={d}
                    editable={editable}
                    defaultWallet={user?.address ?? ""}
                    busy={busy === "spv"}
                    onPrev={() => setStep(5)}
                    onFail={fail}
                    onSave={(supply, spv) =>
                      act("spv", async () => {
                        await api.patchDossier(d.id, { max_supply_tokens: supply });
                        await api.putSpv(d.id, spv);
                        await reload();
                        notify(t("wizard.notify.savedSpv"));
                        setStep(7);
                      })
                    }
                  />
                )}
                {step === 7 && d && (
                  <StepTerms
                    key={`terms-${d.id}-${d.updated_at ?? ""}`}
                    d={d}
                    editable={editable}
                    busy={busy === "terms"}
                    onPrev={() => setStep(6)}
                    onSave={(terms_draft, expected_yield_bps) =>
                      act("terms", async () => {
                        await api.patchDossier(d.id, { terms_draft, expected_yield_bps });
                        await reload();
                        notify(t("wizard.notify.savedTerms"));
                      })
                    }
                  />
                )}
              </div>
            </div>

            <aside className="ds-panel ds-dossier-summary" aria-labelledby="summary-title">
              <div className="ds-panel-head">
                <h2 id="summary-title">{t("wizard.summary.title")}</h2>
              </div>
              <div className="ds-panel-body ds-stack">
                <ul className="ds-check" aria-label={t("wizard.summary.checklist")}>
                  {(completeness?.steps ?? STEPS.map((s) => ({ key: s.key, label: t(s.titleKey), ok: false }))).map((c) => (
                    <li key={c.key}>
                      <Tag tone={c.ok ? "good" : "action"}>{c.ok ? t("wizard.summary.ok") : t("wizard.summary.missing")}</Tag>
                      <span>{t(`wizard.step.${c.key}`, c.label)}</span>
                    </li>
                  ))}
                </ul>
                <dl className="ds-dl ds-dl-summary">
                  <dt>{t("wizard.summary.price")}</dt>
                  <dd className="num">{musdc(completeness?.price_raw ?? String(DEFAULT_PRICE_MUSDC * 1e6))} mUSDC</dd>
                  <dt>{t("wizard.summary.nq05")}</dt>
                  <dd>{completeness?.foreign_only ? t("wizard.summary.nq05.on") : t("wizard.summary.nq05.off")}</dd>
                  <dt>{t("wizard.summary.state")}</dt>
                  <dd>{d ? <AssetStateTag state={d.state} /> : "—"}</dd>
                </dl>
                {d?.state === "needs_info" && (
                  <Notice tone="action">
                    {t("wizard.needsInfo")} {[...(d.timeline ?? [])].reverse().find((x) => x.to_state === "needs_info")?.reason}
                  </Notice>
                )}
                {d && EDITABLE.includes(d.state) && d.allowed_transitions.includes("submitted") && (
                  <Button
                    variant="primary"
                    block
                    disabled={!ready || busy === "submit"}
                    onClick={() =>
                      act("submit", async () => {
                        await api.moveDossier(d.id, { to: "submitted", wizard: true });
                        await reload();
                        notify(t("wizard.notify.submitted"));
                      })
                    }
                  >
                    {busy === "submit" ? t("wizard.submit.busy") : t("wizard.submit")}
                  </Button>
                )}
                {!ready && editable && (
                  <div className="ds-stack" style={{ gap: 6 }}>
                    <p className="ds-faint">{t("wizard.submit.hint")}</p>
                    {completeness?.missing && completeness.missing.length > 0 && (
                      <p className="ds-faint" style={{ fontSize: 12 }}>
                        <strong>{t("wizard.missingDetail")}</strong>{" "}
                        {completeness.missing.map(missingLabel).join(", ")}
                      </p>
                    )}
                  </div>
                )}
              </div>
            </aside>
          </div>
        </>
      )}

      {d?.timeline && (
        <section className="ds-panel" style={{ marginTop: 24 }} aria-labelledby="tl">
          <div className="ds-panel-head">
            <h2 id="tl">{t("wizard.timeline")}</h2>
            <span className="ds-faint">{t("wizard.timeline.hint")}</span>
          </div>
          <div className="ds-panel-body">
            <Timeline rows={d.timeline} entity="asset" />
          </div>
        </section>
      )}
    </>
  );
}

function ActionBar({
  d,
  busy,
  act,
  notify,
  reload,
}: {
  d: Dossier;
  busy: string | null;
  act: (key: string, fn: () => Promise<void>) => void;
  notify: (t: string) => void;
  reload: () => Promise<Dossier>;
}) {
  const { t } = useLanguage();
  const draft = draftOffering(d);
  const live = liveOffering(d);
  const [symbol, setSymbol] = useState("");
  const [reason, setReason] = useState("");
  const showTokenize = d.state === "approved" && !d.token_address;
  const showCreateOffering = !!d.token_address && !draft && !live && d.state === "approved";
  const showSchedule = !!draft;

  if (!showTokenize && !showCreateOffering && !showSchedule && !live) return null;

  return (
    <section className="ds-panel" style={{ marginBottom: 16 }} aria-labelledby="actions">
      <div className="ds-panel-head">
        <h2 id="actions">{t("wizard.actions")}</h2>
      </div>
      <div className="ds-panel-body ds-stack">
        {showTokenize && (
          <form
            className="ds-row"
            style={{ gap: 12, flexWrap: "wrap", alignItems: "end" }}
            onSubmit={(e) => {
              e.preventDefault();
              act("tokenize", async () => {
                const out = await api.tokenizeDossier(d.id, symbol.trim().toUpperCase());
                await reload();
                notify(`${t("wizard.notify.tokenized")} ${shortAddr(out.token_address)}`);
              });
            }}
          >
            <Field id="symbol" label={t("wizard.token.symbol")}>
              <input id="symbol" className="ds-input num" required pattern="^[A-Za-z0-9]{2,11}$" maxLength={11} value={symbol} onChange={(e) => setSymbol(e.target.value)} />
            </Field>
            <Button type="submit" variant="primary" disabled={busy === "tokenize"}>
              {busy === "tokenize" ? t("wizard.token.busy") : t("wizard.token.create")}
            </Button>
          </form>
        )}
        {d.token_address && (
          <p className="ds-faint">
            {t("wizard.token.addr")}: <span className="ds-hash">{d.token_address}</span>
          </p>
        )}
        {showCreateOffering && <CreateOfferingForm d={d} busy={busy} act={act} reload={reload} notify={notify} />}
        {showSchedule && draft && (
          <div className="ds-row" style={{ gap: 12, flexWrap: "wrap" }}>
            <Button
              variant="primary"
              disabled={busy === "schedule"}
              onClick={() =>
                act("schedule", async () => {
                  await api.moveOffering(draft.id, { to: "scheduled" });
                  await reload();
                  notify(t("wizard.notify.scheduled"));
                })
              }
            >
              {busy === "schedule" ? t("wizard.schedule.busy") : t("wizard.schedule")}
            </Button>
            <input className="ds-input" style={{ width: 220 }} placeholder={t("wizard.cancel.reason")} value={reason} onChange={(e) => setReason(e.target.value)} />
            <Button
              variant="danger"
              disabled={!reason.trim() || busy === "cancel"}
              onClick={() =>
                act("cancel", async () => {
                  await api.moveOffering(draft.id, { to: "cancelled", reason: reason.trim() });
                  await reload();
                  notify(t("wizard.notify.cancelled"));
                })
              }
            >
              {t("wizard.cancel")}
            </Button>
          </div>
        )}
        {live && (
          <div className="ds-ok-box">
            {t("wizard.offering.live")}{" "}
            <Link href={`/dashboard/offerings/${live.id}`}>{t("wizard.offering.open")}</Link>
          </div>
        )}
      </div>
    </section>
  );
}

function CreateOfferingForm({
  d,
  busy,
  act,
  reload,
  notify,
}: {
  d: Dossier;
  busy: string | null;
  act: (key: string, fn: () => Promise<void>) => void;
  reload: () => Promise<Dossier>;
  notify: (t: string) => void;
}) {
  const { t, lang } = useLanguage();
  const dtLang = lang === "en" ? "en-US" : "vi-VN";
  const td = d.terms_draft ?? {};
  const defaults = useMemo(() => {
    const nowMs = Date.now();
    const parseMs = (s?: string) => {
      if (!s) return NaN;
      const norm = /[zZ]$|[+-]\d{2}:\d{2}$/.test(s) ? s : `${s}Z`;
      return new Date(norm).getTime();
    };
    const origOpen = parseMs(td.opens_at);
    const origClose = parseMs(td.closes_at);
    const opensIso = Number.isFinite(origOpen) && origOpen > nowMs ? td.opens_at! : new Date(nowMs + 10 * 60 * 1000).toISOString();
    const minCloseMs = new Date(/[zZ]$/.test(opensIso) ? opensIso : `${opensIso}Z`).getTime() + 49 * 3600 * 1000;
    const closesIso = Number.isFinite(origClose) && origClose > minCloseMs ? td.closes_at! : new Date(Math.max(minCloseMs, nowMs + 14 * 86400 * 1000)).toISOString();
    return {
      opens: utcToLocalInput(opensIso),
      closes: utcToLocalInput(closesIso),
    };
  }, [td.opens_at, td.closes_at]);

  return (
    <form
      className="ds-stack"
      onSubmit={(e) => {
        e.preventDefault();
        const fd = new FormData(e.currentTarget);
        const v = (k: string) => Number(fd.get(k) || 0);
        act("create-offering", async () => {
          await api.createOffering(d.id, {
            price_raw: String(Math.round(v("price") * 1e6)),
            soft_cap_tokens: v("soft"),
            hard_cap_tokens: v("hard"),
            min_purchase_tokens: v("min") || 1,
            tier1_max_tokens: v("tier1"),
            tier2_max_tokens: v("tier2"),
            opens_at: localToUtcIso(String(fd.get("opens") || "")),
            closes_at: localToUtcIso(String(fd.get("closes") || "")),
            foreign_only: fd.get("foreign_only") === "on",
            fee_bps: v("fee_bps"),
            retained_tokens: v("retained"),
            retained_lockup_days: v("lockup"),
          });
          await reload();
          notify(t("wizard.notify.offeringDraft"));
        });
      }}
    >
      <p className="ds-muted">{t("wizard.offering.editTerms")}</p>
      <div className="ds-grid3">
        <Field id="co-price" label={t("wizard.field.price")}>
          <div className="ds-affix">
            <input id="co-price" name="price" className="ds-input num" type="number" min="0.01" step="0.01" required defaultValue={td.price_raw ? Number(td.price_raw) / 1e6 : DEFAULT_PRICE_MUSDC} />
            <span>mUSDC</span>
          </div>
        </Field>
        <Field id="co-soft" label={t("ops.dossier.field.softCap")}>
          <input id="co-soft" name="soft" className="ds-input num" type="number" min="1" required defaultValue={td.soft_cap_tokens ?? ""} />
        </Field>
        <Field id="co-hard" label={t("ops.dossier.field.hardCap")}>
          <input id="co-hard" name="hard" className="ds-input num" type="number" min="1" required defaultValue={td.hard_cap_tokens ?? ""} />
        </Field>
        <Field id="co-min" label={t("wizard.field.minBuy")}>
          <input id="co-min" name="min" className="ds-input num" type="number" min="1" defaultValue={td.min_purchase_tokens ?? 1} />
        </Field>
        <Field id="co-tier1" label={t("wizard.field.tier1")}>
          <input id="co-tier1" name="tier1" className="ds-input num" type="number" min="0" required defaultValue={td.tier1_max_tokens ?? 0} />
        </Field>
        <Field id="co-tier2" label={t("wizard.field.tier2")}>
          <input id="co-tier2" name="tier2" className="ds-input num" type="number" min="0" required defaultValue={td.tier2_max_tokens ?? 0} />
        </Field>
        <Field id="co-opens" label={t("wizard.field.opens")} hint={t("wizard.field.dtHint")}>
          <input id="co-opens" name="opens" className="ds-input" type="datetime-local" lang={dtLang} required defaultValue={defaults.opens} />
        </Field>
        <Field id="co-closes" label={t("wizard.field.closes")} hint={t("wizard.field.dtHint")}>
          <input id="co-closes" name="closes" className="ds-input" type="datetime-local" lang={dtLang} required defaultValue={defaults.closes} />
        </Field>
        <Field id="co-fee" label={t("wizard.field.fee")}>
          <input id="co-fee" name="fee_bps" className="ds-input num" type="number" min="0" max="1000" defaultValue={td.fee_bps ?? 150} />
        </Field>
        <Field id="co-retained" label={t("wizard.field.retained")}>
          <input id="co-retained" name="retained" className="ds-input num" type="number" min="0" defaultValue={td.retained_tokens ?? 0} />
        </Field>
        <Field id="co-lockup" label={t("wizard.field.lockup")}>
          <input id="co-lockup" name="lockup" className="ds-input num" type="number" min="0" defaultValue={td.retained_lockup_days ?? 365} />
        </Field>
      </div>
      <label className="ds-checkrow">
        <input type="checkbox" name="foreign_only" defaultChecked={!!td.foreign_only} />
        <span>{t("wizard.field.nq05")}</span>
      </label>
      <div>
        <Button type="submit" variant="primary" disabled={busy === "create-offering"}>
          {t("wizard.offering.fromDraft")}
        </Button>
      </div>
    </form>
  );
}

function StepInfo({
  d,
  editable,
  busy,
  onSave,
}: {
  d: Dossier | null;
  editable: boolean;
  busy: boolean;
  onSave: (body: Partial<Dossier> & { title: string }) => void;
}) {
  const { t } = useLanguage();
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    const num = (k: string) => (fd.get(k) ? Number(fd.get(k)) : null);
    onSave({
      title: String(fd.get("title") || "").trim(),
      subtype: String(fd.get("subtype") || ""),
      address: String(fd.get("address") || "").trim(),
      area_m2: num("area_m2"),
      land_area_m2: num("land_area_m2"),
      floor_area_m2: num("floor_area_m2"),
      province: String(fd.get("province") || "").trim(),
      commune: String(fd.get("commune") || "").trim(),
      lat: num("lat"),
      lng: num("lng"),
      year_built: num("year_built"),
      floors: num("floors"),
      condition: String(fd.get("condition") || "").trim(),
      description: String(fd.get("description") || ""),
    });
  }
  return (
    <form onSubmit={submit} className="ds-stack">
      <h2>1. {t("wizard.step.info")}</h2>
      <Field id="title" label={t("wizard.field.title")}>
        <input id="title" name="title" className="ds-input" required maxLength={256} defaultValue={d?.title ?? ""} disabled={!editable} />
      </Field>
      <div className="ds-grid2">
        <Field id="subtype" label={t("wizard.field.subtype")}>
          <select id="subtype" name="subtype" className="ds-input" defaultValue={d?.subtype || "apartment"} disabled={!editable}>
            {SUBTYPES.map((s) => (
              <option key={s.value} value={s.value}>
                {t(`ops.dossier.subtype.${s.value}`, s.label)}
              </option>
            ))}
          </select>
        </Field>
        <Field id="condition" label={t("wizard.field.condition")}>
          <input id="condition" name="condition" className="ds-input" defaultValue={d?.condition ?? ""} disabled={!editable} />
        </Field>
      </div>
      <div className="ds-grid2">
        <Field id="province" label={t("wizard.field.province")}>
          <input id="province" name="province" className="ds-input" defaultValue={d?.province ?? ""} disabled={!editable} />
        </Field>
        <Field id="commune" label={t("wizard.field.commune")}>
          <input id="commune" name="commune" className="ds-input" defaultValue={d?.commune ?? ""} disabled={!editable} />
        </Field>
      </div>
      <Field id="address" label={t("wizard.field.address")}>
        <input id="address" name="address" className="ds-input" required maxLength={512} defaultValue={d?.address ?? ""} disabled={!editable} />
      </Field>
      <div className="ds-grid3">
        <Field id="area_m2" label={t("wizard.field.area")}>
          <div className="ds-affix">
            <input id="area_m2" name="area_m2" className="ds-input num" type="number" min="1" step="0.1" required defaultValue={d?.area_m2 ?? ""} disabled={!editable} />
            <span>m²</span>
          </div>
        </Field>
        <Field id="land_area_m2" label={t("wizard.field.landArea")}>
          <div className="ds-affix">
            <input id="land_area_m2" name="land_area_m2" className="ds-input num" type="number" min="0" step="0.1" defaultValue={d?.land_area_m2 ?? ""} disabled={!editable} />
            <span>m²</span>
          </div>
        </Field>
        <Field id="floor_area_m2" label={t("wizard.field.floorArea")}>
          <div className="ds-affix">
            <input id="floor_area_m2" name="floor_area_m2" className="ds-input num" type="number" min="0" step="0.1" defaultValue={d?.floor_area_m2 ?? d?.area_m2 ?? ""} disabled={!editable} />
            <span>m²</span>
          </div>
        </Field>
        <Field id="year_built" label={t("wizard.field.yearBuilt")}>
          <input id="year_built" name="year_built" className="ds-input num" type="number" min="1800" max="2100" defaultValue={d?.year_built ?? ""} disabled={!editable} />
        </Field>
        <Field id="floors" label={t("wizard.field.floors")}>
          <input id="floors" name="floors" className="ds-input num" type="number" min="0" max="200" defaultValue={d?.floors ?? ""} disabled={!editable} />
        </Field>
        <Field id="lat" label={t("wizard.field.lat")}>
          <input id="lat" name="lat" className="ds-input num" type="number" step="any" defaultValue={d?.lat ?? ""} disabled={!editable} />
        </Field>
        <Field id="lng" label={t("wizard.field.lng")}>
          <input id="lng" name="lng" className="ds-input num" type="number" step="any" defaultValue={d?.lng ?? ""} disabled={!editable} />
        </Field>
      </div>
      <Field id="description" label={t("wizard.field.description")}>
        <textarea id="description" name="description" className="ds-textarea" defaultValue={d?.description ?? ""} disabled={!editable} />
      </Field>
      {editable && (
        <div className="ds-wizard-foot">
          <span className="ds-faint">{t("wizard.draftHint")}</span>
          <Button type="submit" variant="primary" disabled={busy}>
            {busy ? t("wizard.saving") : d ? t("wizard.saveNext") : t("wizard.createDraft")}
          </Button>
        </div>
      )}
    </form>
  );
}

function StepCertificate({
  d,
  editable,
  busy,
  onPrev,
  onFail,
  onSave,
}: {
  d: Dossier;
  editable: boolean;
  busy: boolean;
  onPrev: () => void;
  onFail: (err: unknown) => void;
  onSave: (body: Record<string, string>) => void;
}) {
  const { t } = useLanguage();
  const [hash, setHash] = useState(d.certificate_sha256);
  const [fileName, setFileName] = useState("");
  return (
    <form
      className="ds-stack"
      onSubmit={(e) => {
        e.preventDefault();
        const fd = new FormData(e.currentTarget);
        onSave({
          certificate_no: String(fd.get("certificate_no") || "").trim(),
          certificate_sha256: hash,
          certificate_issue_no: String(fd.get("certificate_issue_no") || "").trim(),
          parcel_no: String(fd.get("parcel_no") || "").trim(),
          map_sheet: String(fd.get("map_sheet") || "").trim(),
          land_purpose: String(fd.get("land_purpose") || "").trim(),
          land_term: String(fd.get("land_term") || "").trim(),
          ownership_form: String(fd.get("ownership_form") || "").trim(),
          owner_name: String(fd.get("owner_name") || "").trim(),
        });
      }}
    >
      <h2>2. {t("wizard.step.certificate")}</h2>
      <Notice tone="legal">{t("wizard.cert.notice")}</Notice>
      <div className="ds-grid2">
        <Field id="certificate_issue_no" label={t("wizard.field.certIssue")}>
          <input id="certificate_issue_no" name="certificate_issue_no" className="ds-input" required defaultValue={d.certificate_issue_no ?? ""} disabled={!editable} />
        </Field>
        <Field id="certificate_no" label={t("wizard.field.certBook")}>
          <input id="certificate_no" name="certificate_no" className="ds-input num" required maxLength={64} defaultValue={d.certificate_no} disabled={!editable} />
        </Field>
        <Field id="parcel_no" label={t("wizard.field.parcel")}>
          <input id="parcel_no" name="parcel_no" className="ds-input" required defaultValue={d.parcel_no ?? ""} disabled={!editable} />
        </Field>
        <Field id="map_sheet" label={t("wizard.field.mapSheet")}>
          <input id="map_sheet" name="map_sheet" className="ds-input" required defaultValue={d.map_sheet ?? ""} disabled={!editable} />
        </Field>
        <Field id="land_purpose" label={t("wizard.field.landPurpose")}>
          <input id="land_purpose" name="land_purpose" className="ds-input" required defaultValue={d.land_purpose ?? ""} disabled={!editable} />
        </Field>
        <Field id="land_term" label={t("wizard.field.landTerm")}>
          <input id="land_term" name="land_term" className="ds-input" required defaultValue={d.land_term ?? ""} disabled={!editable} />
        </Field>
        <Field id="ownership_form" label={t("wizard.field.ownership")}>
          <input id="ownership_form" name="ownership_form" className="ds-input" required defaultValue={d.ownership_form ?? ""} disabled={!editable} />
        </Field>
        <Field id="owner_name" label={t("wizard.field.ownerName")}>
          <input id="owner_name" name="owner_name" className="ds-input" required defaultValue={d.owner_name ?? ""} disabled={!editable} />
        </Field>
      </div>
      <div className="ds-drop">
        <div>
          <strong>{t("wizard.cert.scan")}</strong>
          <p className="ds-faint">{fileName || t("wizard.cert.scanHint")}</p>
        </div>
        {editable && (
          <label className="ds-btn ds-btn-secondary">
            {t("wizard.chooseFile")}
            <input
              type="file"
              className="sr-only"
              accept=".pdf,image/*"
              onChange={async (e) => {
                const f = e.target.files?.[0];
                if (!f) return;
                try {
                  setFileName(f.name);
                  setHash(await sha256File(f));
                } catch (err) {
                  onFail(err);
                }
              }}
            />
          </label>
        )}
      </div>
      <Field id="certificate_sha256" label={t("wizard.field.sha256")}>
        <input id="certificate_sha256" className="ds-input ds-hash" value={hash} onChange={(e) => setHash(e.target.value.trim().toLowerCase())} pattern="^[0-9a-f]{64}$" required disabled={!editable} />
      </Field>
      {editable && (
        <div className="ds-wizard-foot">
          <Button variant="secondary" onClick={onPrev}>
            {t("wizard.prev")}
          </Button>
          <span className="ds-faint">2 / 7</span>
          <Button type="submit" variant="primary" disabled={busy}>
            {busy ? t("wizard.saving") : t("wizard.saveNext")}
          </Button>
        </div>
      )}
    </form>
  );
}

function StepLegal({
  d,
  editable,
  busy,
  onPrev,
  onSave,
}: {
  d: Dossier;
  editable: boolean;
  busy: boolean;
  onPrev: () => void;
  onSave: (owner_legal: Record<string, boolean>) => void;
}) {
  const { t } = useLanguage();
  const [checks, setChecks] = useState<Record<string, boolean>>(
    Object.fromEntries(OWNER_LEGAL_ITEMS.map((i) => [i.key, !!d.owner_legal?.[i.key]])),
  );
  return (
    <form
      className="ds-stack"
      onSubmit={(e) => {
        e.preventDefault();
        onSave(checks);
      }}
    >
      <h2>3. {t("wizard.step.legal")}</h2>
      <ul className="ds-check">
        {OWNER_LEGAL_ITEMS.map((i) => (
          <li key={i.key} style={{ gridTemplateColumns: "28px 1fr" }}>
            <input
              type="checkbox"
              id={`ol-${i.key}`}
              checked={!!checks[i.key]}
              disabled={!editable}
              onChange={(e) => setChecks({ ...checks, [i.key]: e.target.checked })}
              style={{ width: 16, height: 16, accentColor: "var(--ds-jade)" }}
            />
            <label htmlFor={`ol-${i.key}`}>{t(`ops.dossier.ownerLegal.${i.key}`, i.label)}</label>
          </li>
        ))}
      </ul>
      {editable && (
        <div className="ds-wizard-foot">
          <Button variant="secondary" onClick={onPrev}>
            {t("wizard.prev")}
          </Button>
          <span className="ds-faint">3 / 7</span>
          <Button type="submit" variant="primary" disabled={busy}>
            {busy ? t("wizard.saving") : t("wizard.saveNext")}
          </Button>
        </div>
      )}
    </form>
  );
}

function StepPhotos({
  d,
  editable,
  busy,
  act,
  onChanged,
  onPrev,
  onNext,
}: {
  d: Dossier;
  editable: boolean;
  busy: boolean;
  act: (key: string, fn: () => Promise<void>) => void;
  onChanged: () => Promise<unknown>;
  onPrev: () => void;
  onNext: () => void;
}) {
  const { t } = useLanguage();
  const photos = (d.documents ?? []).filter((x) => x.kind === "photo");
  const inspections = (d.documents ?? []).filter((x) => x.kind === "inspection");
  const ok = photos.length >= 6 && inspections.length >= 1;

  function addFiles(kind: "photo" | "inspection", files: FileList | null) {
    if (!files || files.length === 0) return;
    const picked = Array.from(files);
    act("photos", async () => {
      for (const file of picked) {
        await api.uploadDossierDocument(d.id, kind, file);
      }
      await onChanged();
    });
  }

  function removeDoc(docId: number) {
    act("photos", async () => {
      await api.deleteDossierDocument(d.id, docId);
      await onChanged();
    });
  }

  return (
    <div className="ds-stack">
      <h2>4. {t("wizard.step.photos")}</h2>
      <Notice tone="action">{t("wizard.photos.rule")}</Notice>
      <div className="ds-grid2">
        <div className="ds-drop">
          <div>
            <strong>{t("wizard.photos")}</strong>
            <p className="ds-faint">{photos.length}/6</p>
          </div>
          {editable && (
            <label className="ds-btn ds-btn-secondary">
              {t("wizard.chooseFile")}
              <input
                type="file"
                className="sr-only"
                accept="image/*"
                multiple
                disabled={busy}
                onChange={(e) => {
                  addFiles("photo", e.target.files);
                  e.target.value = "";
                }}
              />
            </label>
          )}
        </div>
        <div className="ds-drop">
          <div>
            <strong>{t("wizard.inspection")}</strong>
            <p className="ds-faint">{inspections.length}/1</p>
          </div>
          {editable && (
            <label className="ds-btn ds-btn-secondary">
              {t("wizard.chooseFile")}
              <input
                type="file"
                className="sr-only"
                accept=".pdf,image/*"
                disabled={busy}
                onChange={(e) => {
                  addFiles("inspection", e.target.files);
                  e.target.value = "";
                }}
              />
            </label>
          )}
        </div>
      </div>
      <ul className="ds-check">
        {[...photos, ...inspections].map((doc) => (
          <li key={doc.id} style={{ gridTemplateColumns: "92px 1fr auto", alignItems: "center" }}>
            <Tag tone="good">{t(`ops.dossier.docKind.${doc.kind}`, doc.kind)}</Tag>
            <span>
              {doc.filename} <span className="ds-hash">{doc.sha256.slice(0, 12)}…</span>
            </span>
            {editable && (
              <Button size="sm" variant="danger" disabled={busy} onClick={() => removeDoc(doc.id)}>
                {t("wizard.deleteDoc")}
              </Button>
            )}
          </li>
        ))}
      </ul>
      {editable && (
        <div className="ds-wizard-foot">
          <Button variant="secondary" onClick={onPrev}>
            {t("wizard.prev")}
          </Button>
          <span className="ds-faint">4 / 7</span>
          <Button variant="primary" disabled={!ok || busy} onClick={onNext}>
            {t("wizard.saveNext")}
          </Button>
        </div>
      )}
    </div>
  );
}

type AppraisalFormRow = {
  appraiser: string;
  valueMusdc: string;
  report_sha256: string;
  valid_until: string;
  signature: string;
};

function toMusdcInput(valueRaw: string | undefined): string {
  if (!valueRaw) return "";
  const n = Number(valueRaw);
  if (!Number.isFinite(n) || n <= 0) return "";
  return String(n / 1e6);
}

function emptyAppraisalRow(src?: AppraisalInput): AppraisalFormRow {
  return {
    appraiser: src?.appraiser ?? "",
    valueMusdc: toMusdcInput(src?.value_raw),
    report_sha256: src?.report_sha256 ?? "",
    valid_until: src?.valid_until ?? "",
    signature: src?.signature ?? "",
  };
}

function StepValuation({
  d,
  editable,
  busy,
  onPrev,
  onFail,
  onSave,
}: {
  d: Dossier;
  editable: boolean;
  busy: boolean;
  onPrev: () => void;
  onFail: (err: unknown) => void;
  onSave: (appraisals: AppraisalInput[], ai?: string) => void;
}) {
  const { t, lang } = useLanguage();
  const dtLang = lang === "en" ? "en-US" : "vi-VN";
  const existing = d.appraisals ?? [];
  const [rows, setRows] = useState<AppraisalFormRow[]>(() =>
    existing.length >= 2
      ? existing.map((row) => emptyAppraisalRow(row))
      : [emptyAppraisalRow(existing[0]), emptyAppraisalRow(existing[1])],
  );
  const reportsReady = rows.length >= 2 && rows.every((r) => /^[0-9a-f]{64}$/.test(r.report_sha256));
  return (
    <form
      className="ds-stack"
      onSubmit={(e) => {
        e.preventDefault();
        if (!reportsReady) return;
        const fd = new FormData(e.currentTarget);
        const ai = String(fd.get("ai_valuation") || "").trim();
        onSave(
          rows.map((r) => ({
            appraiser: r.appraiser.trim(),
            value_raw: String(Math.round(Number(r.valueMusdc) * 1e6)),
            report_sha256: r.report_sha256,
            valid_until: r.valid_until || null,
            signature: r.signature.trim(),
          })),
          ai ? String(Math.round(Number(ai) * 1e6)) : "",
        );
      }}
    >
      <h2>5. {t("wizard.step.valuation")}</h2>
      <Field id="ai_valuation" label={t("wizard.field.aiValuation")}>
        <div className="ds-affix">
          <input id="ai_valuation" name="ai_valuation" className="ds-input num" type="number" min="0" step="1" defaultValue={d.ai_valuation_raw ? Number(d.ai_valuation_raw) / 1e6 : ""} disabled={!editable} />
          <span>mUSDC</span>
        </div>
      </Field>
      {rows.map((r, i) => (
        <div key={i} className="ds-stack" style={{ borderTop: "1px solid var(--ds-line)", paddingTop: 12 }}>
          <strong>
            {t("wizard.appraiser")} {i + 1}
          </strong>
          <div className="ds-grid2">
            <Field id={`ap-name-${i}`} label={t("wizard.field.appraiser")}>
              <input id={`ap-name-${i}`} className="ds-input" required value={r.appraiser} disabled={!editable} onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, appraiser: e.target.value } : x)))} />
            </Field>
            <Field id={`ap-val-${i}`} label={t("wizard.field.appraisedValue")}>
              <div className="ds-affix">
                <input id={`ap-val-${i}`} className="ds-input num" type="number" min="1" step="any" required value={r.valueMusdc} disabled={!editable} onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, valueMusdc: e.target.value } : x)))} />
                <span>mUSDC</span>
              </div>
            </Field>
            <Field id={`ap-until-${i}`} label={t("wizard.field.validUntil")} hint={t("wizard.field.dtHint")}>
              <input id={`ap-until-${i}`} className="ds-input" type="datetime-local" lang={dtLang} value={utcToLocalInput(r.valid_until || null)} disabled={!editable} onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, valid_until: e.target.value ? localToUtcIso(e.target.value) : "" } : x)))} />
            </Field>
            <Field id={`ap-sig-${i}`} label={t("wizard.field.eip712")}>
              <input id={`ap-sig-${i}`} className="ds-input ds-hash" required maxLength={200} value={r.signature} disabled={!editable} onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, signature: e.target.value } : x)))} />
            </Field>
          </div>
          <div className="ds-drop">
            <div>
              <strong>{t("wizard.field.report")}</strong>
              <p className="ds-faint ds-hash">{r.report_sha256 || t("wizard.cert.scanHint")}</p>
            </div>
            {editable && (
              <label className="ds-btn ds-btn-secondary">
                {t("wizard.chooseFile")}
                <input
                  type="file"
                  className="sr-only"
                  accept=".pdf"
                  onChange={async (e) => {
                    const f = e.target.files?.[0];
                    if (!f) return;
                    try {
                      const sha = await sha256File(f);
                      setRows(rows.map((x, j) => (j === i ? { ...x, report_sha256: sha } : x)));
                    } catch (err) {
                      onFail(err);
                    }
                  }}
                />
              </label>
            )}
          </div>
        </div>
      ))}
      {editable && (
        <div className="ds-wizard-foot">
          <Button variant="secondary" onClick={onPrev}>
            {t("wizard.prev")}
          </Button>
          <span className="ds-faint">{reportsReady ? "5 / 7" : t("wizard.valuation.needReports")}</span>
          <Button type="submit" variant="primary" disabled={busy || !reportsReady}>
            {busy ? t("wizard.saving") : t("wizard.saveNext")}
          </Button>
        </div>
      )}
    </form>
  );
}

function StepSpv({
  d,
  editable,
  busy,
  defaultWallet,
  onPrev,
  onFail,
  onSave,
}: {
  d: Dossier;
  editable: boolean;
  busy: boolean;
  defaultWallet: string;
  onPrev: () => void;
  onFail: (err: unknown) => void;
  onSave: (supply: number, spv: SpvInput) => void;
}) {
  const { t } = useLanguage();
  const [charter, setCharter] = useState(d.spv?.charter_sha256 ?? "");
  const [transfer, setTransfer] = useState(d.spv?.transfer_contract_sha256 ?? "");
  const [spvCert, setSpvCert] = useState(d.spv?.spv_certificate_sha256 ?? "");
  return (
    <form
      className="ds-stack"
      onSubmit={(e) => {
        e.preventDefault();
        const fd = new FormData(e.currentTarget);
        const wallet = String(fd.get("wallet_address") || "").trim();
        onSave(Number(fd.get("supply")), {
          name: String(fd.get("spv_name") || "").trim(),
          enterprise_code: String(fd.get("enterprise_code") || "").trim(),
          registered_address: String(fd.get("registered_address") || "").trim(),
          wallet_address: wallet || null,
          charter_sha256: charter,
          charter_capital_raw: String(fd.get("charter_capital_raw") || "").replace(/[^0-9]/g, ""),
          representative_name: String(fd.get("representative_name") || "").trim(),
          transfer_contract_sha256: transfer,
          spv_certificate_sha256: spvCert,
        });
      }}
    >
      <h2>6. {t("wizard.step.spv")}</h2>
      <Field id="supply" label={t("wizard.field.supply")}>
        <div className="ds-affix">
          <input id="supply" name="supply" className="ds-input num" type="number" min="1" step="1" required defaultValue={d.max_supply_tokens || ""} disabled={!editable} />
          <span>{t("ops.dossier.unit.token")}</span>
        </div>
      </Field>
      <div className="ds-grid2">
        <Field id="spv_name" label={t("wizard.field.spvName")}>
          <input id="spv_name" name="spv_name" className="ds-input" required defaultValue={d.spv?.name ?? ""} disabled={!editable} />
        </Field>
        <Field id="enterprise_code" label={t("wizard.field.enterpriseCode")}>
          <input id="enterprise_code" name="enterprise_code" className="ds-input num" required defaultValue={d.spv?.enterprise_code ?? ""} disabled={!editable} />
        </Field>
        <Field id="charter_capital_raw" label={t("wizard.field.charterCapital")}>
          <input id="charter_capital_raw" name="charter_capital_raw" className="ds-input num" inputMode="numeric" pattern="^[0-9]*$" defaultValue={d.spv?.charter_capital_raw ?? ""} disabled={!editable} />
        </Field>
        <Field id="representative_name" label={t("wizard.field.representative")}>
          <input id="representative_name" name="representative_name" className="ds-input" required defaultValue={d.spv?.representative_name ?? ""} disabled={!editable} />
        </Field>
      </div>
      <Field id="registered_address" label={t("wizard.field.spvAddress")}>
        <input id="registered_address" name="registered_address" className="ds-input" defaultValue={d.spv?.registered_address ?? ""} disabled={!editable} />
      </Field>
      <Field id="wallet_address" label={t("wizard.field.spvWallet")}>
        <input id="wallet_address" name="wallet_address" className="ds-input ds-hash" pattern="^(0x[0-9a-fA-F]{40})?$" defaultValue={d.spv?.wallet_address ?? defaultWallet} disabled={!editable} />
      </Field>
      {[
        { label: t("wizard.field.charter"), value: charter, set: setCharter },
        { label: t("wizard.field.transfer"), value: transfer, set: setTransfer },
        { label: t("wizard.field.spvCert"), value: spvCert, set: setSpvCert },
      ].map((item) => (
        <div className="ds-drop" key={item.label}>
          <div>
            <strong>{item.label}</strong>
            <p className="ds-faint ds-hash">{item.value || t("wizard.cert.scanHint")}</p>
          </div>
          {editable && (
            <label className="ds-btn ds-btn-secondary">
              {t("wizard.chooseFile")}
              <input
                type="file"
                className="sr-only"
                accept=".pdf,image/*"
                onChange={async (e) => {
                  const f = e.target.files?.[0];
                  if (!f) return;
                  try {
                    item.set(await sha256File(f));
                  } catch (err) {
                    onFail(err);
                  }
                }}
              />
            </label>
          )}
        </div>
      ))}
      {editable && (
        <div className="ds-wizard-foot">
          <Button variant="secondary" onClick={onPrev}>
            {t("wizard.prev")}
          </Button>
          <span className="ds-faint">6 / 7</span>
          <Button type="submit" variant="primary" disabled={busy}>
            {busy ? t("wizard.saving") : t("wizard.saveNext")}
          </Button>
        </div>
      )}
    </form>
  );
}

function StepTerms({
  d,
  editable,
  busy,
  onPrev,
  onSave,
}: {
  d: Dossier;
  editable: boolean;
  busy: boolean;
  onPrev: () => void;
  onSave: (terms: TermsDraft, yieldBps: number) => void;
}) {
  const { t, lang } = useLanguage();
  const dtLang = lang === "en" ? "en-US" : "vi-VN";
  const td = d.terms_draft ?? {};
  const defaults = useMemo(() => {
    const now = new Date(Date.now() + 10 * 60 * 1000);
    const close = new Date(Date.now() + 14 * 86400 * 1000);
    return {
      opens: utcToLocalInput(td.opens_at ?? now.toISOString()),
      closes: utcToLocalInput(td.closes_at ?? close.toISOString()),
    };
  }, [td.opens_at, td.closes_at]);
  const existing = draftOffering(d) ?? liveOffering(d);
  if (existing && !editable) {
    return (
      <div className="ds-stack">
        <h2>7. {t("wizard.step.terms")}</h2>
        <TermsSummary o={existing} />
      </div>
    );
  }
  return (
    <form
      className="ds-stack"
      onSubmit={(e) => {
        e.preventDefault();
        const fd = new FormData(e.currentTarget);
        const v = (k: string) => Number(fd.get(k) || 0);
        onSave(
          {
            price_raw: String(Math.round(v("price") * 1e6)),
            soft_cap_tokens: v("soft"),
            hard_cap_tokens: v("hard"),
            min_purchase_tokens: v("min") || 1,
            tier1_max_tokens: v("tier1"),
            tier2_max_tokens: v("tier2"),
            opens_at: localToUtcIso(String(fd.get("opens") || "")),
            closes_at: localToUtcIso(String(fd.get("closes") || "")),
            fee_bps: v("fee_bps"),
            retained_tokens: v("retained"),
            retained_lockup_days: v("lockup"),
            foreign_only: fd.get("foreign_only") === "on",
          },
          v("yield_bps"),
        );
      }}
    >
      <h2>7. {t("wizard.step.terms")}</h2>
      <p className="ds-muted">{t("wizard.terms.defaultPrice")}</p>
      <div className="ds-grid3">
        <Field id="price" label={t("wizard.field.price")}>
          <div className="ds-affix">
            <input id="price" name="price" className="ds-input num" type="number" min="0.01" step="0.01" required defaultValue={td.price_raw ? Number(td.price_raw) / 1e6 : DEFAULT_PRICE_MUSDC} disabled={!editable} />
            <span>mUSDC</span>
          </div>
        </Field>
        <Field id="soft" label={t("ops.dossier.field.softCap")}>
          <input id="soft" name="soft" className="ds-input num" type="number" min="1" required defaultValue={td.soft_cap_tokens ?? ""} disabled={!editable} />
        </Field>
        <Field id="hard" label={t("ops.dossier.field.hardCap")}>
          <input id="hard" name="hard" className="ds-input num" type="number" min="1" required defaultValue={td.hard_cap_tokens ?? ""} disabled={!editable} />
        </Field>
        <Field id="min" label={t("wizard.field.minBuy")}>
          <input id="min" name="min" className="ds-input num" type="number" min="1" defaultValue={td.min_purchase_tokens ?? 1} disabled={!editable} />
        </Field>
        <Field id="tier1" label={t("wizard.field.tier1")}>
          <input id="tier1" name="tier1" className="ds-input num" type="number" min="0" required defaultValue={td.tier1_max_tokens ?? ""} disabled={!editable} />
        </Field>
        <Field id="tier2" label={t("wizard.field.tier2")}>
          <input id="tier2" name="tier2" className="ds-input num" type="number" min="0" required defaultValue={td.tier2_max_tokens ?? ""} disabled={!editable} />
        </Field>
        <Field id="opens" label={t("wizard.field.opens")} hint={t("wizard.field.dtHint")}>
          <input id="opens" name="opens" className="ds-input" type="datetime-local" lang={dtLang} required defaultValue={defaults.opens} disabled={!editable} />
        </Field>
        <Field id="closes" label={t("wizard.field.closes")} hint={t("wizard.field.dtHint")}>
          <input id="closes" name="closes" className="ds-input" type="datetime-local" lang={dtLang} required defaultValue={defaults.closes} disabled={!editable} />
        </Field>
        <Field id="fee_bps" label={t("wizard.field.fee")}>
          <input id="fee_bps" name="fee_bps" className="ds-input num" type="number" min="0" max="1000" defaultValue={td.fee_bps ?? 150} disabled={!editable} />
        </Field>
        <Field id="retained" label={t("wizard.field.retained")}>
          <input id="retained" name="retained" className="ds-input num" type="number" min="0" defaultValue={td.retained_tokens ?? 0} disabled={!editable} />
        </Field>
        <Field id="lockup" label={t("wizard.field.lockup")}>
          <input id="lockup" name="lockup" className="ds-input num" type="number" min="0" defaultValue={td.retained_lockup_days ?? 365} disabled={!editable} />
        </Field>
        <Field id="yield_bps" label={t("wizard.field.yield")}>
          <input id="yield_bps" name="yield_bps" className="ds-input num" type="number" min="0" max="100000" defaultValue={d.expected_yield_bps ?? 0} disabled={!editable} />
        </Field>
      </div>
      <label className="ds-checkrow">
        <input type="checkbox" name="foreign_only" defaultChecked={!!td.foreign_only} disabled={!editable} />
        <span>{t("wizard.field.nq05")}</span>
      </label>
      {editable && (
        <div className="ds-wizard-foot">
          <Button variant="secondary" onClick={onPrev}>
            {t("wizard.prev")}
          </Button>
          <span className="ds-faint">7 / 7</span>
          <Button type="submit" variant="primary" disabled={busy}>
            {busy ? t("wizard.saving") : t("wizard.saveTerms")}
          </Button>
        </div>
      )}
    </form>
  );
}

function TermsSummary({ o }: { o: WfOffering }) {
  const { t } = useLanguage();
  return (
    <dl className="ds-dl">
      <dt>{t("ops.dossier.terms.status")}</dt>
      <dd>
        <OfferingStateTag state={o.state} />
      </dd>
      <dt>{t("ops.dossier.terms.price")}</dt>
      <dd className="num">{t("ops.dossier.terms.priceVal", { price: musdc(o.price_raw) })}</dd>
      <dt>{t("ops.dossier.terms.caps")}</dt>
      <dd className="num">
        {t("ops.dossier.terms.capsVal", { soft: n0(o.soft_cap_tokens), hard: n0(o.hard_cap_tokens) })}
      </dd>
      <dt>{t("ops.dossier.terms.window")}</dt>
      <dd>
        {t("ops.dossier.terms.windowVal", { start: isoTime(o.opens_at), end: isoTime(o.closes_at) })}
      </dd>
    </dl>
  );
}

function ReviewPanel({
  d,
  reload,
  act,
  busy,
  notify,
}: {
  d: Dossier;
  reload: () => Promise<Dossier>;
  act: (key: string, fn: () => Promise<void>) => void;
  busy: string | null;
  notify: (msg: string) => void;
}) {
  const { role } = useShell();
  const { t, lang } = useLanguage();
  const dtLang = lang === "en" ? "en-US" : "vi-VN";
  const canReview = role === "compliance" && d.state === "legal_review";
  const [checks, setChecks] = useState<Record<string, boolean>>(
    Object.fromEntries(LEGAL_ITEMS.map((i) => [i.key, !!d.legal_checklist?.[i.key]?.passed])),
  );
  const [notes, setNotes] = useState<Record<string, string>>(
    Object.fromEntries(LEGAL_ITEMS.map((i) => [i.key, d.legal_checklist?.[i.key]?.note ?? ""])),
  );
  const [reason, setReason] = useState("");
  const [code, setCode] = useState("");
  const moves = d.allowed_transitions.filter((x) => x !== "offering");
  const photos = (d.documents ?? []).filter((x) => x.kind === "photo");
  const inspections = (d.documents ?? []).filter((x) => x.kind === "inspection");
  const otherDocs = (d.documents ?? []).filter((x) => x.kind !== "photo" && x.kind !== "inspection");
  const td = d.terms_draft ?? {};
  const subtypeLabel = t(
    `ops.dossier.subtype.${d.subtype}`,
    SUBTYPES.find((s) => s.value === d.subtype)?.label ?? d.subtype,
  );

  return (
    <div className="ds-split">
      <div className="ds-stack">
        <section className="ds-panel" aria-labelledby="facts">
          <div className="ds-panel-head">
            <h2 id="facts">{t("wizard.review.fullDossier")}</h2>
          </div>
          <div className="ds-panel-body ds-stack">
            <dl className="ds-dl">
              <dt>{t("ops.dossier.review.step1")}</dt>
              <dd>
                {t("ops.dossier.review.areaDetail", {
                  type: subtypeLabel,
                  area: n0(d.area_m2),
                  land: n0(d.land_area_m2),
                  floor: n0(d.floor_area_m2),
                })}
              </dd>
              <dt>{t("ops.dossier.review.address")}</dt>
              <dd>{[d.address, d.commune, d.province].filter(Boolean).join(", ") || "—"}</dd>
              <dt>{t("ops.dossier.review.condition")}</dt>
              <dd>
                {[
                  d.condition,
                  d.year_built ? t("ops.dossier.review.yearBuilt", { year: d.year_built }) : "",
                  d.floors != null ? t("ops.dossier.review.floors", { count: d.floors }) : "",
                ]
                  .filter(Boolean)
                  .join(" · ") || "—"}
              </dd>
              <dt>{t("ops.dossier.review.step2")}</dt>
              <dd className="num">
                {d.certificate_no || "—"}{" "}
                {d.certificate_issue_no ? t("ops.dossier.review.issueNo", { no: d.certificate_issue_no }) : ""}
                {d.certificate_sha256 && (
                  <details className="mt-1 text-xs text-[var(--muted)]">
                    <summary className="cursor-pointer">{t("ops.techDetails")}</summary>
                    <div className="ds-hash break-all">{d.certificate_sha256}</div>
                  </details>
                )}
              </dd>
              <dt>{t("ops.dossier.review.parcel")}</dt>
              <dd>
                {[
                  d.parcel_no && t("ops.dossier.review.parcelNo", { no: d.parcel_no }),
                  d.map_sheet && t("ops.dossier.review.mapSheet", { no: d.map_sheet }),
                  d.land_purpose,
                  d.land_term,
                  d.ownership_form,
                ]
                  .filter(Boolean)
                  .join(" · ") || "—"}
              </dd>
              <dt>{t("ops.dossier.review.owner")}</dt>
              <dd>{d.owner_name || "—"}</dd>
              <dt>{t("ops.dossier.review.step3")}</dt>
              <dd>
                {OWNER_LEGAL_ITEMS.filter((i) => d.owner_legal?.[i.key])
                  .map((i) => t(`ops.dossier.ownerLegal.${i.key}`, i.label))
                  .join("; ") || t("ops.dossier.review.noneChecked")}
              </dd>
              <dt>{t("ops.dossier.review.step4")}</dt>
              <dd className="num">
                {t("ops.dossier.review.mediaSummary", { photos: photos.length, inspections: inspections.length })}
                {otherDocs.length ? t("ops.dossier.review.otherDocs", { count: otherDocs.length }) : ""}
                {(d.documents ?? []).length > 0 && (
                  <ul className="ds-stack" style={{ gap: 4, marginTop: 6 }}>
                    {(d.documents ?? []).map((doc) => (
                      <li key={doc.id} className="text-xs">
                        <strong>[{t(`ops.dossier.docKind.${doc.kind}`, doc.kind)}]</strong> {doc.filename}{" "}
                        <span className="ds-hash">({doc.sha256.slice(0, 12)}…)</span>
                      </li>
                    ))}
                  </ul>
                )}
              </dd>
              <dt>{t("ops.dossier.review.step5")}</dt>
              <dd>
                <div className="num">
                  {t("ops.dossier.review.aiEst", {
                    val: d.ai_valuation_raw ? `${musdc(d.ai_valuation_raw)} mUSDC` : "—",
                  })}
                </div>
                {(d.appraisals ?? []).length === 0 ? (
                  t("ops.dossier.review.noReports")
                ) : (
                  <ul className="ds-stack" style={{ gap: 4, marginTop: 4 }}>
                    {(d.appraisals ?? []).map((a, idx) => (
                      <li key={idx} className="text-xs">
                        <strong>{a.appraiser}</strong>: <span className="num">{musdc(a.value_raw)} mUSDC</span>
                        {a.valid_until ? t("ops.dossier.review.validUntil", { date: isoTime(a.valid_until) }) : ""}
                        <details className="mt-0.5 text-[var(--muted)]">
                          <summary className="cursor-pointer">{t("ops.techDetails")}</summary>
                          <div className="ds-hash">
                            {t("ops.dossier.review.reportProof", {
                              report: `${a.report_sha256.slice(0, 16)}…`,
                              sig: `${a.signature.slice(0, 18)}…`,
                            })}
                          </div>
                        </details>
                      </li>
                    ))}
                  </ul>
                )}
              </dd>
              <dt>{t("ops.dossier.review.step6")}</dt>
              <dd>
                <div className="num">
                  {n0(d.max_supply_tokens)} {t("ops.dossier.unit.token")}
                </div>
                {d.spv ? (
                  <div className="text-xs">
                    {t("ops.dossier.review.spvSummary", {
                      name: d.spv.name,
                      code: d.spv.enterprise_code || "—",
                      rep: d.spv.representative_name || "—",
                    })}
                    {d.spv.wallet_address && (
                      <div className="ds-muted">
                        {t("ops.dossier.review.spvWalletLabel")}:{" "}
                        <span className="ds-hash">{shortAddr(d.spv.wallet_address)}</span>
                      </div>
                    )}
                  </div>
                ) : (
                  t("ops.dossier.review.notSet")
                )}
              </dd>
              <dt>{t("ops.dossier.review.step7")}</dt>
              <dd className="num">
                {t("ops.dossier.review.termsLine", {
                  price: musdc(td.price_raw ?? String(DEFAULT_PRICE_MUSDC * 1e6)),
                  soft: n0(td.soft_cap_tokens),
                  hard: n0(td.hard_cap_tokens),
                  t1: n0(td.tier1_max_tokens),
                  t2: n0(td.tier2_max_tokens),
                  foreign: td.foreign_only ? t("ops.dossier.review.on") : t("ops.dossier.review.off"),
                })}
              </dd>
            </dl>
          </div>
        </section>
        <form
          className="ds-panel"
          aria-labelledby="legal"
          onSubmit={(e) => {
            e.preventDefault();
            const fd = new FormData(e.currentTarget);
            const until = String(fd.get("valid_until") || "");
            act("legal", async () => {
              await api.putLegalReview(d.id, {
                legal_checklist: Object.fromEntries(LEGAL_ITEMS.map((i) => [i.key, { passed: checks[i.key], note: notes[i.key] }])),
                valuation_raw: fd.get("valuation") ? String(Math.round(Number(fd.get("valuation")) * 1e6)) : undefined,
                valuation_valid_until: until ? localToUtcIso(until) : undefined,
                spv_status: d.spv ? (fd.get("spv_registered") === "on" ? "registered" : "pending") : undefined,
              });
              await reload();
              notify(t("ops.dossier.review.legalSaved"));
            });
          }}
        >
          <div className="ds-panel-head">
            <h2 id="legal">{t("ops.dossier.review.legalTitle")}</h2>
            {!canReview && <span className="ds-faint">{t("ops.dossier.review.legalLocked")}</span>}
          </div>
          <div className="ds-panel-body ds-stack">
            <ul className="ds-check" aria-label={t("ops.dossier.review.legalAria")}>
              {LEGAL_ITEMS.map((i) => {
                const label = t(`ops.dossier.legalItem.${i.key}`, i.label);
                return (
                  <li key={i.key} style={{ gridTemplateColumns: "28px 1fr 220px", alignItems: "center" }}>
                    <input
                      type="checkbox"
                      id={`chk-${i.key}`}
                      checked={checks[i.key]}
                      disabled={!canReview}
                      onChange={(e) => setChecks({ ...checks, [i.key]: e.target.checked })}
                      style={{ width: 16, height: 16, accentColor: "var(--ds-jade)" }}
                    />
                    <label htmlFor={`chk-${i.key}`}>{label}</label>
                    <input
                      className="ds-input"
                      aria-label={t("ops.dossier.review.noteAria", { label })}
                      placeholder={t("ops.dossier.review.notePh")}
                      value={notes[i.key]}
                      disabled={!canReview}
                      onChange={(e) => setNotes({ ...notes, [i.key]: e.target.value })}
                    />
                  </li>
                );
              })}
            </ul>
            <div className="ds-grid2">
              <Field id="valuation" label={t("ops.dossier.review.indepVal")}>
                <div className="ds-affix">
                  <input id="valuation" name="valuation" className="ds-input num" type="number" min="1" step="1" defaultValue={d.valuation_raw ? Number(d.valuation_raw) / 1e6 : ""} disabled={!canReview} />
                  <span>mUSDC</span>
                </div>
              </Field>
              <Field id="valid_until" label={t("ops.dossier.review.certValidUntil")} hint={t("wizard.field.dtHint")}>
                <input id="valid_until" name="valid_until" className="ds-input" type="datetime-local" lang={dtLang} defaultValue={utcToLocalInput(d.valuation_valid_until)} disabled={!canReview} />
              </Field>
            </div>
            <label className="ds-checkrow">
              <input type="checkbox" name="spv_registered" defaultChecked={d.spv?.status === "registered"} disabled={!canReview || !d.spv} />
              <span>{t("ops.dossier.review.spvVerified")}</span>
            </label>
            {canReview && (
              <div>
                <Button type="submit" variant="secondary" disabled={busy === "legal"}>
                  {busy === "legal" ? t("ops.common.saving") : t("ops.dossier.review.saveLegal")}
                </Button>
              </div>
            )}
          </div>
        </form>
      </div>
      <aside className="ds-panel ds-sticky" aria-labelledby="decide">
        <div className="ds-panel-head">
          <h2 id="decide">{t("ops.dossier.review.decideTitle")}</h2>
          <AssetStateTag state={d.state} />
        </div>
        <div className="ds-panel-body ds-stack">
          {moves.length === 0 ? (
            <p className="ds-muted">{t("ops.dossier.review.noMoves")}</p>
          ) : (
            <>
              {moves.some((m) => NEEDS_REASON.has(m)) && (
                <Field id="reason" label={t("ops.dossier.review.reason")}>
                  <textarea id="reason" className="ds-textarea" value={reason} onChange={(e) => setReason(e.target.value)} />
                </Field>
              )}
              {moves.some((m) => NEEDS_REASON_CODE.has(m)) && (
                <Field id="code" label={t("ops.dossier.review.rejectCode")}>
                  <input id="code" className="ds-input num" value={code} onChange={(e) => setCode(e.target.value)} />
                </Field>
              )}
              {moves.map((to) => {
                const moveLabel =
                  to === "legal_review" && d.state === "listing_review"
                    ? t("ops.dossier.move.returnLegal")
                    : t(`ops.dossier.move.${to}`, MOVE_LABEL[to] ?? to);
                return (
                  <Button
                    key={to}
                    block
                    variant={
                      to === "rejected"
                        ? "danger"
                        : NEEDS_REASON.has(to) || (to === "legal_review" && d.state === "listing_review")
                          ? "secondary"
                          : "primary"
                    }
                    disabled={
                      busy === `move-${to}` ||
                      (NEEDS_REASON.has(to) && !reason.trim()) ||
                      (NEEDS_REASON_CODE.has(to) && !code.trim())
                    }
                    onClick={() =>
                      (to !== "rejected" || window.confirm(t("ops.dossier.review.rejectConfirm"))) &&
                      act(`move-${to}`, async () => {
                        await api.moveDossier(d.id, { to, reason: reason.trim(), reason_code: code.trim() });
                        await reload();
                        setReason("");
                        setCode("");
                        notify(t("ops.dossier.review.movedOk", { label: moveLabel }));
                      })
                    }
                  >
                    {moveLabel}
                  </Button>
                );
              })}
            </>
          )}
        </div>
      </aside>
    </div>
  );
}

function DossierFallback() {
  const { t } = useLanguage();
  return <p className="ds-empty">{t("ops.common.loading")}</p>;
}

export default function Page() {
  return (
    <AppShell allow={["issuer", "compliance", "admin", "appraiser", "auditor"]}>
      <Suspense fallback={<DossierFallback />}>
        <DossierPage />
      </Suspense>
    </AppShell>
  );
}
