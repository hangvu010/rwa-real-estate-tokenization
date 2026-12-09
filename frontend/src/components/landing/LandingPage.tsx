"use client";

/*
 * Trang giới thiệu theo hệ "Sổ cái": nền giấy, chữ Plex, bảng và đường kẻ thay cho lưới thẻ.
 * Không có số liệu bịa: khối "đợt chào bán" ở hero ghi rõ là ví dụ minh họa; mọi câu mô tả là tính năng có thật trong repo.
 */
import Link from "next/link";
import { useEffect, useState } from "react";
import { api, API_URL, type PublicConfig } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { APP_NAME, APP_TAGLINE } from "@/lib/brand";
import { LanguageSwitcher } from "@/components/ui/LanguageSwitcher";

const FLOW = [
  { n: "01", t: "Hồ sơ pháp lý", who: "Issuer, Compliance", d: "Issuer nộp thông tin tài sản, mã băm bản scan GCN và pháp nhân SPV. Compliance đối chiếu sáu điều kiện chuyển nhượng và định giá độc lập." },
  { n: "02", t: "Duyệt niêm yết", who: "Admin", d: "Admin nền tảng duyệt sau Compliance; hai người khác nhau, mỗi bước ghi vào nhật ký nối chuỗi băm." },
  { n: "03", t: "Token hóa", who: "Issuer", d: "Token ERC-3643 với tổng cung cố định. Issuer không tự mint được; chỉ hợp đồng ký quỹ mint khi đợt chào bán thành công." },
  { n: "04", t: "Chào bán qua ký quỹ", who: "Nhà đầu tư", d: "Tiền đăng ký nằm trong OfferingEscrow. Đạt soft cap thì phân bổ token; không đạt thì mỗi người tự nhận lại 100%." },
  { n: "05", t: "Vận hành", who: "Mọi vai trò", d: "Cổ tức trả theo cây Merkle, biểu quyết có timelock, định giá định kỳ; thị trường thứ cấp chỉ khớp giữa ví đã KYC." },
];

const GUARDS = [
  { t: "Ký quỹ có điều kiện", d: "Không chạm được tiền của nhà đầu tư trước khi đợt chào bán đạt soft cap. Rút đăng ký được tới 48 giờ trước khi đóng." },
  { t: "Danh tính trên chain", d: "Claim ONCHAINID theo bậc KYC và nơi cư trú; token từ chối chuyển tới ví chưa xác minh." },
  { t: "Hạn mức theo bậc KYC", d: "Mỗi đợt đặt hạn mức riêng cho bậc 1 và bậc 2; backend và hợp đồng cùng kiểm tra." },
  { t: "Nhật ký không sửa được", d: "Mọi chuyển trạng thái nối chuỗi băm; đầu chuỗi được neo lên RiskAnchor để ai cũng đối chiếu được." },
];

const ROLES = [
  { r: "Nhà đầu tư", can: "Đăng ký mua bằng ví của mình, rút đăng ký, nhận hoàn tiền, nhận cổ tức, biểu quyết", cannot: "Giao dịch trước khi KYC được duyệt" },
  { r: "Issuer", can: "Lập hồ sơ, token hóa tài sản đã duyệt, lên lịch đợt chào bán, chốt và phân bổ", cannot: "Tự duyệt hồ sơ của mình, mint thêm token" },
  { r: "Compliance", can: "Duyệt KYC, thẩm định pháp lý, tạm dừng đợt, đóng băng ví, neo nhật ký", cannot: "Phát hành tài sản" },
  { r: "Admin", can: "Duyệt niêm yết, quản lý vai trò qua multisig", cannot: "Thay Compliance duyệt KYC hay pháp lý" },
  { r: "Thẩm định viên", can: "Ước tính AI và ký chứng thư định giá EIP-712 lên ValuationOracle", cannot: "Duyệt hồ sơ hay giao dịch thay NĐT" },
  { r: "Quản lý vận hành", can: "Theo dõi tài sản vận hành và danh sách đợt chào bán", cannot: "Phát hành token hay duyệt KYC" },
  { r: "Kiểm toán", can: "Đọc nhật ký băm, đối chiếu Chain–DB và xuất báo cáo CSV", cannot: "Thực hiện bất kỳ thao tác ghi hoặc giao dịch nào" },
];

export function LandingPage() {
  const { user } = useAuth();
  const [config, setConfig] = useState<PublicConfig | null>(null);
  useEffect(() => {
    api.config().then(setConfig).catch(() => setConfig(null));
  }, []);

  return (
    <div className="ds-land">
      <a href="#main" className="ds-skip">
        Bỏ qua tới nội dung
      </a>
      <header className="ds-auth-top ds-land-top">
        <Link href="/" className="ds-auth-brand">
          <span className="ds-brand-mark" aria-hidden="true">Đ</span>
          <span>
            <strong>{APP_NAME}</strong>
            <small>{APP_TAGLINE}</small>
          </span>
        </Link>
        <nav aria-label="Trang giới thiệu" className="ds-land-nav">
          <Link href="/assets">Danh mục tài sản</Link>
          <a href="#quy-trinh">Quy trình</a>
          <a href="#bao-ve">Bảo vệ nhà đầu tư</a>
          <a href="#vai-tro">Vai trò</a>
        </nav>
        <div className="ds-row">
          <LanguageSwitcher />
          {user ? (
            <Link href="/dashboard" className="ds-btn ds-btn-primary">
              Vào bảng điều khiển
            </Link>
          ) : (
            <>
              <Link href="/login" className="ds-btn ds-btn-quiet">
                Đăng nhập
              </Link>
              <Link href="/register" className="ds-btn ds-btn-primary">
                Đăng ký nhà đầu tư
              </Link>
            </>
          )}
        </div>
      </header>

      <main id="main">
        <section className="ds-land-hero">
          <div>
            <p className="ds-land-kicker">Bất động sản có giấy chứng nhận, chia thành token</p>
            <h1>Sở hữu một phần tài sản thật, với tiền nằm trong ký quỹ cho tới khi đợt chào bán thành công.</h1>
            <p className="ds-land-lead">
              {APP_NAME} đưa căn hộ, nhà phố và đất nền đã thẩm định pháp lý lên một sổ cái chung. Mỗi token gắn với một
              SPV đứng tên tài sản; chỉ ví đã KYC mới được nắm giữ.
            </p>
            <div className="ds-row" style={{ marginTop: 28 }}>
              <Link
                href={user ? (user.role_label === "appraiser" ? "/dashboard" : "/dashboard/offerings") : "/register"}
                className="ds-btn ds-btn-primary ds-btn-lg"
              >
                {user ? (user.role_label === "appraiser" ? "Vào bảng điều khiển" : "Xem đợt chào bán") : "Mở tài khoản nhà đầu tư"}
              </Link>
              <Link href="/assets" className="ds-btn ds-btn-secondary ds-btn-lg">
                Danh mục tài sản
              </Link>
              <a href="#quy-trinh" className="ds-btn ds-btn-quiet ds-btn-lg">
                Xem quy trình
              </a>
            </div>
          </div>

          <figure className="ds-panel ds-land-sample" aria-label="Ví dụ minh họa một đợt chào bán">
            <div className="ds-panel-head">
              <span>
                <span className="ds-tag ds-tone-good">Đang mở</span>
              </span>
              <figcaption className="ds-faint">Ví dụ minh họa</figcaption>
            </div>
            <div className="ds-panel-body ds-stack">
              <div>
                <strong className="ds-land-sample-title">Căn hộ 2 phòng ngủ, 74 m²</strong>
                <p className="ds-faint">SPV đứng tên, GCN đã đối chiếu</p>
              </div>
              <dl className="ds-land-sample-figs">
                <div>
                  <dt>Giá</dt>
                  <dd className="num">50 mUSDC</dd>
                </div>
                <div>
                  <dt>Soft cap</dt>
                  <dd className="num">900 token</dd>
                </div>
                <div>
                  <dt>Hard cap</dt>
                  <dd className="num">1.800 token</dd>
                </div>
              </dl>
              <div className="ds-cap-bar" aria-hidden="true">
                <div className="ds-cap-fill below" style={{ width: "38%" }} />
                <div className="ds-cap-mark" style={{ left: "50%" }} />
              </div>
              <ul className="ds-check">
                <li>
                  <span className="ds-tag ds-tone-good">Đạt</span>
                  <span>Không tranh chấp, không thế chấp</span>
                </li>
                <li>
                  <span className="ds-tag ds-tone-good">Đạt</span>
                  <span>Chủ sở hữu trên GCN khớp SPV</span>
                </li>
              </ul>
            </div>
          </figure>
        </section>

        <section id="quy-trinh" className="ds-land-section" aria-labelledby="flow-h">
          <div className="ds-land-head">
            <h2 id="flow-h">Từ giấy chứng nhận tới token, năm bước và ba người duyệt</h2>
            <p>Mỗi bước là một trạng thái của máy trạng thái có kiểm vai trò; không bước nào bị bỏ qua.</p>
          </div>
          <div className="ds-panel">
            <table className="ds-table ds-land-table">
              <thead>
                <tr>
                  <th style={{ width: 56 }}>Bước</th>
                  <th style={{ width: 220 }}>Việc</th>
                  <th style={{ width: 180 }}>Ai làm</th>
                  <th>Điều được bảo đảm</th>
                </tr>
              </thead>
              <tbody>
                {FLOW.map((f) => (
                  <tr key={f.n}>
                    <td className="num ds-land-step">{f.n}</td>
                    <td>
                      <strong>{f.t}</strong>
                    </td>
                    <td className="ds-muted">{f.who}</td>
                    <td>{f.d}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section id="bao-ve" className="ds-land-section ds-land-split" aria-labelledby="guard-h">
          <div className="ds-land-head">
            <h2 id="guard-h">Bảo vệ nhà đầu tư nằm trong hợp đồng, không nằm trong lời hứa</h2>
            <p>Các quy tắc dưới đây được hợp đồng thông minh và backend cùng thực thi; vi phạm thì giao dịch bị từ chối.</p>
          </div>
          <dl className="ds-land-guards">
            {GUARDS.map((g) => (
              <div key={g.t}>
                <dt>{g.t}</dt>
                <dd>{g.d}</dd>
              </div>
            ))}
          </dl>
        </section>

        <section id="vai-tro" className="ds-land-section" aria-labelledby="roles-h">
          <div className="ds-land-head">
            <h2 id="roles-h">Bảy vai trò tách biệt</h2>
            <p>Không ai vừa phát hành vừa tự duyệt; khóa của từng vai trò ký riêng.</p>
          </div>
          <div className="ds-panel">
            <table className="ds-table ds-land-table">
              <thead>
                <tr>
                  <th style={{ width: 160 }}>Vai trò</th>
                  <th>Được làm</th>
                  <th style={{ width: 300 }}>Không được làm</th>
                </tr>
              </thead>
              <tbody>
                {ROLES.map((r) => (
                  <tr key={r.r}>
                    <td>
                      <strong>{r.r}</strong>
                    </td>
                    <td>{r.can}</td>
                    <td className="ds-muted">{r.cannot}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="ds-land-cta" aria-labelledby="cta-h">
          <h2 id="cta-h">Môi trường lab cho đồ án, dữ liệu và token chỉ phục vụ học thuật.</h2>
          <div className="ds-row">
            <Link href="/login" className="ds-btn ds-btn-primary">
              Đăng nhập bằng tài khoản lab
            </Link>
            <a href={`${API_URL}/docs`} className="ds-btn ds-btn-secondary" target="_blank" rel="noreferrer">
              Tài liệu API
            </a>
          </div>
        </section>
      </main>

      <footer className="ds-land-foot">
        <span>
          {APP_NAME}, {APP_TAGLINE.toLowerCase()}
        </span>
        <span className="ds-row" data-no-i18n="true">
          <span className={`ds-net-dot${config ? " is-up" : ""}`} aria-hidden="true" />
          {config ? config.network_name || config.chain : "Đang kết nối mạng lab…"}
        </span>
      </footer>
    </div>
  );
}
