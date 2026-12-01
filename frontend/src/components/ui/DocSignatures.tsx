"use client";

import { FileSignature } from "lucide-react";
import { Badge } from "@/components/ui";
import type { DocSignatures } from "@/lib/api";
import { shortAddr } from "@/lib/format";

/** Two badges: Issuer attest and Compliance review of one document. */
export function SignatureBadges({ sigs }: { sigs?: DocSignatures | null }) {
  if (!sigs) return <span className="text-xs text-[var(--muted)]">—</span>;
  if (sigs.error) return <Badge tone="warn">Chưa kích hoạt xác nhận</Badge>;
  return (
    <span className="inline-flex flex-wrap gap-1">
      <span title={sigs.issuer ? `Mã ví phát hành: ${sigs.issuer.signer}` : "Đơn vị phát hành chưa ký xác nhận"}>
        <Badge tone={sigs.issuer ? "ok" : "plain"} dot>
          {sigs.issuer ? "Phát hành đã ký" : "Chưa ký phát hành"}
        </Badge>
      </span>
      <span title={sigs.compliance ? `Mã ví tuân thủ: ${sigs.compliance.signer}` : "Bộ phận tuân thủ chưa thẩm định"}>
        <Badge tone={sigs.compliance ? "ok" : sigs.issuer ? "warn" : "plain"} dot>
          {sigs.compliance ? "Tuân thủ đã duyệt" : "Chờ tuân thủ duyệt"}
        </Badge>
      </span>
    </span>
  );
}

function splitSig(sig: string) {
  const hex = sig.replace(/^0x/, "");
  return { r: "0x" + hex.slice(0, 64), s: "0x" + hex.slice(64, 128), v: parseInt(hex.slice(128, 130), 16) };
}

/** Full list for the A4 viewer: friendly summary with collapsible verification details. */
export function SignatureList({ sigs }: { sigs?: DocSignatures | null }) {
  if (!sigs) return null;
  return (
    <div className="rounded-xl border border-[#1B2A24]/12 bg-[#FAF8F4] px-4 py-3 text-xs">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 font-semibold text-[#141413]">
          <FileSignature className="h-3.5 w-3.5 text-[#B8844A]" strokeWidth={1.75} /> Xác nhận điện tử hồ sơ
        </span>
        <SignatureBadges sigs={sigs} />
      </div>
      {sigs.items.length === 0 ? (
        <div className="text-[#141413]/60">Chưa có lượt ký xác nhận nào trên tài liệu này.</div>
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
                    {s.signed_via === "wallet" ? "Ký từ ví cá nhân" : "Xác nhận tự động qua hệ thống"}
                  </span>
                </div>
                <div className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-[11px] text-[#141413]/65">
                  <span>
                    Mã ví ký: <span className="mono">{shortAddr(s.signer_address)}</span>
                  </span>
                  {s.tx_hash && (
                    <span>
                      Mã giao dịch: <span className="mono" title={s.tx_hash}>{shortAddr(s.tx_hash)}</span>
                    </span>
                  )}
                </div>
                <details className="mt-1.5 text-[11px] text-[#141413]/60">
                  <summary className="cursor-pointer font-medium text-[#B8844A] hover:text-[#1B2A24]">
                    Xem thông tin đối chiếu
                  </summary>
                  <dl className="mono mt-1.5 grid grid-cols-[110px_1fr] gap-x-2 gap-y-0.5 break-all text-[11px] text-[#141413]/75">
                    <dt className="font-sans text-[#141413]/50">Địa chỉ ký</dt>
                    <dd>{s.signer_address}</dd>
                    <dt className="font-sans text-[#141413]/50">Mã xác nhận</dt>
                    <dd>{s.digest}</dd>
                    <dt className="font-sans text-[#141413]/50">Chữ ký (phần 1)</dt>
                    <dd>{p.r}</dd>
                    <dt className="font-sans text-[#141413]/50">Chữ ký (phần 2)</dt>
                    <dd>{p.s}</dd>
                    <dt className="font-sans text-[#141413]/50">Mã kiểm tra</dt>
                    <dd>
                      {p.v} · Số thứ tự {s.nonce}
                    </dd>
                    <dt className="font-sans text-[#141413]/50">Mã giao dịch</dt>
                    <dd>{s.tx_hash ?? "—"}</dd>
                    {sigs.registry && (
                      <>
                        <dt className="font-sans text-[#141413]/50">Sổ lưu xác nhận</dt>
                        <dd>{sigs.registry}</dd>
                      </>
                    )}
                  </dl>
                </details>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
