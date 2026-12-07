import { Shell } from "@/components/ds/Shell";
import { AssetTag, Button, CapBar, Field, KycTag, OfferingTag, Tag } from "@/components/ds/primitives";
import { OFFERING as O, RENT, RENT_NET } from "@/components/ds/mock";
import { date, num, pct } from "@/components/ds/format";
import { FloorPlan } from "../FloorPlan";

const BUY = 20;

export default function PropertyPreview() {
  const netYield = (RENT_NET / O.valuation) * 100;
  const grossYield = (RENT.gross / O.valuation) * 100;
  const cost = BUY * O.price;
  return (
    <Shell role="investor" current="Khám phá tài sản" user={{ name: "Nguyễn Thị Minh Anh", role: "Nhà đầu tư, KYC cấp 1" }}>
      <div className="ds-crumbs">
        <a href="#">Khám phá tài sản</a> / Lam Sơn Residence B-1207
      </div>
      <div className="ds-pagehead">
        <div>
          <div className="ds-row" style={{ marginBottom: 8 }}>
            <AssetTag state="offering" />
            <OfferingTag state={O.state} />
          </div>
          <h1>Căn hộ 2PN Lam Sơn Residence, B-1207</h1>
          <p>
            Phường An Khánh, TP. Hồ Chí Minh. Căn hộ 74 m², tầng 12, đang cho thuê theo hợp đồng 24 tháng đến 09/2027.
            Tài sản do Công ty TNHH SPV Lam Sơn B1207 đứng tên.
          </p>
        </div>
      </div>

      <div className="ds-split">
        <div className="ds-stack" style={{ gap: 28 }}>
          <figure className="ds-photo" style={{ margin: 0 }}>
            <FloorPlan />
            <figcaption>Mặt bằng minh họa, chưa phải ảnh thật</figcaption>
          </figure>

          <dl className="ds-figures" style={{ margin: 0 }}>
            <div>
              <dt>Định giá độc lập</dt>
              <dd>
                {num(O.valuation)}
                <small>mUSDC</small>
              </dd>
            </div>
            <div>
              <dt>Lợi suất ròng dự kiến</dt>
              <dd>
                {pct(netYield)}
                <small>/năm</small>
              </dd>
            </div>
            <div>
              <dt>Tiền thuê hiện tại</dt>
              <dd>
                {num(RENT.monthly)}
                <small>mUSDC/tháng</small>
              </dd>
            </div>
            <div>
              <dt>Tổng cung tối đa</dt>
              <dd>
                {num(O.maxSupply)}
                <small>token</small>
              </dd>
            </div>
          </dl>

          <section aria-labelledby="fin">
            <h2 id="fin" style={{ marginBottom: 4 }}>
              Dòng tiền dự kiến 12 tháng
            </h2>
            <p className="ds-muted" style={{ fontSize: 13, marginBottom: 12 }}>
              Lợi suất gộp {pct(grossYield)}. Phân phối hằng quý bằng mUSDC theo số token tại thời điểm chụp sổ.
            </p>
            <div className="ds-panel">
              <table className="ds-table">
                <tbody>
                  {RENT.lines.map((l) => (
                    <tr key={l.label}>
                      <td>{l.label}</td>
                      <td className="r num">{num(l.value)}</td>
                    </tr>
                  ))}
                  <tr>
                    <td>
                      <strong>Dự kiến phân phối cho người nắm token</strong>
                    </td>
                    <td className="r num">
                      <strong>{num(RENT_NET)}</strong>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>

          <section aria-labelledby="legal" className="ds-stack">
            <h2 id="legal">Pháp lý</h2>
            <div className="ds-seal">
              <div className="ds-seal-mark" aria-hidden="true">
                GCN
                <br />
                đã đối chiếu
              </div>
              <dl className="ds-dl">
                <dt>Giấy chứng nhận</dt>
                <dd className="num">Seri DE 103944, số vào sổ CS 02218, cấp 21/06/2024</dd>
                <dt>Thửa đất, tờ bản đồ</dt>
                <dd>Thửa 128, tờ bản đồ 42</dd>
                <dt>Người sở hữu</dt>
                <dd>Công ty TNHH SPV Lam Sơn B1207 (đăng ký biến động 02/10/2026)</dd>
                <dt>Hình thức, thời hạn</dt>
                <dd>Sở hữu riêng, lâu dài</dd>
              </dl>
            </div>
            <ul className="ds-check" aria-label="Kiểm tra điều kiện chuyển nhượng theo Điều 45 Luật Đất đai 2024">
              <li>
                <Tag tone="good">Đạt</Tag>
                <span>Không có tranh chấp, xác nhận của UBND phường An Khánh ngày 18/09/2026</span>
              </li>
              <li>
                <Tag tone="good">Đạt</Tag>
                <span>Không bị kê biên, không áp dụng biện pháp khẩn cấp tạm thời</span>
              </li>
              <li>
                <Tag tone="good">Đạt</Tag>
                <span>Đã giải chấp khoản vay ngân hàng, văn bản giải chấp ngày 25/09/2026</span>
              </li>
              <li>
                <Tag tone="action">Lưu ý</Tag>
                <span>Hợp đồng thuê hiện tại hết hạn 09/2027; gia hạn chưa được bảo đảm</span>
              </li>
            </ul>
          </section>

          <section aria-labelledby="docs">
            <h2 id="docs" style={{ marginBottom: 12 }}>
              Tài liệu công bố
            </h2>
            <div className="ds-panel">
              <table className="ds-table">
                <thead>
                  <tr>
                    <th>Tài liệu</th>
                    <th>Người ký</th>
                    <th>Mã băm trên DocumentRegistry</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>Bản công bố thông tin chào bán (Mẫu 01)</td>
                    <td>Issuer, Compliance</td>
                    <td className="num ds-muted">0x9c41…e07b</td>
                  </tr>
                  <tr>
                    <td>Chứng thư thẩm định giá, 2 đơn vị</td>
                    <td>2 thẩm định viên</td>
                    <td className="num ds-muted">0x52af…1d90</td>
                  </tr>
                  <tr>
                    <td>Điều lệ SPV và hợp đồng quản lý tài sản</td>
                    <td>Issuer, Pháp lý</td>
                    <td className="num ds-muted">0x0be3…a6c2</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>
        </div>

        <aside className="ds-panel ds-sticky" aria-labelledby="buy">
          <div className="ds-panel-head">
            <h2 id="buy">Đợt chào bán 1</h2>
            <span className="ds-muted" style={{ fontSize: 13 }}>
              Đóng {date(O.closes)}
            </span>
          </div>
          <div className="ds-panel-body ds-stack">
            <div className="ds-row" style={{ justifyContent: "space-between", alignItems: "baseline" }}>
              <span className="num" style={{ fontSize: 31, fontWeight: 600 }}>
                {O.price}
                <span style={{ fontSize: 14, fontWeight: 500 }} className="ds-muted">
                  {" "}
                  mUSDC/token
                </span>
              </span>
              <span className="ds-muted" style={{ fontSize: 13 }}>
                {O.investors} nhà đầu tư
              </span>
            </div>
            <CapBar raised={O.raised} softCap={O.softCap} hardCap={O.hardCap} />
            <p className="ds-note">
              Tiền của bạn nằm trong hợp đồng ký quỹ tới khi đợt đóng. Không đạt soft cap thì được hoàn 100%. Bạn rút được
              lệnh tới hết ngày {date(O.cancelUntil)}.
            </p>
            <hr className="ds-rule" />
            <div className="ds-row" style={{ justifyContent: "space-between" }}>
              <KycTag state="tier1" />
              <span className="ds-muted" style={{ fontSize: 13 }}>
                Hạn mức cấp 1: tối đa {num(O.tier1Max)} token
              </span>
            </div>
            <Field id="qty" label="Số token đặt mua" hint={`Tối thiểu ${O.minTokens} token. Còn ${num(O.offeredTokens - O.soldTokens)} token.`}>
              <div className="ds-affix">
                <input id="qty" className="ds-input num" defaultValue={BUY} inputMode="numeric" />
                <span>token</span>
              </div>
            </Field>
            <dl className="ds-dl" style={{ gridTemplateColumns: "1fr auto" }}>
              <dt>Thành tiền</dt>
              <dd className="num">{num(cost)} mUSDC</dd>
              <dt>Phí phát hành</dt>
              <dd>Issuer trả</dd>
              <dt>Khóa chuyển nhượng</dt>
              <dd>Không áp dụng</dd>
            </dl>
            <Button variant="primary" size="lg" block>
              Đặt mua {BUY} token
            </Button>
            <p className="ds-faint" style={{ fontSize: 12 }}>
              Bước tiếp theo: xác nhận đã đọc bản công bố, nhập OTP và ký trong ví.
            </p>
          </div>
        </aside>
      </div>
    </Shell>
  );
}
