"use client";

import { Building2, Lock, ShieldCheck } from "lucide-react";
import type { PublicConfig } from "@/lib/api";

export function AuthBrandPanel({ config }: { config: PublicConfig | null }) {
  return (
    <aside className="relative hidden flex-col justify-between overflow-hidden bg-slate-900 p-10 text-slate-300 lg:flex">
      <div className="flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-blue-600 text-sm font-bold text-white">RWA</div>
        <div>
          <div className="text-base font-semibold text-white">RWA Bất động sản</div>
          <div className="text-xs text-slate-400">Token hóa bất động sản trên EVM permissioned</div>
        </div>
      </div>
      <ul className="space-y-5 text-[13px]">
        <li className="flex gap-3">
          <Building2 className="mt-0.5 h-5 w-5 shrink-0 text-blue-400" strokeWidth={1.75} />
          <span>
            <b className="text-white">Token ERC-20 cho từng bất động sản</b>
            <br />
            Hồ sơ pháp lý lưu IPFS, băm SHA-256 ghi on-chain.
          </span>
        </li>
        <li className="flex gap-3">
          <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-emerald-400" strokeWidth={1.75} />
          <span>
            <b className="text-white">Tuân thủ ngay trong token</b>
            <br />
            KYC whitelist, trần sở hữu nước ngoài, giới hạn người nắm giữ, khóa sau mua sơ cấp.
          </span>
        </li>
        <li className="flex gap-3">
          <Lock className="mt-0.5 h-5 w-5 shrink-0 text-amber-400" strokeWidth={1.75} />
          <span>
            <b className="text-white">Phân tách vai trò</b>
            <br />
            Admin, Tuân thủ, Phát hành, Nhà đầu tư; PII chỉ lưu off-chain và được mã hóa.
          </span>
        </li>
      </ul>
      <div className="text-[11px] text-slate-500" data-no-i18n="true">
        {config ? `${config.network_name} · ${config.rpc_url}` : ""}
      </div>
    </aside>
  );
}
