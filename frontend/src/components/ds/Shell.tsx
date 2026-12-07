import type { ReactNode } from "react";

type Nav = { label: string; count?: number; current?: boolean };

const MENUS: Record<"issuer" | "investor", { title: string; items: Nav[] }[]> = {
  issuer: [
    {
      title: "Phát hành",
      items: [
        { label: "Tổng quan" },
        { label: "Tài sản", count: 9 },
        { label: "Đợt chào bán", count: 1 },
        { label: "Hồ sơ doanh nghiệp" },
      ],
    },
    { title: "Sau phát hành", items: [{ label: "Vận hành và thu chi" }, { label: "Phân phối" }, { label: "Công bố thông tin" }] },
  ],
  investor: [
    { title: "Đầu tư", items: [{ label: "Khám phá tài sản" }, { label: "Danh mục" }, { label: "Lệnh và giao dịch" }] },
    { title: "Quyền lợi", items: [{ label: "Thu nhập" }, { label: "Biểu quyết" }, { label: "Chứng từ và thuế" }] },
  ],
};

export function Shell({
  role,
  current,
  user,
  children,
}: {
  role: "issuer" | "investor";
  current: string;
  user: { name: string; role: string };
  children: ReactNode;
}) {
  return (
    <div className="ds-shell">
      <aside className="ds-rail">
        <div className="ds-brand">
          <span className="ds-brand-mark" aria-hidden="true">
            Đ
          </span>
          Sàn Địa Ốc Số
        </div>
        {MENUS[role].map((g) => (
          <nav className="ds-rail-group" key={g.title} aria-label={g.title}>
            <div className="ds-rail-title">{g.title}</div>
            {g.items.map((it) => (
              <a key={it.label} href="#" aria-current={it.label === current ? "page" : undefined}>
                {it.label}
                {it.count !== undefined && <span className="num">{it.count}</span>}
              </a>
            ))}
          </nav>
        ))}
        <div className="ds-rail-foot">
          <strong>{user.name}</strong>
          {user.role}
        </div>
      </aside>
      <div className="ds-main">
        <header className="ds-topbar">
          <span className="ds-muted">Mạng Besu QBFT, 4/4 validator hoạt động</span>
          <div className="ds-topbar-right">
            <span>Thông báo (2)</span>
            <span className="ds-wallet num">0x7a3f…c21e</span>
          </div>
        </header>
        <main className="ds-content">{children}</main>
      </div>
    </div>
  );
}
