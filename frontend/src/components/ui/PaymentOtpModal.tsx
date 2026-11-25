"use client";

import { useEffect, useState } from "react";
import { KeyRound, Mail, ShieldCheck, X } from "lucide-react";
import { api, ApiError, type OtpAnswer, type OtpTicket } from "@/lib/api";
import { friendlyError, usdc } from "@/lib/format";

export type OtpRequest = { tx_type: "PRIMARY_BUY" | "MARKET_BUY"; target_id: number; amount: string };

/**
 * Email OTP step before a payment (ported look from the teammate OTP modal).
 * The code is bound to (tx type, target, amount) on the backend. Without SMTP the backend
 * runs in lab mode and returns the code here so the demo still works; that is shown clearly.
 */
export function PaymentOtpModal({
  request,
  onConfirm,
  onClose,
}: {
  request: OtpRequest;
  onConfirm: (otp: OtpAnswer) => Promise<void>;
  onClose: () => void;
}) {
  const [ticket, setTicket] = useState<OtpTicket | null>(null);
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [left, setLeft] = useState(0);

  const send = async () => {
    setError(null);
    setBusy(true);
    try {
      const t = await api.requestOtp(request);
      setTicket(t);
      setCode("");
      setLeft(t.ttl_seconds);
    } catch (err) {
      setError(friendlyError(err));
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    void send();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!ticket) return;
    const timer = setInterval(() => setLeft((s) => Math.max(0, s - 1)), 1000);
    return () => clearInterval(timer);
  }, [ticket]);

  const confirm = async () => {
    if (!ticket) return;
    setError(null);
    setBusy(true);
    try {
      await onConfirm({ otp_id: ticket.otp_id, otp_code: code.trim() });
    } catch (err) {
      setError(friendlyError(err));
    } finally {
      setBusy(false);
    }
  };

  const mm = String(Math.floor(left / 60)).padStart(2, "0");
  const ss = String(left % 60).padStart(2, "0");

  return (
    <div
      className="fixed inset-0 z-[80] flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-[2px]"
      onClick={(e) => e.target === e.currentTarget && !busy && onClose()}
    >
      <div className="w-full max-w-md overflow-hidden rounded-xl border border-slate-200/80 bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-200/80 bg-slate-50 px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <div className="grid h-8 w-8 place-items-center rounded-lg bg-blue-600/10 text-blue-600">
              <ShieldCheck className="h-4 w-4" strokeWidth={1.75} />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-slate-900">Xác thực thanh toán (OTP)</h3>
              <p className="text-[11px] text-slate-500">Bảo vệ 2 lớp cho giao dịch mua bằng mUSDC</p>
            </div>
          </div>
          <button type="button" onClick={onClose} disabled={busy} className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100">
            <X className="h-4 w-4" strokeWidth={1.75} />
          </button>
        </div>

        <div className="space-y-4 px-5 py-4 text-[13px]">
          {ticket && (
            <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5">
              <div className="font-medium text-slate-900">{ticket.summary}</div>
              <div className="mt-0.5 text-xs text-slate-500">
                Thanh toán: <b className="text-slate-900 tabular-nums">{usdc(ticket.cost)}</b>
              </div>
            </div>
          )}

          {ticket && ticket.delivery === "smtp" && (
            <div className="flex items-start gap-2 text-xs text-slate-600">
              <Mail className="mt-0.5 h-3.5 w-3.5 shrink-0 text-blue-600" strokeWidth={1.75} />
              <span>
                Mã 6 số đã gửi tới <b>{ticket.email_masked}</b>. Hết hạn sau{" "}
                <b className="tabular-nums">
                  {mm}:{ss}
                </b>
                , tối đa {ticket.max_attempts} lần nhập.
              </span>
            </div>
          )}

          {ticket && ticket.delivery === "lab" && (
            <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-800">
              <div className="font-semibold">Chế độ lab: chưa cấu hình SMTP</div>
              <div className="mt-0.5">
                Email {ticket.email_masked ?? ""} không được gửi thật; mã được ghi vào log backend
                {ticket.lab_code ? " và hiện ở đây" : ""}. Hết hạn sau{" "}
                <b className="tabular-nums">
                  {mm}:{ss}
                </b>
                .
              </div>
              {ticket.lab_code && (
                <div className="mt-1.5 font-mono text-base font-bold tracking-[0.3em] text-amber-900" data-no-i18n="true">
                  {ticket.lab_code}
                </div>
              )}
            </div>
          )}

          <label className="block">
            <span className="label">Mã OTP</span>
            <div className="relative">
              <KeyRound className="pointer-events-none absolute top-1/2 left-2.5 h-4 w-4 -translate-y-1/2 text-slate-400" strokeWidth={1.75} />
              <input
                className="input pl-8 font-mono tracking-[0.3em]"
                inputMode="numeric"
                autoFocus
                maxLength={6}
                value={code}
                onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
                onKeyDown={(e) => e.key === "Enter" && code.length === 6 && void confirm()}
                placeholder="••••••"
                data-no-i18n="true"
              />
            </div>
          </label>

          {error && <div className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</div>}
        </div>

        <div className="flex items-center justify-between gap-2 border-t border-slate-200/80 bg-slate-50 px-5 py-3">
          <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={() => void send()}>
            Gửi lại mã
          </button>
          <div className="flex gap-2">
            <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={onClose}>
              Hủy
            </button>
            <button
              type="button"
              className="btn btn-sm"
              disabled={busy || !ticket || code.length !== 6 || left === 0}
              onClick={() => void confirm()}
            >
              {busy ? "Đang xử lý…" : "Xác nhận & thanh toán"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

/**
 * Wraps a buy call: when the account needs OTP (backend /payments/config, or a 428 reply)
 * it opens the modal first and retries with the code. Returns the modal element to render.
 */
export function usePaymentOtp() {
  const [pending, setPending] = useState<{
    request: OtpRequest;
    pay: (otp: OtpAnswer) => Promise<void>;
  } | null>(null);

  const guard = async (request: OtpRequest, pay: (otp?: OtpAnswer) => Promise<void>) => {
    let required = false;
    try {
      required = (await api.paymentConfig()).otp_required;
    } catch {
      required = false;
    }
    if (!required) {
      try {
        await pay(undefined);
        return;
      } catch (err) {
        if (!(err instanceof ApiError) || err.status !== 428) throw err;
      }
    }
    setPending({
      request,
      pay: async (otp) => {
        await pay(otp);
        setPending(null);
      },
    });
  };

  const modal = pending ? (
    <PaymentOtpModal request={pending.request} onConfirm={pending.pay} onClose={() => setPending(null)} />
  ) : null;

  return { guard, modal };
}
