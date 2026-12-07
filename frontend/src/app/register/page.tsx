"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Lock, Wallet } from "lucide-react";
import { AuthBrandPanel } from "@/components/AuthBrandPanel";
import { LanguageSwitcher } from "@/components/ui/LanguageSwitcher";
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
    <main className="grid min-h-screen bg-[#F4F1EA] text-[#141413] lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
      <AuthBrandPanel config={config} />
      <section className="flex flex-col px-5 py-7 sm:px-10">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-4 font-mono text-xs">
            <Link href="/login" className="text-[#141413]/60 transition-colors hover:text-[#1B2A24]">
              ← Đăng nhập
            </Link>
            <span className="text-[#B8844A]/50">/</span>
            <Link href="/" className="text-[#141413]/60 transition-colors hover:text-[#1B2A24]">
              Trang chủ
            </Link>
          </div>
          <LanguageSwitcher />
        </div>

        <div className="mx-auto w-full max-w-lg flex-1 py-8">
          <div className="mb-1 font-mono text-[11px] font-semibold tracking-[0.2em] text-[#B8844A] uppercase">
            Khởi tạo ví &amp; hồ sơ KYC
          </div>
          <h1 className="text-2xl font-bold tracking-tight text-[#141413]">
            Đăng ký{" "}
            <span className="font-cormorant italic font-semibold text-[#B8844A]">nhà đầu tư</span>
          </h1>
          <p className="mt-1.5 text-[13px] leading-relaxed text-[#141413]/65">
            Dùng ví MetaMask của bạn, hoặc nhận một ví lab đã cấp sẵn ETH trên mạng lab
            {slots ? ` (còn ${slots.free}/${slots.total} ví)` : ""}. Bạn tự ký mọi giao dịch mua, bán, nhận cổ tức bằng
            ví; hồ sơ KYC được gửi tới bộ phận Tuân thủ để duyệt trước khi giao dịch.
          </p>

          {error && (
            <p className="mt-4 rounded-xl border border-[#A63A3A]/20 bg-[#FBF0F0] px-3.5 py-2.5 text-[13px] text-[#A63A3A]">
              {error}
            </p>
          )}
          {full && (
            <p className="mt-4 rounded-xl border border-[#B8844A]/35 bg-[#F8EFE2] px-3.5 py-2.5 text-[13px] text-[#8F622C]">
              Đã hết ví lab để cấp. Liên hệ quản trị để thêm EXTRA_LAB_KEYS.
            </p>
          )}

          <form className="card mt-5 grid grid-cols-2 gap-3.5 p-5 sm:p-6" onSubmit={onSubmit}>
            <div className="col-span-2 font-mono text-[10.5px] font-semibold tracking-[0.16em] text-[#B8844A] uppercase">
              Tài khoản
            </div>
            <label className="block">
              <span className="label">Tên đăng nhập</span>
              <input className="input" name="username" required pattern="[a-z0-9][a-z0-9._\-]{2,39}" title="3–40 ký tự: chữ thường, số, dấu . _ -" placeholder="nguyenvana" />
            </label>
            <label className="block">
              <span className="label">Tên hiển thị</span>
              <input className="input" name="display_name" required placeholder="Nguyễn Văn A" />
            </label>
            <label className="col-span-2 block">
              <span className="label">Email (nhận OTP thanh toán và biên nhận)</span>
              <input className="input" name="email" type="email" required placeholder="ban@example.com" />
            </label>
            <label className="block">
              <span className="label">Mật khẩu (≥ 8 ký tự)</span>
              <input className="input" name="password" type="password" minLength={8} required autoComplete="new-password" />
            </label>
            <label className="block">
              <span className="label">Nhập lại mật khẩu</span>
              <input className="input" name="password2" type="password" minLength={8} required autoComplete="new-password" />
            </label>

            <div className="col-span-2 mt-2 border-t border-[#1B2A24]/10 pt-3 font-mono text-[10.5px] font-semibold tracking-[0.16em] text-[#B8844A] uppercase">
              Hồ sơ KYC
            </div>
            <label className="block">
              <span className="label">Họ tên theo CCCD</span>
              <input className="input" name="full_name" required />
            </label>
            <label className="block">
              <span className="label">Số CCCD (12 số)</span>
              <input className="input" name="cccd" required inputMode="numeric" pattern="\d{12}" maxLength={12} />
            </label>
            <label className="col-span-2 block">
              <span className="label">Ghi chú (tùy chọn)</span>
              <input className="input" name="note" placeholder="Quốc tịch, nguồn vốn…" />
            </label>
            <p className="col-span-2 flex items-start gap-2 rounded-xl bg-[#FAF8F4] px-3 py-2.5 text-xs text-[#141413]/65">
              <Lock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#B8844A]" strokeWidth={1.75} />
              <span>
                Số CCCD được mã hóa AES-256-GCM trong cơ sở dữ liệu, không bao giờ ghi lên blockchain; chỉ bộ phận Tuân thủ
                xem được bản đầy đủ (có ghi nhật ký).
              </span>
            </p>
            <fieldset className="col-span-2">
              <legend className="label">Ví nhận token</legend>
              <div className="mt-1 grid grid-cols-1 gap-2 sm:grid-cols-2 text-[13px]">
                <label className={`flex cursor-pointer items-start gap-2 rounded-xl border px-3 py-2.5 ${!ownWallet ? "border-[#1B2A24]/45 bg-white" : "border-[#1B2A24]/12"}`}>
                  <input type="radio" name="wallet_mode" className="mt-1" checked={!ownWallet} onChange={() => setOwnWallet(false)} />
                  <span>
                    <span className="block font-semibold">Ví lab cấp sẵn</span>
                    <span className="block text-xs text-[#141413]/60">Nhập khóa lab vào MetaMask để ký</span>
                  </span>
                </label>
                <label
                  className={`flex items-start gap-2 rounded-xl border px-3 py-2.5 ${hasProvider ? "cursor-pointer" : "cursor-not-allowed opacity-55"} ${ownWallet ? "border-[#1B2A24]/45 bg-white" : "border-[#1B2A24]/12"}`}
                >
                  <input type="radio" name="wallet_mode" className="mt-1" checked={ownWallet} disabled={!hasProvider} onChange={() => setOwnWallet(true)} />
                  <span>
                    <span className="flex items-center gap-1.5 font-semibold"><Wallet className="h-3.5 w-3.5" strokeWidth={1.75} />Ví MetaMask của tôi</span>
                    <span className="block text-xs text-[#141413]/60">
                      {hasProvider ? "Ký một tin nhắn để chứng minh bạn giữ ví" : "Chưa thấy ví trình duyệt"}
                    </span>
                  </span>
                </label>
              </div>
            </fieldset>
            <button className="btn col-span-2" type="submit" disabled={busy || full}>
              {busy ? "Đang tạo tài khoản…" : "Đăng ký"}
            </button>
          </form>
        </div>
      </section>
    </main>
  );
}
