"use client";

import { useLanguage } from "@/context/LanguageContext";
import type { KycRevocationResult } from "@/lib/api";

/** Opt-in KYC revocation checkbox shown alongside an account freeze action. */
export function KycRevokeCheckbox({
  checked,
  onChange,
  disabled,
  id,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  disabled?: boolean;
  id: string;
}) {
  const { t } = useLanguage();
  return (
    <div className="grid gap-1">
      <label htmlFor={id} className="flex items-center gap-2 text-[13px]">
        <input
          id={id}
          type="checkbox"
          checked={checked}
          disabled={disabled}
          onChange={(e) => onChange(e.target.checked)}
          aria-describedby={`${id}-help`}
        />
        {t("comp.revoke.label")}
      </label>
      <p id={`${id}-help`} className="pl-6 text-xs text-[var(--muted)]">
        {t("comp.revoke.help")}
      </p>
    </div>
  );
}

/** Outcome of KYC revocation, including a partial failure after a successful freeze. */
export function KycRevokeResult({ result }: { result: KycRevocationResult | null | undefined }) {
  const { t, lang } = useLanguage();
  if (!result) return null;
  const bad = !result.ok || result.partial;
  return (
    <div
      role="status"
      className={`rounded-md border px-3 py-2 text-sm ${
        bad
          ? "border-[var(--danger)] text-[var(--danger)]"
          : "border-[var(--ds-line,#E4E8ED)]"
      }`}
    >
      <p className="font-medium">
        {bad ? t("comp.revoke.partialTitle") : t("comp.revoke.okTitle")}
      </p>
      <p>{lang === "en" ? result.message_en : result.message_vi}</p>
      {result.error && <p className="text-xs">{result.error}</p>}
      {result.tx_hashes.length > 0 && (
        <details className="mt-1.5 text-xs text-[var(--muted)]">
          <summary className="cursor-pointer select-none">{t("admin.techDetails")}</summary>
          <ul className="mt-1 grid gap-0.5">
            {result.tx_hashes.map((h) => (
              <li key={h} className="mono ds-hash" title={h}>
                {t("admin.txId")}: {h}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
