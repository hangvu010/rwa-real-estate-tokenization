"use client";

/*
 * Khung chung cho Đăng nhập / Đăng ký theo hệ "Sổ cái": nền giấy, thanh trên có dấu thương hiệu,
 * cột chính là biểu mẫu, cột phụ là sổ quy trình (thông tin thật về cách tài sản lên sàn), không ảnh nền, không gradient.
 */
import Link from "next/link";
import type { ReactNode } from "react";
import type { PublicConfig } from "@/lib/api";
import { APP_NAME, APP_TAGLINE } from "@/lib/brand";
import { LanguageSwitcher } from "@/components/ui/LanguageSwitcher";

const STEPS = [
  { n: "01", t: "Hồ sơ pháp lý", d: "Issuer nộp GCN, SPV và tổng cung; Compliance đối chiếu 6 điều kiện chuyển nhượng." },
  { n: "02", t: "Token hóa có phép", d: "Token ERC-3643 tổng cung cố định; chỉ ví đã KYC mới được nhận hoặc chuyển." },
  { n: "03", t: "Chào bán qua ký quỹ", d: "Tiền nằm trong OfferingEscrow; không đạt soft cap thì hoàn 100%." },
  { n: "04", t: "Vận hành minh bạch", d: "Cổ tức Merkle, biểu quyết, định giá và nhật ký nối chuỗi băm neo lên chain." },
];

export function AuthFrame({ config, nav, children }: { config: PublicConfig | null; nav: ReactNode; children: ReactNode }) {
  return (
    <div className="ds-auth">
      <header className="ds-auth-top">
        <Link href="/" className="ds-auth-brand" aria-label={`${APP_NAME}, về trang chủ`}>
          <span className="ds-brand-mark" aria-hidden="true">Đ</span>
          <span>
            <strong>{APP_NAME}</strong>
            <small>{APP_TAGLINE}</small>
          </span>
        </Link>
        <div className="ds-row">
          {nav}
          <LanguageSwitcher />
        </div>
      </header>
      <div className="ds-auth-grid">
        <main id="main" className="ds-auth-main">
          {children}
        </main>
        <aside className="ds-auth-side" aria-label="Cách một tài sản lên sàn">
          <h2>Một tài sản lên sàn qua bốn bước có kiểm soát</h2>
          <ol className="ds-ledger-steps">
            {STEPS.map((s) => (
              <li key={s.n}>
                <span className="num">{s.n}</span>
                <div>
                  <strong>{s.t}</strong>
                  <p>{s.d}</p>
                </div>
              </li>
            ))}
          </ol>
          <p className="ds-auth-net" data-no-i18n="true">
            <span className={`ds-net-dot${config ? " is-up" : ""}`} aria-hidden="true" />
            {config ? config.network_name || config.chain : "Đang kết nối mạng lab…"}
          </p>
        </aside>
      </div>
    </div>
  );
}

