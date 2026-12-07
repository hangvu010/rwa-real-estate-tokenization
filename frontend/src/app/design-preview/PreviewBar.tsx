"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const PAGES = [
  { href: "/design-preview", label: "Hệ thiết kế" },
  { href: "/design-preview/issuer-assets", label: "Issuer: Tài sản" },
  { href: "/design-preview/offering", label: "Issuer: Đợt chào bán" },
  { href: "/design-preview/property", label: "Nhà đầu tư: Trang tài sản" },
];

export function PreviewBar() {
  const path = usePathname();
  return (
    <div className="ds-preview-bar">
      <span>Bản xem trước hệ thiết kế P0. Dữ liệu mẫu, không gọi backend hay chain.</span>
      <nav aria-label="Trang xem trước">
        {PAGES.map((p) => (
          <Link key={p.href} href={p.href} aria-current={path === p.href ? "page" : undefined}>
            {p.label}
          </Link>
        ))}
      </nav>
    </div>
  );
}
