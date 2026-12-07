"use client";

import { useEffect, useState } from "react";
import { FileSignature, X } from "lucide-react";
import { api, type AckTypedData } from "@/lib/api";
import { friendlyError, shortAddr, tokens, usdc } from "@/lib/format";

type AckRequest = { assetId: number; amount: string; symbol: string };

/**
 * EIP-712 PurchaseAck before a primary buy: the investor confirms having read the legal deed
 * that Issuer + Compliance signed, for this amount and price. Shown before the OTP step.
 * Lab mode: the server signs with this account's lab key; the typed data is shown in full.
 */
export function PurchaseAckModal({
  request,
  onSigned,
  onClose,
}: {
  request: AckRequest;
  onSigned: () => Promise<void>;
  onClose: () => void;
}) {
  const [typed, setTyped] = useState<AckTypedData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [agree, setAgree] = useState(false);

  useEffect(() => {
    let alive = true;
    api
      .ackTypedData(request.assetId, request.amount)
      .then((t) => alive && setTyped(t))
      .catch((err) => alive && setError(friendlyError(err)));
    return () => {
      alive = false;
    };
  }, [request.assetId, request.amount]);

  const sign = async () => {
    setError(null);
    setBusy(true);
    try {
      await api.acknowledgePurchase(request.assetId, request.amount);
      await onSigned();
    } catch (err) {
      setError(friendlyError(err));
    } finally {
      setBusy(false);
    }
  };

  const m = typed?.typed_data.message;

  return (
    <div
      className="fixed inset-0 z-[80] flex items-center justify-center bg-[#142030]/65 p-4 backdrop-blur-[2px]"
      onClick={(e) => e.target === e.currentTarget && !busy && onClose()}
      onKeyDown={(e) => e.key === "Escape" && !busy && onClose()}
    >
      <div role="dialog" aria-modal="true" className="w-full max-w-lg overflow-hidden rounded-lg border border-[#142030]/15 bg-white shadow-[0_24px_60px_-16px_rgba(20, 32, 48,0.45)]">
        <div className="flex items-center justify-between border-b border-[#142030]/10 bg-[#F7F9FA] px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <div className="grid h-9 w-9 place-items-center rounded-md bg-[#142030]/10 text-[#142030]">
              <FileSignature className="h-4 w-4 text-[#2C5584]" strokeWidth={1.75} />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-[#142030]">Ký xác nhận đã đọc hồ sơ (EIP-712)</h3>
              <p className="text-[11px] text-[#142030]/55">Bước 1/2 trước khi thanh toán · PurchaseAck</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            className="rounded-lg p-1.5 text-[#142030]/45 hover:bg-[#E4E8ED]/70 hover:text-[#142030]"
          >
            <X className="h-4 w-4" strokeWidth={1.75} />
          </button>
        </div>

        <div className="space-y-3 px-5 py-4 text-[13px]">
          {!typed && !error && <div className="text-[#142030]/60">Đang tạo dữ liệu ký…</div>}
          {typed && m && (
            <>
              <div className="rounded-md border border-[#142030]/12 bg-[#EEF1F4]/70 px-3.5 py-2.5">
                <div className="font-semibold text-[#142030]">
                  Mua {tokens(String(m.amount))} {request.symbol} · {usdc(String(m.pricePerToken))} / token
                </div>
                <div className="mt-0.5 text-xs text-[#142030]/65">
                  Hồ sơ pháp lý: <b>{typed.deed.filename}</b> (đã có chữ ký Issuer + Compliance)
                </div>
              </div>
              <dl className="mono grid grid-cols-[110px_1fr] gap-x-2 gap-y-1 rounded-md border border-[#142030]/10 px-3.5 py-2.5 text-[11px] break-all text-[#142030]/80">
                <dt className="text-[#142030]/50">domain</dt>
                <dd>
                  {typed.typed_data.domain.name} v{typed.typed_data.domain.version} · chainId {typed.typed_data.domain.chainId}
                </dd>
                <dt className="text-[#142030]/50">verifyingContract</dt>
                <dd>{typed.typed_data.domain.verifyingContract}</dd>
                <dt className="text-[#142030]/50">documentHash</dt>
                <dd>{String(m.documentHash)}</dd>
                <dt className="text-[#142030]/50">nonce · deadline</dt>
                <dd>
                  {String(m.nonce)} · {new Date(Number(m.deadline) * 1000).toLocaleTimeString()}
                </dd>
                <dt className="text-[#142030]/50">digest</dt>
                <dd>{typed.digest}</dd>
                <dt className="text-[#142030]/50">người ký</dt>
                <dd>{shortAddr(typed.signer)}</dd>
              </dl>
              <label className="flex items-start gap-2 text-xs text-[#142030]/80">
                <input type="checkbox" className="mt-0.5" checked={agree} onChange={(e) => setAgree(e.target.checked)} />
                <span>Tôi đã đọc hồ sơ pháp lý của tài sản và đồng ý mua với số lượng, giá trên.</span>
              </label>
              <p className="text-[11px] text-[#142030]/55">
                Chế độ lab: máy chủ ký bằng khóa ví lab của tài khoản này, rồi DocumentRegistry kiểm chữ ký on-chain.
              </p>
            </>
          )}
          {error && <div className="rounded-md bg-[#FBE7E4] px-3 py-2 text-xs text-[#AD2417]">{error}</div>}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-[#142030]/10 bg-[#F7F9FA] px-5 py-3">
          <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={onClose}>
            Hủy
          </button>
          <button type="button" className="btn btn-sm" disabled={busy || !typed || !agree} onClick={() => void sign()}>
            {busy ? "Đang ký…" : "Ký EIP-712 & tiếp tục"}
          </button>
        </div>
      </div>
    </div>
  );
}

/** Opens the PurchaseAck modal; `next` (usually the OTP + pay step) runs after a valid signature. */
export function usePurchaseAck() {
  const [pending, setPending] = useState<{ request: AckRequest; next: () => Promise<void> } | null>(null);

  const guard = (request: AckRequest, next: () => Promise<void>) => setPending({ request, next });

  const modal = pending ? (
    <PurchaseAckModal
      request={pending.request}
      onSigned={async () => {
        const next = pending.next;
        setPending(null);
        await next();
      }}
      onClose={() => setPending(null)}
    />
  ) : null;

  return { guard, modal };
}
