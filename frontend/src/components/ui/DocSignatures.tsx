"use client";

import { FileSignature } from "lucide-react";
import { Badge } from "@/components/ui";
import { useLanguage } from "@/context/LanguageContext";
import type { DocSignatures } from "@/lib/api";
import { shortAddr } from "@/lib/format";

/** Two badges: Issuer attestation and Compliance review of one document. */
export function SignatureBadges({ sigs }: { sigs?: DocSignatures | null }) {
  const { t } = useLanguage();
  if (!sigs) return <span className="text-xs text-[var(--muted)]">—</span>;
  if (sigs.error) return <Badge tone="warn">{t("sig.registryUnavailable")}</Badge>;
  return (
    <span className="inline-flex flex-wrap gap-1">
      <span title={sigs.issuer ? `${t("role.issuer.short")}: ${sigs.issuer.signer}` : t("sig.issuerPending")}>
        <Badge tone={sigs.issuer ? "ok" : "plain"} dot>
          {sigs.issuer ? t("sig.issuerSigned") : t("sig.issuerPending")}
        </Badge>
      </span>
      <span title={sigs.compliance ? `${t("role.compliance.short")}: ${sigs.compliance.signer}` : t("sig.compliancePending")}>
        <Badge tone={sigs.compliance ? "ok" : sigs.issuer ? "warn" : "plain"} dot>
          {sigs.compliance ? t("sig.complianceSigned") : t("sig.compliancePending")}
        </Badge>
      </span>
    </span>
  );
}

function splitSig(sig: string) {
  const hex = sig.replace(/^0x/, "");
  return { r: "0x" + hex.slice(0, 64), s: "0x" + hex.slice(64, 128), v: parseInt(hex.slice(128, 130), 16) };
}

/** Digital signatures panel for document viewer: summary first, raw proofs in expandable details. */
export function SignatureList({ sigs }: { sigs?: DocSignatures | null }) {
  const { t } = useLanguage();
  if (!sigs) return null;
  return (
    <div className="rounded-md border border-[#142030]/12 bg-[#F7F9FA] px-4 py-3 text-xs">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 font-semibold text-[#142030]">
          <FileSignature className="h-3.5 w-3.5 text-[#2C5584]" strokeWidth={1.75} /> {t("sig.title")}
        </span>
        <SignatureBadges sigs={sigs} />
      </div>
      {sigs.items.length === 0 ? (
        <div className="text-[#142030]/60">{t("sig.empty")}</div>
      ) : (
        <ul className="space-y-2">
          {sigs.items.map((s) => {
            const p = splitSig(s.signature);
            return (
              <li key={s.id} className="rounded-lg border border-[#142030]/10 bg-white px-3 py-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium text-[#142030]">
                    {s.purpose_label} · {s.signer_name ?? s.signer_role ?? "—"}
                  </span>
                  <span className="text-[#142030]/55">
                    {s.signed_via === "wallet" ? t("sig.viaWallet") : t("sig.viaDemo")}
                  </span>
                </div>
                <details className="mt-1.5">
                  <summary className="cursor-pointer text-[11px] font-medium text-[#2C5584] hover:text-[#142030]">
                    {t("common.technicalDetails")}
                  </summary>
                  <dl className="mono mt-1.5 grid grid-cols-[120px_1fr] gap-x-2 gap-y-0.5 break-all text-[11px] text-[#142030]/75">
                    <dt className="text-[#142030]/45">{t("sig.signerLabel")}</dt>
                    <dd title={s.signer_address}>{s.signer_address}</dd>
                    <dt className="text-[#142030]/45">{t("sig.digestLabel")}</dt>
                    <dd>{s.digest}</dd>
                    <dt className="text-[#142030]/45">r</dt>
                    <dd>{p.r}</dd>
                    <dt className="text-[#142030]/45">s</dt>
                    <dd>{p.s}</dd>
                    <dt className="text-[#142030]/45">v · nonce</dt>
                    <dd>
                      {p.v} · {s.nonce}
                    </dd>
                    <dt className="text-[#142030]/45">{t("sig.txLabel")}</dt>
                    <dd title={s.tx_hash ?? ""}>{s.tx_hash ? shortAddr(s.tx_hash) : "—"}</dd>
                  </dl>
                </details>
              </li>
            );
          })}
        </ul>
      )}
      {sigs.registry && (
        <div className="mono mt-2 text-[10px] text-[#142030]/45">
          {t("sig.registryLabel")}: {shortAddr(sigs.registry)}
        </div>
      )}
    </div>
  );
}
