"use client";

import { FileSignature } from "lucide-react";
import { Badge } from "@/components/ui";
import type { DocSignatures } from "@/lib/api";
import { shortAddr } from "@/lib/format";

/** Two badges: Issuer attest and Compliance review of one document (read from DocumentRegistry). */
export function SignatureBadges({ sigs }: { sigs?: DocSignatures | null }) {
  if (!sigs) return <span className="text-xs text-[var(--muted)]">—</span>;
  if (sigs.error) return <Badge tone="warn">Chưa có DocumentRegistry</Badge>;
  return (
    <span className="inline-flex flex-wrap gap-1">
      <span title={sigs.issuer ? `Issuer ${sigs.issuer.signer}` : "Issuer chưa ký"}>
        <Badge tone={sigs.issuer ? "ok" : "plain"} dot>
          {sigs.issuer ? "Issuer đã ký" : "Issuer chưa ký"}
        </Badge>
      </span>
      <span title={sigs.compliance ? `Compliance ${sigs.compliance.signer}` : "Compliance chưa ký"}>
        <Badge tone={sigs.compliance ? "ok" : sigs.issuer ? "warn" : "plain"} dot>
          {sigs.compliance ? "Compliance đã duyệt" : "Chờ Compliance"}
        </Badge>
      </span>
    </span>
  );
}

function splitSig(sig: string) {
  const hex = sig.replace(/^0x/, "");
  return { r: "0x" + hex.slice(0, 64), s: "0x" + hex.slice(64, 128), v: parseInt(hex.slice(128, 130), 16) };
}

/** Full list for the A4 viewer: who signed, the EIP-712 digest, r / s / v and the on-chain tx. */
export function SignatureList({ sigs }: { sigs?: DocSignatures | null }) {
  if (!sigs) return null;
  return (
    <div className="rounded-xl border border-[#1B2A24]/12 bg-[#FAF8F4] px-4 py-3 text-xs">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 font-semibold text-[#141413]">
          <FileSignature className="h-3.5 w-3.5 text-[#B8844A]" strokeWidth={1.75} /> Chữ ký số EIP-712
        </span>
        <SignatureBadges sigs={sigs} />
      </div>
      {sigs.items.length === 0 ? (
        <div className="text-[#141413]/60">Chưa có chữ ký nào trên tài liệu này.</div>
      ) : (
        <ul className="space-y-2">
          {sigs.items.map((s) => {
            const p = splitSig(s.signature);
            return (
              <li key={s.id} className="rounded-lg border border-[#1B2A24]/10 bg-white px-3 py-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium text-[#141413]">
                    {s.purpose_label} · {s.signer_name ?? s.signer_role ?? "—"}
                  </span>
                  <span className="text-[#141413]/55">
                    {s.signed_via === "wallet" ? "Ký bằng ví trình duyệt" : "Ký bằng khóa lab (máy chủ)"}
                  </span>
                </div>
                <dl className="mono mt-1 grid grid-cols-[84px_1fr] gap-x-2 gap-y-0.5 break-all text-[11px] text-[#141413]/75">
                  <dt className="text-[#141413]/45">signer</dt>
                  <dd title={s.signer_address}>{s.signer_address}</dd>
                  <dt className="text-[#141413]/45">digest</dt>
                  <dd>{s.digest}</dd>
                  <dt className="text-[#141413]/45">r</dt>
                  <dd>{p.r}</dd>
                  <dt className="text-[#141413]/45">s</dt>
                  <dd>{p.s}</dd>
                  <dt className="text-[#141413]/45">v · nonce</dt>
                  <dd>
                    {p.v} · {s.nonce}
                  </dd>
                  <dt className="text-[#141413]/45">tx</dt>
                  <dd title={s.tx_hash ?? ""}>{s.tx_hash ? shortAddr(s.tx_hash) : "—"}</dd>
                </dl>
              </li>
            );
          })}
        </ul>
      )}
      {sigs.registry && <div className="mono mt-2 text-[10px] text-[#141413]/45">DocumentRegistry {sigs.registry}</div>}
    </div>
  );
}
