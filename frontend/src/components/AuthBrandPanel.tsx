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
            B
          </div>
          <div>
            <div className="text-base font-bold tracking-tight text-[#F4F1EA]">Cổng Đầu Tư BĐS</div>
            <div className="font-mono text-[10px] uppercase tracking-[0.18em] text-[#D7BC8D]/85">
              Bất Động Sản Số · Minh Bạch &amp; An Toàn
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
            Nền tảng đồng sở hữu bất động sản với hồ sơ pháp lý được đối chiếu đầy đủ, quy định đầu tư rõ ràng
            và thanh toán bằng USD tiện lợi ngay trên trình duyệt.
          </p>
        </div>
      </div>

      <ul className="relative z-10 space-y-5 border-t border-[#F4F1EA]/12 pt-8 text-[13px]">
        <li className="flex gap-3.5">
          <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-[#D7BC8D]/25 bg-[#F4F1EA]/[0.06]">
            <Building2 className="h-4 w-4 text-[#D7BC8D]" strokeWidth={1.75} />
          </span>
          <span>
            <b className="text-[#F4F1EA]">Cổ phần hóa từng bất động sản</b>
            <br />
            <span className="text-xs text-[#F4F1EA]/65">
              Hồ sơ pháp lý được lưu trữ an toàn và đối chiếu tính toàn vẹn trước khi mở bán.
            </span>
          </span>
        </li>
        <li className="flex gap-3.5">
          <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-[#D7BC8D]/25 bg-[#F4F1EA]/[0.06]">
            <ShieldCheck className="h-4 w-4 text-emerald-300" strokeWidth={1.75} />
          </span>
          <span>
            <b className="text-[#F4F1EA]">Kiểm soát tuân thủ tự động</b>
            <br />
            <span className="text-xs text-[#F4F1EA]/65">
              Tự động kiểm tra xác minh danh tính, trần sở hữu nước ngoài 30%, số nhà đầu tư tối đa và thời gian nắm giữ.
            </span>
          </span>
        </li>
        <li className="flex gap-3.5">
          <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-[#D7BC8D]/25 bg-[#F4F1EA]/[0.06]">
            <Lock className="h-4 w-4 text-[#D7BC8D]" strokeWidth={1.75} />
          </span>
          <span>
            <b className="text-[#F4F1EA]">Phân quyền độc lập &amp; bảo mật thông tin</b>
            <br />
            <span className="text-xs text-[#F4F1EA]/65">
              Tách biệt Quản trị viên, Bộ phận tuân thủ, Đơn vị phát hành và Nhà đầu tư; thông tin CCCD được mã hóa riêng tư.
            </span>
          </span>
        </li>
      </ul>

      <div className="relative z-10 flex items-center justify-between border-t border-[#F4F1EA]/12 pt-5 font-mono text-[11px] text-[#F4F1EA]/65">
        <span className="inline-flex items-center gap-2 text-emerald-300">
          <span className="h-2 w-2 rounded-full bg-emerald-400 animate-pulse" />
          <span>{config ? "Hệ thống đang hoạt động" : "Đang kiểm tra kết nối…"}</span>
        </span>
        <span>{config?.ipfs ? "Kho hồ sơ sẵn sàng" : "Phiên bản mô phỏng"}</span>
      </div>
    </aside>
  );
}
