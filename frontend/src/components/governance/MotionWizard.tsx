"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { useShell } from "@/components/AppShell";
import { SaleAppraisalNotice } from "@/components/governance/SaleAppraisalNotice";
import { useLanguage } from "@/context/LanguageContext";
import {
  governanceApi,
  valuationApi,
  type GovAsset,
  type SaleAppraisal,
  type MotionTemplate,
} from "@/lib/api";
import { USDC_DECIMALS, friendlyError, toRaw } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

const TEMPLATES: {
  id: MotionTemplate;
  titleKey: string;
  descKey: string;
  thresholdKey: string;
}[] = [
  {
    id: "sell_asset",
    titleKey: "gov.motion.tpl.sell",
    descKey: "gov.motion.tpl.sell.desc",
    thresholdKey: "gov.motion.threshold.super",
  },
  {
    id: "major_renovation",
    titleKey: "gov.motion.tpl.reno",
    descKey: "gov.motion.tpl.reno.desc",
    thresholdKey: "gov.motion.threshold.simple",
  },
  {
    id: "change_manager",
    titleKey: "gov.motion.tpl.manager",
    descKey: "gov.motion.tpl.manager.desc",
    thresholdKey: "gov.motion.threshold.simple",
  },
  {
    id: "change_rent",
    titleKey: "gov.motion.tpl.rent",
    descKey: "gov.motion.tpl.rent.desc",
    thresholdKey: "gov.motion.threshold.simple",
  },
  {
    id: "accept_buyback",
    titleKey: "gov.motion.tpl.buyback",
    descKey: "gov.motion.tpl.buyback.desc",
    thresholdKey: "gov.motion.threshold.simple",
  },
  {
    id: "new_issuance",
    titleKey: "gov.motion.tpl.issuance",
    descKey: "gov.motion.tpl.issuance.desc",
    thresholdKey: "gov.motion.threshold.simple",
  },
  {
    id: "confirm_sale",
    titleKey: "gov.motion.tpl.confirmSale",
    descKey: "gov.motion.tpl.confirmSale.desc",
    thresholdKey: "gov.motion.threshold.simple",
  },
];

type PayloadState = {
  note: string;
  budget: string;
  quote: string;
  recipient: string;
  manager: string;
  manager_name: string;
  new_rent: string;
  buyback_price: string;
  additional_supply: string;
  document_hash: string;
};

const emptyPayload = (): PayloadState => ({
  note: "",
  budget: "",
  quote: "",
  recipient: "",
  manager: "",
  manager_name: "",
  new_rent: "",
  buyback_price: "",
  additional_supply: "",
  document_hash: "",
});

function buildPayload(template: MotionTemplate, p: PayloadState): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  if (p.note.trim()) out.note = p.note.trim();
  if (p.document_hash.trim()) out.document_hash = p.document_hash.trim().replace(/^0x/, "");
  if (template === "major_renovation") {
    if (p.budget.trim()) out.budget_raw = toRaw(p.budget, USDC_DECIMALS);
    if (p.quote.trim()) out.quote_raw = toRaw(p.quote, USDC_DECIMALS);
    if (p.recipient.trim()) out.recipient = p.recipient.trim();
  }
  if (template === "change_manager") {
    out.manager = p.manager.trim();
    if (p.manager_name.trim()) out.manager_name = p.manager_name.trim();
  }
  if (template === "change_rent" && p.new_rent.trim()) out.new_rent_raw = toRaw(p.new_rent, USDC_DECIMALS);
  if (template === "accept_buyback" && p.buyback_price.trim()) {
    out.buyback_price_raw = toRaw(p.buyback_price, USDC_DECIMALS);
  }
  if (template === "new_issuance" && p.additional_supply.trim()) {
    out.additional_supply = p.additional_supply.trim();
  }
  return out;
}

export function MotionWizard() {
  const { t } = useLanguage();
  const { notify, fail } = useShell();
  const router = useRouter();
  const params = useSearchParams();
  const assets = useData(() => governanceApi.assets(), fail);
  const enabled = useMemo(() => (assets.data ?? []).filter((a) => a.enabled), [assets.data]);

  const presetTemplate = (params.get("template") as MotionTemplate | null) || null;
  const presetAsset = params.get("asset_id") ? Number(params.get("asset_id")) : null;

  const [step, setStep] = useState(1);
  const [template, setTemplate] = useState<MotionTemplate | null>(
    presetTemplate && TEMPLATES.some((x) => x.id === presetTemplate) ? presetTemplate : null,
  );
  const [assetId, setAssetId] = useState<number | "">(presetAsset && !Number.isNaN(presetAsset) ? presetAsset : "");
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [payload, setPayload] = useState<PayloadState>(emptyPayload());
  const { busy, run } = useBusy();

  const selectedAsset: GovAsset | undefined = enabled.find((a) => a.asset_id === assetId);
  const [saleAppraisal, setSaleAppraisal] = useState<SaleAppraisal | null>(null);
  useEffect(() => {
    setSaleAppraisal(null);
    if (template !== "sell_asset" || !assetId) return;
    let alive = true;
    valuationApi
      .asset(Number(assetId))
      .then((d) => {
        if (!alive) return;
        if (!d.oracle) {
          setSaleAppraisal(null);
          return;
        }
        const oc = d.onchain;
        const reason = !oc ? "missing" : oc.fresh ? (oc.flagged ? "flagged" : "ok") : "expired";
        setSaleAppraisal({
          required: true,
          ok: reason === "ok",
          reason,
          fresh: oc?.fresh,
          flagged: oc?.flagged,
          valid_until: oc?.valid_until ?? null,
          value_usdc: oc?.value_usdc ?? null,
        });
      })
      .catch(() => alive && setSaleAppraisal(null));
    return () => {
      alive = false;
    };
  }, [template, assetId]);
  const confirmSaleBlocked =
    template === "confirm_sale" && !!selectedAsset?.property_status && selectedAsset.property_status !== "ForSale";
  const tplMeta = TEMPLATES.find((x) => x.id === template);

  const goNext = () => {
    if (step === 1 && !template) {
      notify(t("gov.motion.err.template", "Hãy chọn một mẫu đề xuất"), "err");
      return;
    }
    if (step === 2) {
      if (!assetId || !title.trim() || title.trim().length < 4) {
        notify(t("gov.motion.err.fields", "Chọn tài sản và nhập tiêu đề (≥ 4 ký tự)"), "err");
        return;
      }
      if (template === "change_manager" && !payload.manager.trim()) {
        notify(t("gov.motion.err.manager", "Thiếu ví đơn vị quản lý mới"), "err");
        return;
      }
    }
    setStep((s) => Math.min(3, s + 1));
  };

  const submit = () => {
    if (!template || !assetId) return;
    void run("create", async () => {
      try {
        const motion = await governanceApi.createMotion({
          asset_id: Number(assetId),
          template,
          title: title.trim(),
          body: body.trim(),
          payload: buildPayload(template, payload),
        });
        const submitted = await governanceApi.submitMotion(motion.id);
        notify(t("gov.motion.created", "Đã tạo đề xuất và chờ ủng hộ"), "ok");
        router.push(`/dashboard/governance/motions/${submitted.id}`);
      } catch (err) {
        notify(friendlyError(err), "err");
      }
    });
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-xs text-[var(--muted)]">
            {t("gov.motion.wizard.eyebrow", "Biểu quyết nghiệp vụ")}
          </p>
          <h1 className="text-xl font-semibold text-[var(--ink)]">
            {t("gov.motion.wizard.title", "Wizard đề xuất theo mẫu")}
          </h1>
        </div>
        <Link className="ds-link text-sm" href="/dashboard/governance">
          {t("gov.motion.back", "← Quản trị")}
        </Link>
      </div>

      <ol className="flex flex-wrap gap-2" aria-label={t("gov.motion.stepsAria", "Các bước wizard")}>
        {[1, 2, 3].map((n) => (
          <li
            key={n}
            className={`rounded-md border px-3 py-1.5 text-sm ${
              step === n
                ? "border-[var(--ds-jade)] bg-[var(--ds-surface)] font-medium"
                : "border-[var(--ds-line)] text-[var(--muted)]"
            }`}
          >
            {n}.{" "}
            {n === 1
              ? t("gov.motion.step1", "Chọn mẫu")
              : n === 2
                ? t("gov.motion.step2", "Điền thông tin")
                : t("gov.motion.step3", "Xem lại & ký")}
          </li>
        ))}
      </ol>

      {step === 1 && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {TEMPLATES.map((tpl) => {
            const active = template === tpl.id;
            return (
              <button
                key={tpl.id}
                type="button"
                className={`ds-panel text-left transition ${active ? "ring-2 ring-[var(--ds-jade)]" : ""}`}
                onClick={() => setTemplate(tpl.id)}
              >
                <div className="text-sm font-semibold text-[var(--ink)]">{t(tpl.titleKey)}</div>
                <p className="mt-1 text-xs text-[var(--muted)]">{t(tpl.descKey)}</p>
                <p className="mt-2 text-[11px] font-medium text-[var(--ds-jade)]">{t(tpl.thresholdKey)}</p>
              </button>
            );
          })}
        </div>
      )}

      {step === 2 && template && (
        <div className="ds-panel space-y-3 max-w-xl">
          <label className="block text-sm">
            <span className="text-[var(--muted)]">{t("gov.motion.asset", "Tài sản")}</span>
            <select
              className="ds-input mt-1 w-full"
              value={assetId}
              onChange={(e) => setAssetId(e.target.value ? Number(e.target.value) : "")}
            >
              <option value="">{t("gov.motion.assetPick", "Chọn tài sản đã bật biểu quyết")}</option>
              {enabled.map((a) => (
                <option key={a.asset_id} value={a.asset_id}>
                  {a.symbol} — {a.title}
                </option>
              ))}
            </select>
          </label>
          <label className="block text-sm">
            <span className="text-[var(--muted)]">{t("gov.motion.titleField", "Tiêu đề")}</span>
            <input className="ds-input mt-1 w-full" value={title} onChange={(e) => setTitle(e.target.value)} />
          </label>
          <label className="block text-sm">
            <span className="text-[var(--muted)]">{t("gov.motion.bodyField", "Mô tả")}</span>
            <textarea className="ds-input mt-1 w-full min-h-[80px]" value={body} onChange={(e) => setBody(e.target.value)} />
          </label>

          {template === "major_renovation" && (
            <>
              <label className="block text-sm">
                <span className="text-[var(--muted)]">{t("gov.motion.budget", "Ngân sách (mUSDC)")}</span>
                <input
                  className="ds-input mt-1 w-full"
                  value={payload.budget}
                  onChange={(e) => setPayload({ ...payload, budget: e.target.value })}
                />
              </label>
              <label className="block text-sm">
                <span className="text-[var(--muted)]">{t("gov.motion.quote", "Báo giá (mUSDC)")}</span>
                <input
                  className="ds-input mt-1 w-full"
                  value={payload.quote}
                  onChange={(e) => setPayload({ ...payload, quote: e.target.value })}
                />
              </label>
              <label className="block text-sm">
                <span className="text-[var(--muted)]">{t("gov.motion.recipient", "Ví nhận chi từ quỹ")}</span>
                <input
                  className="ds-input mt-1 w-full mono"
                  value={payload.recipient}
                  onChange={(e) => setPayload({ ...payload, recipient: e.target.value })}
                />
              </label>
            </>
          )}
          {template === "change_manager" && (
            <>
              <label className="block text-sm">
                <span className="text-[var(--muted)]">{t("gov.motion.manager", "Ví quản lý mới")}</span>
                <input
                  className="ds-input mt-1 w-full mono"
                  value={payload.manager}
                  onChange={(e) => setPayload({ ...payload, manager: e.target.value })}
                />
              </label>
              <label className="block text-sm">
                <span className="text-[var(--muted)]">{t("gov.motion.managerName", "Tên đơn vị")}</span>
                <input
                  className="ds-input mt-1 w-full"
                  value={payload.manager_name}
                  onChange={(e) => setPayload({ ...payload, manager_name: e.target.value })}
                />
              </label>
            </>
          )}
          {template === "change_rent" && (
            <label className="block text-sm">
              <span className="text-[var(--muted)]">{t("gov.motion.newRent", "Giá thuê mới (mUSDC)")}</span>
              <input
                className="ds-input mt-1 w-full"
                value={payload.new_rent}
                onChange={(e) => setPayload({ ...payload, new_rent: e.target.value })}
              />
            </label>
          )}
          {template === "accept_buyback" && (
            <label className="block text-sm">
              <span className="text-[var(--muted)]">{t("gov.motion.buybackPrice", "Giá buyback (mUSDC)")}</span>
              <input
                className="ds-input mt-1 w-full"
                value={payload.buyback_price}
                onChange={(e) => setPayload({ ...payload, buyback_price: e.target.value })}
              />
            </label>
          )}
          {template === "new_issuance" && (
            <label className="block text-sm">
              <span className="text-[var(--muted)]">{t("gov.motion.supply", "Số lượng phát hành thêm")}</span>
              <input
                className="ds-input mt-1 w-full"
                value={payload.additional_supply}
                onChange={(e) => setPayload({ ...payload, additional_supply: e.target.value })}
              />
            </label>
          )}
          <label className="block text-sm">
            <span className="text-[var(--muted)]">{t("gov.motion.note", "Ghi chú")}</span>
            <input
              className="ds-input mt-1 w-full"
              value={payload.note}
              onChange={(e) => setPayload({ ...payload, note: e.target.value })}
            />
          </label>
        </div>
      )}

      {(step === 2 || step === 3) && template === "sell_asset" && assetId && (
        <div className="max-w-xl">
          <SaleAppraisalNotice appraisal={saleAppraisal} assetId={Number(assetId)} />
        </div>
      )}
      {(step === 2 || step === 3) && confirmSaleBlocked && selectedAsset && (
        <p role="alert" className="max-w-xl rounded-md border border-[var(--warn)] bg-[var(--warn-soft)] px-3 py-2 text-xs">
          {t(
            "gov.motion.confirmSaleNeedsForSale",
            "Chỉ xác nhận đã bán khi tài sản đang ở trạng thái Đang rao bán. Hãy thông qua và thực thi đề xuất Bán tài sản trước.",
          )}{" "}
          ({selectedAsset.property_status_label ?? selectedAsset.property_status})
        </p>
      )}

      {step === 3 && template && tplMeta && (
        <div className="ds-panel space-y-2 max-w-xl text-sm">
          <p>
            <span className="text-[var(--muted)]">{t("gov.motion.tplLabel", "Mẫu")}: </span>
            <strong>{t(tplMeta.titleKey)}</strong>
          </p>
          <p>
            <span className="text-[var(--muted)]">{t("gov.motion.asset", "Tài sản")}: </span>
            {selectedAsset ? `${selectedAsset.symbol} — ${selectedAsset.title}` : assetId}
          </p>
          <p>
            <span className="text-[var(--muted)]">{t("gov.motion.titleField", "Tiêu đề")}: </span>
            {title}
          </p>
          {body && <p className="whitespace-pre-wrap text-[var(--muted)]">{body}</p>}
          <p className="text-[var(--ds-jade)] font-medium">{t(tplMeta.thresholdKey)}</p>
          <p className="text-xs text-[var(--muted)]">
            {t(
              "gov.motion.reviewHint",
              "Bước ký sẽ lưu nháp rồi nộp → chờ ít nhất một người nắm token khác ủng hộ trong 7 ngày.",
            )}
          </p>
          {template === "new_issuance" && (
            <p className="text-xs text-[var(--muted)]">
              {t(
                "gov.motion.issuanceLimit",
                "Phát hành thêm chỉ ghi biên bản on-chain (chưa tăng maxSupply qua timelock).",
              )}
            </p>
          )}
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        {step > 1 && (
          <button type="button" className="ds-btn ds-btn-secondary" onClick={() => setStep((s) => s - 1)} disabled={!!busy}>
            {t("gov.motion.prev", "Quay lại")}
          </button>
        )}
        {step < 3 ? (
          <button type="button" className="ds-btn ds-btn-primary" onClick={goNext}>
            {t("gov.motion.next", "Tiếp")}
          </button>
        ) : (
          <button type="button" className="ds-btn ds-btn-primary" disabled={!!busy || !template || !assetId} onClick={submit}>
            {busy ? t("gov.motion.signing", "Đang tạo…") : t("gov.motion.sign", "Tạo & nộp đề xuất")}
          </button>
        )}
      </div>
    </div>
  );
}
