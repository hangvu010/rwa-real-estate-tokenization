"use client";

import Link from "next/link";
import { Building2, Lock, ShieldCheck } from "lucide-react";
import type { PublicConfig } from "@/lib/api";

export function AuthBrandPanel({ config }: { config: PublicConfig | null }) {
  return (
    <aside className="relative hidden flex-col justify-between overflow-hidden bg-[#1B2A24] p-10 text-[#F4F1EA]/85 lg:flex">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0"
        style={{
          background:
            "radial-gradient(circle at top right, rgba(184,132,74,0.20), transparent 58%), radial-gradient(circle at bottom left, rgba(215,188,141,0.08), transparent 50%)",
        }}
      />

      <div className="relative z-10 space-y-8">
        <Link href="/" className="inline-flex items-center gap-3 group">
          <div className="flex h-10 w-10 items-center justify-center rounded-full bg-[#F4F1EA] font-cormorant text-lg font-bold italic text-[#1B2A24] shadow-xs">
            R
          </div>
          <div>
            <div className="text-base font-bold tracking-tight text-[#F4F1EA]">Cổng Bất Động Sản RWA</div>
            <div className="font-mono text-[10px] uppercase tracking-[0.18em] text-[#D7BC8D]/85">
              Token hóa Bất động sản · EVM Permissioned
            </div>
          </div>
        </Link>

        <div className="space-y-3 pt-2">
          <h2 className="text-3xl font-bold leading-[1.2] tracking-tight text-[#F4F1EA]">
            Đầu tư bất động sản{" "}
            <span className="font-cormorant italic font-semibold text-[#D7BC8D]">
              an toàn &amp; minh bạch.
            </span>
          </h2>
          <p className="text-[13px] leading-relaxed text-[#F4F1EA]/70">
            Hệ thống token hóa bất động sản chuẩn ERC-3643-style với cơ chế quản lý quyền sở hữu, chứng thư pháp lý
            trên IPFS Kubo và thanh toán mUSDC không cần cài ví ngoài.
          </p>
        </div>
      </div>

      <ul className="relative z-10 space-y-5 border-t border-[#F4F1EA]/12 pt-8 text-[13px]">
        <li className="flex gap-3.5">
          <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-[#D7BC8D]/25 bg-[#F4F1EA]/[0.06]">
            <Building2 className="h-4 w-4 text-[#D7BC8D]" strokeWidth={1.75} />
          </span>
          <span>
            <b className="text-[#F4F1EA]">Token ERC-20 cho từng bất động sản</b>
            <br />
            <span className="text-xs text-[#F4F1EA]/65">
              Hồ sơ pháp lý (.docx) lưu IPFS Kubo, băm SHA-256 ghi trực tiếp on-chain.
            </span>
          </span>
        </li>
        <li className="flex gap-3.5">
          <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-[#D7BC8D]/25 bg-[#F4F1EA]/[0.06]">
            <ShieldCheck className="h-4 w-4 text-emerald-300" strokeWidth={1.75} />
          </span>
          <span>
            <b className="text-[#F4F1EA]">Tuân thủ ngay trong _update</b>
            <br />
            <span className="text-xs text-[#F4F1EA]/65">
              KYC whitelist, trần sở hữu nước ngoài 30%, giới hạn người nắm giữ và khóa sau mua sơ cấp.
            </span>
          </span>
        </li>
        <li className="flex gap-3.5">
          <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-[#D7BC8D]/25 bg-[#F4F1EA]/[0.06]">
            <Lock className="h-4 w-4 text-[#D7BC8D]" strokeWidth={1.75} />
          </span>
          <span>
            <b className="text-[#F4F1EA]">Phân tách vai trò &amp; PII mã hóa</b>
            <br />
            <span className="text-xs text-[#F4F1EA]/65">
              Admin, Tuân thủ, Phát hành, Nhà đầu tư; CCCD mã hóa AES-256-GCM chỉ lưu off-chain.
            </span>
          </span>
        </li>
      </ul>

      <div
        className="relative z-10 flex items-center justify-between border-t border-[#F4F1EA]/12 pt-5 font-mono text-[11px] text-[#F4F1EA]/55"
        data-no-i18n="true"
      >
        <span className="inline-flex items-center gap-2 text-emerald-300">
          <span className="h-2 w-2 rounded-full bg-emerald-400 animate-pulse" />
          <span>{config ? config.network_name : "EVM Lab"}</span>
        </span>
        <span>{config ? config.rpc_url : ""}</span>
      </div>
    </aside>
  );
}
