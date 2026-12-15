"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Lock, Wallet } from "lucide-react";
import { AuthFrame } from "@/components/AuthBrandPanel";
import { api, type PublicConfig } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { friendlyError } from "@/lib/format";
import { connectWallet, injectedProvider, personalSign, walletLinkMessage } from "@/lib/wallet";

/**
 * Investor self-registration. The investor either links their own MetaMask wallet (proved with a
 * personal_sign of walletLinkMessage) or the backend hands out one of the funded lab wallets #5..#9,
 * files a pending KYC (CCCD encrypted with AES-256-GCM, only the last 4 digits shown) and
 * notifies compliance. The email is used for payment OTP and receipts.
 */
export default function RegisterPage() {
  const { user, adopt } = useAuth();
  const router = useRouter();
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [slots, setSlots] = useState<{ total: number; free: number } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [ownWallet, setOwnWallet] = useState(false);
  const [hasProvider, setHasProvider] = useState(false);

  useEffect(() => {
    if (user) router.replace("/dashboard");
  }, [user, router]);

  useEffect(() => {
    api.config().then(setConfig).catch(() => setConfig(null));
    api.registerSlots().then(setSlots).catch(() => setSlots(null));
    setHasProvider(injectedProvider() != null);
  }, []);

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    const password = String(fd.get("password") || "");
    if (password !== String(fd.get("password2") || "")) {
      setError("Mật khẩu nhập lại không khớp");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const username = String(fd.get("username") || "").trim().toLowerCase();
      let wallet: { wallet_address?: string; wallet_signature?: string } = {};
      if (ownWallet) {
        const address = await connectWallet();
        wallet = { wallet_address: address, wallet_signature: await personalSign(address, walletLinkMessage(username, address)) };
      }
      const res = await api.register({
        ...wallet,
        username,
        password,
        display_name: String(fd.get("display_name") || "").trim(),
        email: String(fd.get("email") || "").trim(),
        full_name: String(fd.get("full_name") || "").trim(),
        cccd: String(fd.get("cccd") || "").trim(),
        note: String(fd.get("note") || ""),
      });
      adopt(res.access_token, res.user);
      router.replace("/dashboard");
    } catch (err) {
      setError(friendlyError(err));
      setBusy(false);
    }
  }

  const full = !ownWallet && slots != null && slots.free === 0;

  return (
    <AuthFrame
      config={config}
      nav={
        <Link href="/login" className="ds-btn ds-btn-quiet ds-btn-sm">
          Đã có tài khoản? Đăng nhập
        </Link>
      }
    >
      <h1>Đăng ký nhà đầu tư</h1>
      <p className="ds-muted" style={{ marginTop: 6 }}>
        Bạn tự ký mọi giao dịch bằng ví của mình. Hồ sơ KYC được bộ phận Tuân thủ duyệt trước khi bạn mua được token
        {slots ? `; còn ${slots.free}/${slots.total} ví lab cấp sẵn` : ""}.
      </p>

      {error && (
        <p className="ds-err-box" role="alert" style={{ marginTop: 16 }}>
          {error}
        </p>
      )}
      {full && (
        <p className="ds-note warn" style={{ marginTop: 16 }}>
          Đã hết ví lab để cấp. Dùng ví MetaMask của bạn, hoặc nhờ quản trị thêm EXTRA_LAB_KEYS.
        </p>
      )}

      <form className="ds-panel" style={{ marginTop: 24 }} onSubmit={onSubmit}>
        <div className="ds-panel-head">
          <h2>Tài khoản</h2>
        </div>
        <div className="ds-panel-body ds-grid2">
          <div className="ds-field">
            <label htmlFor="username">Tên đăng nhập</label>
            <input id="username" className="ds-input" name="username" required pattern="[a-z0-9][a-z0-9._\-]{2,39}" title="3–40 ký tự: chữ thường, số, dấu . _ -" placeholder="nguyenvana…" autoComplete="username" spellCheck={false} />
          </div>
          <div className="ds-field">
            <label htmlFor="display_name">Tên hiển thị</label>
            <input id="display_name" className="ds-input" name="display_name" required placeholder="Nguyễn Văn A…" autoComplete="nickname" />
          </div>
          <div className="ds-field" style={{ gridColumn: "1 / -1" }}>
            <label htmlFor="email">Email</label>
            <input id="email" className="ds-input" name="email" type="email" required placeholder="ban@example.com…" autoComplete="email" spellCheck={false} />
            <span className="ds-hint">Nhận mã OTP khi thanh toán và biên nhận giao dịch</span>
          </div>
          <div className="ds-field">
            <label htmlFor="password">Mật khẩu</label>
            <input id="password" className="ds-input" name="password" type="password" minLength={8} required autoComplete="new-password" />
            <span className="ds-hint">Ít nhất 8 ký tự</span>
          </div>
          <div className="ds-field">
            <label htmlFor="password2">Nhập lại mật khẩu</label>
            <input id="password2" className="ds-input" name="password2" type="password" minLength={8} required autoComplete="new-password" />
          </div>
        </div>
        <div className="ds-panel-head" style={{ borderTop: "1px solid var(--ds-line)" }}>
          <h2>Hồ sơ KYC</h2>
          <span className="ds-faint">
            <Lock className="inline h-3.5 w-3.5" aria-hidden="true" strokeWidth={1.5} /> CCCD mã hóa AES-256-GCM, không lên chain
          </span>
        </div>
        <div className="ds-panel-body ds-grid2">
          <div className="ds-field">
            <label htmlFor="full_name">Họ tên theo CCCD</label>
            <input id="full_name" className="ds-input" name="full_name" required autoComplete="name" />
          </div>
          <div className="ds-field">
            <label htmlFor="cccd">Số CCCD</label>
            <input id="cccd" className="ds-input num" name="cccd" required inputMode="numeric" pattern="\d{12}" maxLength={12} autoComplete="off" />
            <span className="ds-hint">12 chữ số</span>
          </div>
          <div className="ds-field" style={{ gridColumn: "1 / -1" }}>
            <label htmlFor="note">Ghi chú cho Tuân thủ</label>
            <input id="note" className="ds-input" name="note" placeholder="Quốc tịch, nguồn vốn…" autoComplete="off" />
          </div>
          <fieldset className="ds-field" style={{ gridColumn: "1 / -1", border: 0, padding: 0, margin: 0 }}>
            <legend className="ds-legend">Ví nhận token</legend>
            <div className="ds-grid2">
              <label className={`ds-choice${!ownWallet ? " is-on" : ""}`}>
                <input type="radio" name="wallet_mode" checked={!ownWallet} onChange={() => setOwnWallet(false)} />
                <span>
                  <strong>Ví lab cấp sẵn</strong>
                  <small>Nhập khóa lab vào MetaMask để ký</small>
                </span>
              </label>
              <label className={`ds-choice${ownWallet ? " is-on" : ""}${hasProvider ? "" : " is-off"}`}>
                <input type="radio" name="wallet_mode" checked={ownWallet} disabled={!hasProvider} onChange={() => setOwnWallet(true)} />
                <span>
                  <strong>
                    <Wallet className="inline h-3.5 w-3.5" aria-hidden="true" strokeWidth={1.5} /> Ví MetaMask của tôi
                  </strong>
                  <small>{hasProvider ? "Ký một tin nhắn để chứng minh bạn giữ ví" : "Chưa thấy ví trình duyệt"}</small>
                </span>
              </label>
            </div>
          </fieldset>
        </div>
        <div className="ds-wizard-foot" style={{ padding: "16px 20px", borderTop: "1px solid var(--ds-line)" }}>
          <span className="ds-faint">Sau khi đăng ký, hồ sơ chuyển tới Tuân thủ</span>
          <button className="ds-btn ds-btn-primary" type="submit" disabled={busy || full}>
            {busy ? "Đang tạo tài khoản…" : "Đăng ký"}
          </button>
        </div>
      </form>
    </AuthFrame>
  );
}
