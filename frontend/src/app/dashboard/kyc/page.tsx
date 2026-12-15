"use client";

/*
 * P1-04 — Wizard KYC 5 bước cho nhà đầu tư:
 * hồ sơ → giấy tờ (OCR) → selfie → bảng hỏi → liên kết ví (placeholder P1-06).
 */
import Link from "next/link";
import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { AppShell, useShell } from "@/components/AppShell";
import { LinkedWalletsPanel } from "@/components/LinkedWalletsPanel";
import { Button, Field } from "@/components/ds/primitives";
import { PageHead } from "@/components/ds/workflow";
import { useLanguage } from "@/context/LanguageContext";
import {
  api,
  type KycOnboarding,
  type KycQuestionnaireAnswers,
  type OcrExtraction,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { shortAddr } from "@/lib/format";
import { useBusy } from "@/lib/useData";

const STEPS = [
  { key: "profile", titleKey: "kyc.step.profile", hintKey: "kyc.hint.profile" },
  { key: "documents", titleKey: "kyc.step.documents", hintKey: "kyc.hint.documents" },
  { key: "selfie", titleKey: "kyc.step.selfie", hintKey: "kyc.hint.selfie" },
  { key: "questionnaire", titleKey: "kyc.step.questionnaire", hintKey: "kyc.hint.questionnaire" },
  { key: "wallet", titleKey: "kyc.step.wallet", hintKey: "kyc.hint.wallet" },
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

function tierLabel(tier: number, t: (k: string, f?: string) => string) {
  if (tier === 2) return t("kyc.tier.2", "Bậc 2 — chuyên nghiệp");
  if (tier === 1) return t("kyc.tier.1", "Bậc 1 — phổ thông");
  return t("kyc.tier.none", "Chưa có bậc");
}

function residencyLabel(code: number | null | undefined, t: (k: string, f?: string) => string) {
  if (code == null) return t("kyc.residency.none", "Chưa ghi nhận");
  if (code === 704) return t("kyc.residency.vn", "Việt Nam (704)");
  if (code === 0) return t("kyc.residency.foreign", "Nước ngoài (chưa ghi mã)");
  return String(code);
}

function kycStatusLabel(status: string, t: (k: string, f?: string) => string): string {
  const labels: Record<string, [string, string]> = {
    approved: ["kyc.status.approved", "Đã duyệt"],
    pending: ["kyc.status.pending", "Chờ duyệt"],
    rejected: ["kyc.status.rejected", "Bị từ chối"],
    expired: ["kyc.status.expired", "Hết hạn"],
    revoked: ["kyc.status.revoked", "Đã thu hồi"],
    removed: ["kyc.status.removed", "Đã gỡ"],
    none: ["kyc.status.none", "Chưa đăng ký"],
  };
  const hit = labels[status];
  return hit ? t(hit[0], hit[1]) : status;
}

function ClaimsBar({ claims, t }: { claims: KycOnboarding["claims"]; t: (k: string, f?: string) => string }) {
  const items = [
    {
      label: t("kyc.claim.kyc", "KYC"),
      ok: claims.kyc || claims.kyc_status === "approved",
      value: kycStatusLabel(claims.kyc_status || (claims.verified ? "approved" : "none"), t),
    },
    { label: t("kyc.claim.tier", "Bậc"), ok: claims.tier > 0, value: tierLabel(claims.tier, t) },
    {
      label: t("kyc.claim.residency", "Cư trú"),
      ok: claims.residency != null,
      value: residencyLabel(claims.residency, t),
    },
    {
      label: t("kyc.claim.expires", "Hạn claim"),
      ok: Boolean(claims.expires_at),
      value: claims.expires_at ? new Date(claims.expires_at).toLocaleDateString() : "—",
    },
  ];
  return (
    <section className="ds-panel" aria-label={t("kyc.claimsAria", "Tiến độ cấp KYC và claim")}>
      <div className="ds-panel-head">
        <h2 style={{ fontSize: 16, fontWeight: 600 }}>
          {t("kyc.claimsTitle", "Cấp KYC & claim ONCHAINID")}
        </h2>
      </div>
      <div className="ds-panel-body">
        <div className="ds-track" role="img" aria-label={t("kyc.claimsAria", "Tiến độ cấp KYC và claim")}>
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
  const { t } = useLanguage();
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
        notify(t("kyc.notify.profile", "Đã lưu hồ sơ"));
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
          if (!front) throw new Error(t("kyc.err.front", "Hãy chọn ảnh mặt trước CCCD"));
          extraction = await api.ocrKyc(front, back || undefined);
          setOcr(extraction);
          if (extraction.fields.full_name) setFullName(String(extraction.fields.full_name));
          if (extraction.fields.id_number) setIdNumber(String(extraction.fields.id_number));
        }
        const row = await api.saveKycDocuments({ ocr_extraction_id: extraction.id });
        setData(row);
        notify(t("kyc.notify.documents", "Đã gắn kết quả OCR"));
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
        if (!file) throw new Error(t("kyc.err.selfie", "Hãy chọn ảnh selfie"));
        const row = await api.uploadKycSelfie(file);
        setData(row);
        notify(t("kyc.notify.selfie", "Đã lưu selfie"));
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
        notify(t("kyc.notify.questionnaire", "Đã lưu bảng hỏi"));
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
        notify(t("kyc.notify.submitted", "Đã nộp hồ sơ KYC, chờ Compliance duyệt"));
        await reload();
      } catch (err) {
        fail(err);
      }
    });
  }

  if (!user) return null;

  return (
    <>
      <PageHead title={t("kyc.title", "Onboarding KYC")} />
      {data && <ClaimsBar claims={data.claims} t={t} />}

      <section className="ds-panel" style={{ marginTop: 24 }} aria-label={t("kyc.stepsAria", "Các bước onboarding KYC")}>
        <div className="ds-panel-body ds-stack">
          <div className="ds-track" role="img" aria-label={`${doneCount}/5`}>
            {STEPS.map((s, i) => (
              <i
                key={s.key}
                className={data?.steps[s.key].done ? "done" : i + 1 === step ? "now" : ""}
              />
            ))}
          </div>
          <div className="ds-filter" role="group" aria-label={t("kyc.stepsAria", "Các bước onboarding KYC")}>
            {STEPS.map((s, i) => (
              <button
                key={s.key}
                type="button"
                aria-pressed={step === i + 1}
                onClick={() => setStep(i + 1)}
              >
                {t(s.titleKey, s.key)}
                {data?.steps[s.key].done ? <span className="num">✓</span> : <span className="num">{i + 1}</span>}
              </button>
            ))}
          </div>

          {data?.status === "rejected" && !lockedBy30Day && (
            <div className="ds-err-box">
              {t("kyc.rejectedBanner", "Hồ sơ KYC trước đã bị từ chối. Vui lòng cập nhật lại đầy đủ các bước và nộp lại.")}
              {data.rejection_count ? ` (${data.rejection_count}/3)` : ""}
            </div>
          )}

          {lockedBy30Day && (
            <div className="ds-err-box">
              {t("kyc.locked.rejectedLimit", "Hồ sơ KYC đang tạm khóa do bị từ chối nhiều lần.")}
            </div>
          )}

          <div>
            <h2 style={{ fontSize: 18, marginBottom: 4 }}>{t(stepMeta.titleKey)}</h2>
            <p className="ds-muted" style={{ marginBottom: 16 }}>
              {t(stepMeta.hintKey)}
            </p>

            {locked && !lockedBy30Day && (
              <p className="ds-empty" style={{ marginBottom: 16 }}>
                {data?.status === "pending"
                  ? t("kyc.locked.pending", "Hồ sơ đang chờ duyệt — không chỉnh sửa wizard.")
                  : t("kyc.locked.done", "Ví đã xác minh hoặc hồ sơ đã duyệt.")}
              </p>
            )}

          {!locked && step === 1 && (
            <form className="grid gap-3" onSubmit={onSaveProfile} style={{ maxWidth: 480 }}>
              <Field id="kyc-full-name" label={t("kyc.field.fullName", "Họ tên")}>
                <input id="kyc-full-name" className="ds-input" value={fullName} onChange={(e) => setFullName(e.target.value)} required />
              </Field>
              <Field id="kyc-id-number" label={t("kyc.field.idNumber", "Số CCCD")} hint={data?.steps.profile.id_masked ? `${t("kyc.savedMasked", "Đã lưu")}: ${data.steps.profile.id_masked}` : undefined}>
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
                {busy === "profile" ? t("kyc.saving", "Đang lưu…") : t("kyc.saveNext", "Lưu và tiếp tục")}
              </Button>
            </form>
          )}

          {!locked && step === 2 && (
            <form className="grid gap-3" onSubmit={onSaveDocuments} style={{ maxWidth: 480 }}>
              <p className="ds-muted" style={{ fontSize: 13 }}>
                {t(
                  "kyc.ocr.hint",
                  "OCR chỉ gợi ý — Compliance quyết định. Ảnh CCCD không lên IPFS/chain."
                )}
              </p>
              <Field id="kyc-front" label={t("kyc.field.front", "Mặt trước CCCD")}>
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
              <Field id="kyc-back" label={t("kyc.field.back", "Mặt sau (MRZ)")}>
                <input id="kyc-back" className="ds-input" ref={backRef} type="file" accept="image/*" onChange={() => setOcr(null)} />
              </Field>
              {ocr && (
                <div className="ds-muted" style={{ fontSize: 12 }}>
                  OCR {ocr.engine} · {ocr.confidence.toFixed(0)}% · id #{ocr.id}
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
                        if (!front) throw new Error(t("kyc.err.front", "Hãy chọn ảnh mặt trước CCCD"));
                        const res = await api.ocrKyc(front, back || undefined);
                        setOcr(res);
                        if (res.fields.full_name) setFullName(String(res.fields.full_name));
                        if (res.fields.id_number) setIdNumber(String(res.fields.id_number));
                        notify(t("kyc.notify.ocr", "Đã đọc OCR"));
                      } catch (err) {
                        fail(err);
                      }
                    })
                  }
                >
                  {t("kyc.ocr.run", "Đọc OCR")}
                </Button>
                <Button variant="primary" type="submit" disabled={busy === "documents" || (!ocr && !hasFrontFile && !data?.steps.documents.done)}>
                  {t("kyc.saveNext", "Lưu và tiếp tục")}
                </Button>
              </div>
            </form>
          )}

          {!locked && step === 3 && (
            <form className="grid gap-3" onSubmit={onSaveSelfie} style={{ maxWidth: 480 }}>
              <Field id="kyc-selfie" label={t("kyc.field.selfie", "Ảnh selfie cầm CCCD")}>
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
                <img src={selfiePreview} alt="selfie preview" style={{ maxWidth: 240, borderRadius: 8 }} />
              )}
              {data?.steps.selfie.sha256 && (
                <div className="mono ds-muted" style={{ fontSize: 11, wordBreak: "break-all" }}>
                  SHA-256 {data.steps.selfie.sha256}
                </div>
              )}
              <Button variant="primary" type="submit" disabled={busy === "selfie"}>
                {busy === "selfie" ? t("kyc.saving", "Đang lưu…") : t("kyc.saveNext", "Lưu và tiếp tục")}
              </Button>
            </form>
          )}

          {!locked && step === 4 && (
            <form className="grid gap-3" onSubmit={onSaveQuestionnaire} style={{ maxWidth: 520 }}>
              <Field id="kyc-exp" label={t("kyc.q.experience", "Kinh nghiệm đầu tư")}>
                <select
                  id="kyc-exp"
                  className="ds-input"
                  value={answers.experience}
                  onChange={(e) => setAnswers((a) => ({ ...a, experience: e.target.value }))}
                  required
                >
                  <option value="">{t("kyc.q.choose", "Chọn…")}</option>
                  <option value="none">{t("kyc.q.exp.none", "Chưa có")}</option>
                  <option value="beginner">{t("kyc.q.exp.beginner", "Mới bắt đầu")}</option>
                  <option value="intermediate">{t("kyc.q.exp.intermediate", "Trung bình")}</option>
                  <option value="advanced">{t("kyc.q.exp.advanced", "Nhiều năm")}</option>
                </select>
              </Field>
              <Field id="kyc-risk" label={t("kyc.q.risk", "Khẩu vị rủi ro")}>
                <select
                  id="kyc-risk"
                  className="ds-input"
                  value={answers.risk_tolerance}
                  onChange={(e) => setAnswers((a) => ({ ...a, risk_tolerance: e.target.value }))}
                  required
                >
                  <option value="">{t("kyc.q.choose", "Chọn…")}</option>
                  <option value="low">{t("kyc.q.risk.low", "Thấp")}</option>
                  <option value="medium">{t("kyc.q.risk.medium", "Trung bình")}</option>
                  <option value="high">{t("kyc.q.risk.high", "Cao")}</option>
                </select>
              </Field>
              <Field id="kyc-source" label={t("kyc.q.source", "Nguồn tiền")}>
                <select
                  id="kyc-source"
                  className="ds-input"
                  value={answers.source_of_funds}
                  onChange={(e) => setAnswers((a) => ({ ...a, source_of_funds: e.target.value }))}
                  required
                >
                  <option value="">{t("kyc.q.choose", "Chọn…")}</option>
                  <option value="salary">{t("kyc.q.src.salary", "Lương / thu nhập")}</option>
                  <option value="savings">{t("kyc.q.src.savings", "Tiết kiệm")}</option>
                  <option value="business">{t("kyc.q.src.business", "Kinh doanh")}</option>
                  <option value="other">{t("kyc.q.src.other", "Khác")}</option>
                </select>
              </Field>
              <Field id="kyc-income" label={t("kyc.q.income", "Thu nhập năm (ước tính)")}>
                <select
                  id="kyc-income"
                  className="ds-input"
                  value={answers.annual_income}
                  onChange={(e) => setAnswers((a) => ({ ...a, annual_income: e.target.value }))}
                  required
                >
                  <option value="">{t("kyc.q.choose", "Chọn…")}</option>
                  <option value="<100m">&lt; 100 triệu</option>
                  <option value="100-500m">100–500 triệu</option>
                  <option value="500m-1b">500 triệu – 1 tỷ</option>
                  <option value=">1b">&gt; 1 tỷ</option>
                </select>
              </Field>
              <label className="flex items-center gap-2 text-[13px]">
                <input
                  type="checkbox"
                  checked={answers.professional}
                  onChange={(e) => setAnswers((a) => ({ ...a, professional: e.target.checked }))}
                />
                {t("kyc.q.professional", "Tôi là nhà đầu tư chuyên nghiệp (tự khai)")}
              </label>
              <label className="flex items-center gap-2 text-[13px]">
                <input
                  type="checkbox"
                  checked={answers.understands_rwa_risks}
                  onChange={(e) => setAnswers((a) => ({ ...a, understands_rwa_risks: e.target.checked }))}
                  required
                />
                {t("kyc.q.risks", "Tôi hiểu rủi ro token hóa bất động sản (RWA)")}
              </label>
              <Button variant="primary" type="submit" disabled={busy === "questionnaire"}>
                {t("kyc.saveNext", "Lưu và tiếp tục")}
              </Button>
            </form>
          )}

          {step === 5 && (
            <div className="grid gap-4" style={{ maxWidth: 560 }}>
              <p>
                {t("kyc.wallet.current", "Ví hiện tại")}:{" "}
                <span className="mono">{shortAddr(data?.steps.wallet.address || user.address)}</span>
              </p>
              <LinkedWalletsPanel compact />
              {!locked && (
                <Button
                  variant="primary"
                  disabled={!data?.can_submit || busy === "submit"}
                  onClick={onSubmit}
                >
                  {busy === "submit"
                    ? t("kyc.submit.busy", "Đang nộp…")
                    : t("kyc.submit", "Nộp hồ sơ KYC")}
                </Button>
              )}
              {!data?.can_submit && !locked && (
                <p className="ds-muted" style={{ fontSize: 13 }}>
                  {t("kyc.submit.hint", "Hoàn tất đủ 5 bước trước khi nộp.")}
                </p>
              )}
            </div>
          )}
          </div>
        </div>
      </section>

      <p style={{ marginTop: 16 }}>
        <Link className="ds-link" href="/dashboard/profile">
          {t("kyc.backProfile", "← Về hồ sơ tài khoản")}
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
