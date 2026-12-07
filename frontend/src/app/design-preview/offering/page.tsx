import { Shell } from "@/components/ds/Shell";
import { Button, CapBar, KycTag, OfferingTag, SubscriptionTag, Tag } from "@/components/ds/primitives";
import { OFFERING as O, SUBSCRIPTIONS } from "@/components/ds/mock";
import { date, num } from "@/components/ds/format";

const STAGES = ["Nháp", "Đã lên lịch", "Đang mở", "Đạt soft cap", "Đóng đợt", "Tất toán"];
const AT = 3;

export default function OfferingPreview() {
  const fee = (O.raised * O.feeBps) / 10000;
  return (
    <Shell role="issuer" current="Đợt chào bán" user={{ name: "Công ty CP Lam Sơn Land", role: "Chủ tài sản, đã KYB" }}>
      <div className="ds-crumbs">
        <a href="#">Đợt chào bán</a> / {O.id}
      </div>
      <div className="ds-pagehead">
        <div>
          <div className="ds-row" style={{ marginBottom: 8 }}>
            <OfferingTag state={O.state} />
            <Tag tone="neutral">Chế độ NQ05: tắt</Tag>
          </div>
          <h1>Lam Sơn Residence B-1207, đợt 1</h1>
          <p>
            Mở {date(O.opens)}, đóng {date(O.closes)}. Đã vượt soft cap nên đợt sẽ thành công khi đóng, trừ khi Compliance
            tạm dừng.
          </p>
        </div>
        <div className="ds-row">
          <Button variant="danger">Tạm dừng đợt</Button>
          <Button variant="primary" disabled title="Chỉ đóng được khi hết hạn hoặc đạt hard cap">
            Đóng đợt và mint
          </Button>
        </div>
      </div>

      <section className="ds-panel" style={{ marginBottom: 24 }}>
        <div className="ds-panel-body ds-stack" style={{ gap: 20 }}>
          <ol className="ds-row" style={{ listStyle: "none", margin: 0, padding: 0, gap: 0 }} aria-label="Vòng đời đợt chào bán">
            {STAGES.map((s, i) => (
              <li
                key={s}
                aria-current={i === AT ? "step" : undefined}
                style={{
                  flex: 1,
                  padding: "8px 0 0",
                  fontSize: 13,
                  borderTop: `3px solid ${i < AT ? "var(--ds-ink-2)" : i === AT ? "var(--ds-jade)" : "var(--ds-line)"}`,
                  color: i <= AT ? "var(--ds-ink)" : "var(--ds-ink-3)",
                  fontWeight: i === AT ? 600 : 400,
                  marginRight: 4,
                }}
              >
                {s}
              </li>
            ))}
          </ol>
          <CapBar raised={O.raised} softCap={O.softCap} hardCap={O.hardCap} />
          <dl className="ds-figures" style={{ margin: 0 }}>
            <div>
              <dt>Token đã đặt</dt>
              <dd>
                {num(O.soldTokens)}
                <small>/ {num(O.offeredTokens)}</small>
              </dd>
            </div>
            <div>
              <dt>Nhà đầu tư</dt>
              <dd>{O.investors}</dd>
            </div>
            <div>
              <dt>Tiền trong ký quỹ</dt>
              <dd>
                {num(O.raised)}
                <small>mUSDC</small>
              </dd>
            </div>
            <div>
              <dt>SPV nhận nếu đóng hôm nay</dt>
              <dd>
                {num(Math.floor(O.raised - fee))}
                <small>sau phí 1,5%</small>
              </dd>
            </div>
          </dl>
        </div>
      </section>

      <div className="ds-split" style={{ gridTemplateColumns: "minmax(0,1fr) 340px" }}>
        <section className="ds-panel" aria-labelledby="subs">
          <div className="ds-panel-head">
            <h2 id="subs">Lệnh đặt mua gần đây</h2>
            <Button size="sm">Xuất CSV</Button>
          </div>
          <table className="ds-table">
            <thead>
              <tr>
                <th>Nhà đầu tư</th>
                <th>Hạng KYC</th>
                <th className="r">Token</th>
                <th className="r">mUSDC</th>
                <th>Thời điểm</th>
                <th>Trạng thái</th>
              </tr>
            </thead>
            <tbody>
              {SUBSCRIPTIONS.map((s) => (
                <tr key={s.who + s.at}>
                  <td>
                    {s.who}
                    {s.foreign && <div className="ds-faint" style={{ fontSize: 12 }}>Người nước ngoài</div>}
                  </td>
                  <td>
                    <KycTag state={s.kyc} />
                  </td>
                  <td className="r num">{num(s.tokens)}</td>
                  <td className="r num">{num(s.tokens * O.price)}</td>
                  <td className="num ds-muted nowrap">{s.at}</td>
                  <td>
                    <SubscriptionTag state={s.state} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        <aside className="ds-panel" aria-labelledby="terms">
          <div className="ds-panel-head">
            <h2 id="terms">Điều khoản đã khóa</h2>
          </div>
          <div className="ds-panel-body ds-stack">
            <dl className="ds-dl" style={{ gridTemplateColumns: "1fr auto" }}>
              <dt>Giá mỗi token</dt>
              <dd className="num">{O.price} mUSDC</dd>
              <dt>Tổng cung tối đa</dt>
              <dd className="num">{num(O.maxSupply)}</dd>
              <dt>Chào bán</dt>
              <dd className="num">{num(O.offeredTokens)} token</dd>
              <dt>Chủ tài sản giữ lại</dt>
              <dd className="num">{num(O.retainedTokens)} token</dd>
              <dt>Khóa phần giữ lại</dt>
              <dd>{O.lockupMonths} tháng</dd>
              <dt>Tối thiểu mỗi lệnh</dt>
              <dd className="num">{O.minTokens} token</dd>
              <dt>Tối đa KYC cấp 1</dt>
              <dd className="num">{num(O.tier1Max)} token</dd>
              <dt>Tối đa KYC cấp 2</dt>
              <dd className="num">{num(O.tier2Max)} token</dd>
            </dl>
            <p className="ds-note warn">
              1 lệnh đang bị giữ vì KYC của nhà đầu tư đã hết hạn. Lệnh này không được mint cho tới khi Compliance quyết định
              hoàn tiền hay cho giữ.
            </p>
            <p className="ds-faint" style={{ fontSize: 12 }}>
              Các tham số này được ghi vào OfferingEscrow khi mở đợt và không đổi được nữa.
            </p>
          </div>
        </aside>
      </div>
    </Shell>
  );
}
