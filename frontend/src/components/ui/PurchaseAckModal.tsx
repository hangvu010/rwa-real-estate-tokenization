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
      className="fixed inset-0 z-[80] flex items-center justify-center bg-[#141413]/65 p-4 backdrop-blur-[2px]"
      onClick={(e) => e.target === e.currentTarget && !busy && onClose()}
    >
      <div className="w-full max-w-lg overflow-hidden rounded-2xl border border-[#1B2A24]/15 bg-white shadow-[0_24px_60px_-16px_rgba(20,20,19,0.45)]">
        <div className="flex items-center justify-between border-b border-[#1B2A24]/10 bg-[#FAF8F4] px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <div className="grid h-9 w-9 place-items-center rounded-xl bg-[#1B2A24]/10 text-[#1B2A24]">
              <FileSignature className="h-4 w-4 text-[#B8844A]" strokeWidth={1.75} />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-[#141413]">Xác nhận đã đọc hồ sơ pháp lý</h3>
              <p className="text-[11px] text-[#141413]/55">Bước 1/2 trước khi thanh toán</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            className="rounded-lg p-1.5 text-[#141413]/45 hover:bg-[#EAE5DA]/70 hover:text-[#141413]"
          >
            <X className="h-4 w-4" strokeWidth={1.75} />
          </button>
        </div>

        <div className="space-y-3 px-5 py-4 text-[13px]">
          {!typed && !error && <div className="text-[#141413]/60">Đang chuẩn bị thông tin xác nhận…</div>}
          {typed && m && (
            <>
              <div className="rounded-xl border border-[#1B2A24]/12 bg-[#F4F1EA]/70 px-3.5 py-2.5">
                <div className="font-semibold text-[#141413]">
                  Mua {tokens(String(m.amount))} {request.symbol} · {usdc(String(m.pricePerToken))} / cổ phần
                </div>
                <div className="mt-0.5 text-xs text-[#141413]/65">
                  Hồ sơ pháp lý: <b>{typed.deed.filename}</b> (đã được Đơn vị phát hành và Bộ phận tuân thủ xác nhận)
                </div>
                <div className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-[11px] text-[#141413]/60">
                  <span>
                    Tài khoản xác nhận: <span className="mono">{shortAddr(typed.signer)}</span>
                  </span>
                  <span>Hiệu lực đến: {new Date(Number(m.deadline) * 1000).toLocaleTimeString("vi-VN")}</span>
                </div>
              </div>
              <details className="rounded-xl border border-[#1B2A24]/10 px-3.5 py-2 text-xs text-[#141413]/70">
                <summary className="cursor-pointer font-medium text-[#B8844A] hover:text-[#1B2A24]">
                  Xem thông tin đối chiếu
                </summary>
                <dl className="mono mt-2 grid grid-cols-[120px_1fr] gap-x-2 gap-y-1 text-[11px] break-all text-[#141413]/80">
                  <dt className="font-sans text-[#141413]/50">Sổ lưu xác nhận</dt>
                  <dd>{typed.typed_data.domain.verifyingContract}</dd>
                  <dt className="font-sans text-[#141413]/50">Mã đối chiếu hồ sơ</dt>
                  <dd>{String(m.documentHash)}</dd>
                  <dt className="font-sans text-[#141413]/50">Số thứ tự</dt>
                  <dd>{String(m.nonce)}</dd>
                  <dt className="font-sans text-[#141413]/50">Mã xác nhận</dt>
                  <dd>{typed.digest}</dd>
                  <dt className="font-sans text-[#141413]/50">Mã ví người ký</dt>
                  <dd>{typed.signer}</dd>
                </dl>
              </details>
              <label className="flex items-start gap-2 text-xs text-[#141413]/80">
                <input type="checkbox" className="mt-0.5" checked={agree} onChange={(e) => setAgree(e.target.checked)} />
                <span>Tôi đã đọc hồ sơ pháp lý của bất động sản này và đồng ý mua với số lượng, đơn giá trên.</span>
              </label>
              <p className="text-[11px] text-[#141413]/55">
                Hệ thống sẽ ghi nhận xác nhận điện tử cho tài khoản của bạn trước khi chuyển sang bước thanh toán.
              </p>
            </>
          )}
          {error && <div className="rounded-xl bg-[#FBF0F0] px-3 py-2 text-xs text-[#A63A3A]">{error}</div>}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-[#1B2A24]/10 bg-[#FAF8F4] px-5 py-3">
          <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={onClose}>
            Hủy
          </button>
          <button type="button" className="btn btn-sm" disabled={busy || !typed || !agree} onClick={() => void sign()}>
            {busy ? "Đang xác nhận…" : "Xác nhận & tiếp tục"}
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
