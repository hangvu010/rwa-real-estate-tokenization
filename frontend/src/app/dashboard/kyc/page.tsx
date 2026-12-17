"use client";

import Link from "next/link";
import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { LinkedWalletsPanel } from "@/components/LinkedWalletsPanel";
import { Button, Field } from "@/components/ds/primitives";
import { PageHead } from "@/components/ds/workflow";
import { useLanguage, type TranslateParams } from "@/context/LanguageContext";
import {
  api,
  type KycOnboarding,
  type KycQuestionnaireAnswers,
  type OcrExtraction,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { shortAddr } from "@/lib/format";
import { useBusy } from "@/lib/useData";

type TFn = (key: string, paramsOrFallback?: string | TranslateParams, fallback?: string) => string;

const STEPS = [
  { key: "profile", titleKey: "comp.kyc.step.profile", hintKey: "comp.kyc.hint.profile" },
  { key: "documents", titleKey: "comp.kyc.step.documents", hintKey: "comp.kyc.hint.documents" },
  { key: "selfie", titleKey: "comp.kyc.step.selfie", hintKey: "comp.kyc.hint.selfie" },
  { key: "questionnaire", titleKey: "comp.kyc.step.questionnaire", hintKey: "comp.kyc.hint.questionnaire" },
  { key: "wallet", titleKey: "comp.kyc.step.wallet", hintKey: "comp.kyc.hint.wallet" },
] as const;

type StepKey = (typeof STEPS)[number]["key"];

const EMPTY_Q: KycQuestionnaireAnswers = {
  experience: "",
  risk_tolerance: "",
  source_of_funds: "",
  annual_income: "",
  professional: false,
  understands_rwa_risks: false,
};

function tierLabel(tier: number, t: TFn) {
  if (tier === 2) return t("comp.kyc.tier.2");
  if (tier === 1) return t("comp.kyc.tier.1");
  return t("comp.kyc.tier.none");
}

function residencyLabel(code: number | null | undefined, t: TFn) {
  if (code == null) return t("comp.kyc.residency.none");
  if (code === 704) return t("comp.kyc.residency.vn");
  if (code === 0) return t("comp.kyc.residency.foreign");
  return String(code);
}

function kycStatusLabel(status: string, t: TFn): string {
  const keys: Record<string, string> = {
    approved: "comp.kyc.status.approved",
    pending: "comp.kyc.status.pending",
    rejected: "comp.kyc.status.rejected",
    expired: "comp.kyc.status.expired",
    revoked: "comp.kyc.status.revoked",
    removed: "comp.kyc.status.removed",
    none: "comp.kyc.status.none",
  };
  return keys[status] ? t(keys[status]) : status;
}

function ClaimsBar({ claims, t, lang }: { claims: KycOnboarding["claims"]; t: TFn; lang: string }) {
  const locale = lang === "en" ? "en-US" : "vi-VN";
  const items = [
    {
      label: t("comp.kyc.claim.kyc"),
      ok: claims.kyc || claims.kyc_status === "approved",
      value: kycStatusLabel(claims.kyc_status || (claims.verified ? "approved" : "none"), t),
    },
    { label: t("comp.kyc.claim.tier"), ok: claims.tier > 0, value: tierLabel(claims.tier, t) },
    {
      label: t("comp.kyc.claim.residency"),
      ok: claims.residency != null,
      value: residencyLabel(claims.residency, t),
    },
    {
      label: t("comp.kyc.claim.expires"),
      ok: Boolean(claims.expires_at),
      value: claims.expires_at ? new Date(claims.expires_at).toLocaleDateString(locale) : "—",
    },
  ];
  return (
    <section className="ds-panel" aria-label={t("comp.kyc.claimsAria")}>
      <div className="ds-panel-head">
        <h2 style={{ fontSize: 16, fontWeight: 600 }}>{t("comp.kyc.claimsTitle")}</h2>
      </div>
      <div className="ds-panel-body">
        <div className="ds-track" role="img" aria-label={t("comp.kyc.claimsAria")}>
          {items.map((it) => (
            <i key={it.label} className={it.ok ? "done" : ""} title={`${it.label}: ${it.value}`} />
          ))}
        </div>
        <dl className="ds-figures" style={{ marginTop: 16 }}>
          {items.map((it) => (
            <div key={it.label}>
              <dt>{it.label}</dt>
              <dd style={{ fontSize: 14 }}>{it.value}</dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}

function KycWizardPage() {
  const { t, lang } = useLanguage();
  const { user } = useAuth();
  const { notify, fail } = useShell();
  const { busy, run } = useBusy();
  const [data, setData] = useState<KycOnboarding | null>(null);
  const [step, setStep] = useState(1);
  const [ocr, setOcr] = useState<OcrExtraction | null>(null);
  const [fullName, setFullName] = useState("");
  const [idNumber, setIdNumber] = useState("");
  const [answers, setAnswers] = useState<KycQuestionnaireAnswers>(EMPTY_Q);
  const [selfiePreview, setSelfiePreview] = useState<string | null>(null);
  const [hasFrontFile, setHasFrontFile] = useState(false);
  const frontRef = useRef<HTMLInputElement>(null);
  const backRef = useRef<HTMLInputElement>(null);
  const selfieRef = useRef<HTMLInputElement>(null);

  const reload = async () => {
    const row = await api.kycOnboarding();
    setData(row);
    if (row.steps.profile.full_name) setFullName(row.steps.profile.full_name);
    const q = row.steps.questionnaire.answers;
    if (q && typeof q === "object") {
      setAnswers({ ...EMPTY_Q, ...(q as Partial<KycQuestionnaireAnswers>) });
    }
    return row;
  };

  useEffect(() => {
    void run("load", async () => {
      try {
        const row = await reload();
        const keys: StepKey[] = ["profile", "documents", "selfie", "questionnaire", "wallet"];
        const first = keys.findIndex((k) => !row.steps[k].done);
        setStep(row.status === "rejected" ? 1 : (first >= 0 ? first + 1 : 5));
      } catch (err) {
        fail(err);
      }
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    return () => {
      if (selfiePreview) URL.revokeObjectURL(selfiePreview);
    };
  }, [selfiePreview]);

  const expiresMs = data?.claims.expires_at ? new Date(data.claims.expires_at).getTime() : NaN;
  const isClaimExpired =
    data?.claims.kyc_status === "expired" ||
    data?.claims.kyc_status === "revoked" ||
    (Number.isFinite(expiresMs) && expiresMs <= Date.now());
  const lockedBy30Day = Boolean(data?.locked_until && new Date(data.locked_until).getTime() > Date.now());
  const locked =
    lockedBy30Day ||
    data?.status === "pending" ||
    (!isClaimExpired && (data?.status === "approved" || (data?.claims.verified && data?.claims.kyc_status === "approved")));
  const stepMeta = STEPS[step - 1];
  const doneCount = useMemo(() => {
    if (!data) return 0;
    return STEPS.filter((s) => data.steps[s.key].done).length;
  }, [data]);

  function onSaveProfile(e: FormEvent) {
    e.preventDefault();
    void run("profile", async () => {
      try {
        const row = await api.saveKycProfile({ full_name: fullName, id_number: idNumber });
        setData(row);
        notify(t("comp.kyc.notify.profile"));
        setStep(2);
      } catch (err) {
        fail(err);
      }
    });
  }

  function onSaveDocuments(e: FormEvent) {
    e.preventDefault();
    void run("documents", async () => {
      try {
        if (data?.steps.documents.done && data.steps.documents.ocr_extraction_id && !ocr) {
          setStep(3);
          return;
        }
        let extraction = ocr;
        if (!extraction) {
          const front = frontRef.current?.files?.[0];
          const back = backRef.current?.files?.[0];
          if (!front) throw new Error(t("comp.kyc.err.front"));
          extraction = await api.ocrKyc(front, back || undefined);
          setOcr(extraction);
          if (extraction.fields.full_name) setFullName(String(extraction.fields.full_name));
          if (extraction.fields.id_number) setIdNumber(String(extraction.fields.id_number));
        }
        const row = await api.saveKycDocuments({ ocr_extraction_id: extraction.id });
        setData(row);
        notify(t("comp.kyc.notify.documents"));
        setStep(3);
      } catch (err) {
        fail(err);
      }
    });
  }

  function onSaveSelfie(e: FormEvent) {
    e.preventDefault();
    void run("selfie", async () => {
      try {
        const file = selfieRef.current?.files?.[0];
        if (!file && data?.steps.selfie.done) {
          setStep(4);
          return;
        }
        if (!file) throw new Error(t("comp.kyc.err.selfie"));
        const row = await api.uploadKycSelfie(file);
        setData(row);
        notify(t("comp.kyc.notify.selfie"));
        setStep(4);
      } catch (err) {
        fail(err);
      }
    });
  }

  function onSaveQuestionnaire(e: FormEvent) {
    e.preventDefault();
    void run("questionnaire", async () => {
      try {
        const row = await api.saveKycQuestionnaire(answers);
        setData(row);
        notify(t("comp.kyc.notify.questionnaire"));
        setStep(5);
      } catch (err) {
        fail(err);
      }
    });
  }

  function onSubmit() {
    void run("submit", async () => {
      try {
        await api.submitKycOnboarding();
        notify(t("comp.kyc.notify.submitted"));
        await reload();
      } catch (err) {
        fail(err);
      }
    });
  }

  if (!user) return null;

  return (
    <>
      <PageHead title={t("comp.kyc.title")} />
      {data && <ClaimsBar claims={data.claims} t={t} lang={lang} />}

      <section className="ds-panel" style={{ marginTop: 24 }} aria-label={t("comp.kyc.stepsAria")}>
        <div className="ds-panel-body ds-stack">
          <div className="ds-track" role="img" aria-label={`${doneCount}/5`}>
            {STEPS.map((s, i) => (
              <i
                key={s.key}
                className={data?.steps[s.key].done ? "done" : i + 1 === step ? "now" : ""}
              />
            ))}
          </div>
          <div className="ds-filter" role="group" aria-label={t("comp.kyc.stepsAria")}>
            {STEPS.map((s, i) => (
              <button
                key={s.key}
                type="button"
                aria-pressed={step === i + 1}
                onClick={() => setStep(i + 1)}
              >
                {t(s.titleKey)}
                {data?.steps[s.key].done ? <span className="num">✓</span> : <span className="num">{i + 1}</span>}
              </button>
            ))}
          </div>

          {data?.status === "rejected" && !lockedBy30Day && (
            <div className="ds-err-box">
              {t("comp.kyc.rejectedBanner")}
              {data.rejection_count ? ` (${data.rejection_count}/3)` : ""}
            </div>
          )}

          {lockedBy30Day && (
            <div className="ds-err-box">{t("comp.kyc.lockedRejectedLimit")}</div>
          )}

          <div>
            <h2 style={{ fontSize: 18, marginBottom: 4 }}>{t(stepMeta.titleKey)}</h2>
            <p className="ds-muted" style={{ marginBottom: 16 }}>
              {t(stepMeta.hintKey)}
            </p>

            {locked && !lockedBy30Day && (
              <p className="ds-empty" style={{ marginBottom: 16 }}>
                {data?.status === "pending" ? t("comp.kyc.lockedPending") : t("comp.kyc.lockedDone")}
              </p>
            )}

            {!locked && step === 1 && (
              <form className="grid gap-3" onSubmit={onSaveProfile} style={{ maxWidth: 480 }}>
                <Field id="kyc-full-name" label={t("comp.kyc.field.fullName")}>
                  <input
                    id="kyc-full-name"
                    className="ds-input"
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    required
                  />
                </Field>
                <Field
                  id="kyc-id-number"
                  label={t("comp.kyc.field.idNumber")}
                  hint={
                    data?.steps.profile.id_masked
                      ? `${t("comp.kyc.savedMasked")}: ${data.steps.profile.id_masked}`
                      : undefined
                  }
                >
                  <input
                    id="kyc-id-number"
                    className="ds-input"
                    value={idNumber}
                    placeholder={data?.steps.profile.id_masked || ""}
                    onChange={(e) => setIdNumber(e.target.value)}
                    required
                    inputMode="numeric"
                  />
                </Field>
                <Button variant="primary" type="submit" disabled={busy === "profile"}>
                  {busy === "profile" ? t("admin.saving") : t("comp.kyc.saveNext")}
                </Button>
              </form>
            )}

            {!locked && step === 2 && (
              <form className="grid gap-3" onSubmit={onSaveDocuments} style={{ maxWidth: 480 }}>
                <p className="ds-muted" style={{ fontSize: 13 }}>
                  {t("comp.kyc.scanHint")}
                </p>
                <Field id="kyc-front" label={t("comp.kyc.field.front")}>
                  <input
                    id="kyc-front"
                    className="ds-input"
                    ref={frontRef}
                    type="file"
                    accept="image/*"
                    onChange={(e) => {
                      setHasFrontFile(Boolean(e.target.files?.[0]));
                      setOcr(null);
                    }}
                  />
                </Field>
                <Field id="kyc-back" label={t("comp.kyc.field.back")}>
                  <input
                    id="kyc-back"
                    className="ds-input"
                    ref={backRef}
                    type="file"
                    accept="image/*"
                    onChange={() => setOcr(null)}
                  />
                </Field>
                {ocr && (
                  <div className="ds-muted" style={{ fontSize: 12 }}>
                    <div>{t("comp.kyc.scanConfidence", { pct: ocr.confidence.toFixed(0) })}</div>
                    <details style={{ marginTop: 4 }}>
                      <summary style={{ cursor: "pointer" }}>{t("admin.techDetails")}</summary>
                      <div className="mono" style={{ marginTop: 2 }}>
                        {t("comp.kyc.scanTechMeta", { engine: ocr.engine, id: ocr.id })}
                      </div>
                    </details>
                  </div>
                )}
                <div className="flex flex-wrap gap-2">
                  <Button
                    type="button"
                    disabled={busy === "documents"}
                    onClick={() =>
                      void run("documents", async () => {
                        try {
                          const front = frontRef.current?.files?.[0];
                          const back = backRef.current?.files?.[0];
                          if (!front) throw new Error(t("comp.kyc.err.front"));
                          const res = await api.ocrKyc(front, back || undefined);
                          setOcr(res);
                          if (res.fields.full_name) setFullName(String(res.fields.full_name));
                          if (res.fields.id_number) setIdNumber(String(res.fields.id_number));
                          notify(t("comp.kyc.notify.scan"));
                        } catch (err) {
                          fail(err);
                        }
                      })
                    }
                  >
                    {t("comp.kyc.scanRun")}
                  </Button>
                  <Button
                    variant="primary"
                    type="submit"
                    disabled={busy === "documents" || (!ocr && !hasFrontFile && !data?.steps.documents.done)}
                  >
                    {t("comp.kyc.saveNext")}
                  </Button>
                </div>
              </form>
            )}

            {!locked && step === 3 && (
              <form className="grid gap-3" onSubmit={onSaveSelfie} style={{ maxWidth: 480 }}>
                <Field id="kyc-selfie" label={t("comp.kyc.field.selfie")}>
                  <input
                    id="kyc-selfie"
                    className="ds-input"
                    ref={selfieRef}
                    type="file"
                    accept="image/*"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (selfiePreview) URL.revokeObjectURL(selfiePreview);
                      setSelfiePreview(f ? URL.createObjectURL(f) : null);
                    }}
                  />
                </Field>
                {selfiePreview && (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={selfiePreview}
                    alt={t("comp.kyc.selfiePreviewAlt")}
                    style={{ maxWidth: 240, borderRadius: 8 }}
                  />
                )}
                {data?.steps.selfie.sha256 && (
                  <details className="ds-muted" style={{ fontSize: 11 }}>
                    <summary style={{ cursor: "pointer" }}>{t("admin.techDetails")}</summary>
                    <div className="mono" style={{ wordBreak: "break-all", marginTop: 2 }}>
                      {t("admin.docHash")}: {data.steps.selfie.sha256}
                    </div>
                  </details>
                )}
                <Button variant="primary" type="submit" disabled={busy === "selfie"}>
                  {busy === "selfie" ? t("admin.saving") : t("comp.kyc.saveNext")}
                </Button>
              </form>
            )}

            {!locked && step === 4 && (
              <form className="grid gap-3" onSubmit={onSaveQuestionnaire} style={{ maxWidth: 520 }}>
                <Field id="kyc-exp" label={t("comp.kyc.q.experience")}>
                  <select
                    id="kyc-exp"
                    className="ds-input"
                    value={answers.experience}
                    onChange={(e) => setAnswers((a) => ({ ...a, experience: e.target.value }))}
                    required
                  >
                    <option value="">{t("comp.kyc.q.choose")}</option>
                    <option value="none">{t("comp.kyc.q.exp.none")}</option>
                    <option value="beginner">{t("comp.kyc.q.exp.beginner")}</option>
                    <option value="intermediate">{t("comp.kyc.q.exp.intermediate")}</option>
                    <option value="advanced">{t("comp.kyc.q.exp.advanced")}</option>
                  </select>
                </Field>
                <Field id="kyc-risk" label={t("comp.kyc.q.risk")}>
                  <select
                    id="kyc-risk"
                    className="ds-input"
                    value={answers.risk_tolerance}
                    onChange={(e) => setAnswers((a) => ({ ...a, risk_tolerance: e.target.value }))}
                    required
                  >
                    <option value="">{t("comp.kyc.q.choose")}</option>
                    <option value="low">{t("comp.kyc.q.risk.low")}</option>
                    <option value="medium">{t("comp.kyc.q.risk.medium")}</option>
                    <option value="high">{t("comp.kyc.q.risk.high")}</option>
                  </select>
                </Field>
                <Field id="kyc-source" label={t("comp.kyc.q.source")}>
                  <select
                    id="kyc-source"
                    className="ds-input"
                    value={answers.source_of_funds}
                    onChange={(e) => setAnswers((a) => ({ ...a, source_of_funds: e.target.value }))}
                    required
                  >
                    <option value="">{t("comp.kyc.q.choose")}</option>
                    <option value="salary">{t("comp.kyc.q.src.salary")}</option>
                    <option value="savings">{t("comp.kyc.q.src.savings")}</option>
                    <option value="business">{t("comp.kyc.q.src.business")}</option>
                    <option value="other">{t("comp.kyc.q.src.other")}</option>
                  </select>
                </Field>
                <Field id="kyc-income" label={t("comp.kyc.q.income")}>
                  <select
                    id="kyc-income"
                    className="ds-input"
                    value={answers.annual_income}
                    onChange={(e) => setAnswers((a) => ({ ...a, annual_income: e.target.value }))}
                    required
                  >
                    <option value="">{t("comp.kyc.q.choose")}</option>
                    <option value="<100m">{t("comp.kyc.q.income.lt100m")}</option>
                    <option value="100-500m">{t("comp.kyc.q.income.100_500m")}</option>
                    <option value="500m-1b">{t("comp.kyc.q.income.500m_1b")}</option>
                    <option value=">1b">{t("comp.kyc.q.income.gt1b")}</option>
                  </select>
                </Field>
                <label className="flex items-center gap-2 text-[13px]">
                  <input
                    type="checkbox"
                    checked={answers.professional}
                    onChange={(e) => setAnswers((a) => ({ ...a, professional: e.target.checked }))}
                  />
                  {t("comp.kyc.q.professional")}
                </label>
                <label className="flex items-center gap-2 text-[13px]">
                  <input
                    type="checkbox"
                    checked={answers.understands_rwa_risks}
                    onChange={(e) => setAnswers((a) => ({ ...a, understands_rwa_risks: e.target.checked }))}
                    required
                  />
                  {t("comp.kyc.q.risks")}
                </label>
                <Button variant="primary" type="submit" disabled={busy === "questionnaire"}>
                  {t("comp.kyc.saveNext")}
                </Button>
              </form>
            )}

            {step === 5 && (
              <div className="grid gap-4" style={{ maxWidth: 560 }}>
                <p>
                  {t("comp.kyc.walletCurrent")}:{" "}
                  <span className="mono">{shortAddr(data?.steps.wallet.address || user.address)}</span>
                </p>
                <LinkedWalletsPanel compact />
                {!locked && (
                  <Button
                    variant="primary"
                    disabled={!data?.can_submit || busy === "submit"}
                    onClick={onSubmit}
                  >
                    {busy === "submit" ? t("comp.kyc.submitBusy") : t("comp.kyc.submit")}
                  </Button>
                )}
                {!data?.can_submit && !locked && (
                  <p className="ds-muted" style={{ fontSize: 13 }}>
                    {t("comp.kyc.submitHint")}
                  </p>
                )}
              </div>
            )}
          </div>
        </div>
      </section>

      <p style={{ marginTop: 16 }}>
        <Link className="ds-link" href="/dashboard/profile">
          {t("comp.kyc.backProfile")}
        </Link>
      </p>
    </>
  );
}

export default function Page() {
  return (
    <AppShell allow={["investor"]}>
      <KycWizardPage />
    </AppShell>
  );
}
