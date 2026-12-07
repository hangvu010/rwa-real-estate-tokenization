import { AssetTag, Button, CapBar, Field, KycTag, OfferingTag, ProcessTrack, SubscriptionTag } from "@/components/ds/primitives";
import { ASSET_STATES, KYC_STATES, OFFERING_STATES, SUBSCRIPTION_STATES, type AssetState, type KycState, type OfferingState, type SubscriptionState } from "@/components/ds/states";

const COLORS = [
  { name: "Mực", hex: "#142030", use: "Chữ chính, thanh điều hướng" },
  { name: "Giấy", hex: "#EEF1F4", use: "Nền trang" },
  { name: "Ngọc", hex: "#0D6A5B", use: "Hành động chính, tiền, đang chào bán" },
  { name: "Sổ hồng", hex: "#B0305A", use: "Chỉ dành cho giấy tờ pháp lý, thửa đất" },
  { name: "Lam", hex: "#2C5584", use: "Đang chờ người khác xử lý, viền focus" },
  { name: "Hổ phách", hex: "#8A5300", use: "Cần bạn xử lý, cảnh báo" },
  { name: "Đỏ", hex: "#AD2417", use: "Từ chối, thất bại, hoàn tiền" },
  { name: "Đường kẻ", hex: "#D3D9E0", use: "Viền bảng và khung" },
];

const TYPE = [
  { size: 39, label: "39 / Số liệu lớn", sample: "134.400 mUSDC", cond: true },
  { size: 31, label: "31 / Tiêu đề trang", sample: "Căn hộ 2PN Lam Sơn Residence", cond: true },
  { size: 20, label: "20 / Tiêu đề khối", sample: "Đợt chào bán 1", cond: true },
  { size: 16, label: "16 / Tiêu đề nhỏ", sample: "Giấy chứng nhận quyền sử dụng đất", cond: true },
  { size: 14, label: "14 / Thân", sample: "Tiền của bạn nằm trong hợp đồng ký quỹ tới khi đợt đóng.", cond: false },
  { size: 13, label: "13 / Bảng, nhãn", sample: "Thửa 128, tờ bản đồ 42. Phường An Khánh, TP. Hồ Chí Minh", cond: false },
  { size: 12, label: "12 / Ghi chú", sample: "Tối thiểu 2 token. Còn 763 token.", cond: false },
];

export default function DesignSystemPreview() {
  return (
    <main className="ds-content" style={{ maxWidth: 1180, margin: "0 auto" }}>
      <div className="ds-pagehead">
        <div>
          <h1>Hệ thiết kế Sổ cái</h1>
          <p>
            Giao diện cho một sàn tài sản có phép: dày thông tin, ít trang trí, mọi màu đều mang nghĩa. Ngọc dành cho tiền
            và hành động, hồng sổ hồng chỉ dành cho giấy tờ pháp lý. Chữ IBM Plex Sans cho nội dung, Plex Sans Condensed cho
            tiêu đề và con số.
          </p>
        </div>
      </div>

      <div className="ds-stack" style={{ gap: 40 }}>
        <section aria-labelledby="c">
          <h2 id="c" style={{ marginBottom: 14 }}>
            Màu
          </h2>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(8, 1fr)", gap: 12 }}>
            {COLORS.map((c) => (
              <div className="ds-swatch" key={c.hex}>
                <div style={{ background: c.hex, borderBottom: "1px solid var(--ds-line)" }} />
                <div>
                  <strong>{c.name}</strong>
                  <span className="num">{c.hex}</span>
                  <br />
                  {c.use}
                </div>
              </div>
            ))}
          </div>
        </section>

        <section aria-labelledby="t">
          <h2 id="t" style={{ marginBottom: 14 }}>
            Chữ
          </h2>
          <div className="ds-panel">
            <table className="ds-table">
              <tbody>
                {TYPE.map((t) => (
                  <tr key={t.size}>
                    <td className="ds-muted" style={{ width: 170 }}>
                      {t.label}
                    </td>
                    <td
                      style={{
                        fontSize: t.size,
                        fontFamily: t.cond ? "var(--ds-font-figure)" : undefined,
                        fontWeight: t.cond ? 600 : 400,
                        lineHeight: 1.25,
                      }}
                    >
                      {t.sample}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <div className="ds-grid2" style={{ gap: 32 }}>
          <section aria-labelledby="b" className="ds-stack">
            <h2 id="b">Nút</h2>
            <div className="ds-row">
              <Button variant="primary">Đặt mua 20 token</Button>
              <Button>Lưu nháp</Button>
              <Button variant="danger">Tạm dừng đợt</Button>
              <Button variant="quiet">Xem bản công bố</Button>
            </div>
            <div className="ds-row">
              <Button variant="primary" size="sm">
                Duyệt
              </Button>
              <Button size="sm">Xuất CSV</Button>
              <Button variant="primary" disabled>
                Đóng đợt và mint
              </Button>
            </div>
            <p className="ds-note">Một màn hình chỉ có một nút ngọc. Nút bị khóa luôn kèm lý do ngay bên cạnh hoặc trong title.</p>
          </section>

          <section aria-labelledby="i" className="ds-stack">
            <h2 id="i">Ô nhập</h2>
            <div className="ds-grid2">
              <Field id="p1" label="Giá mỗi token" hint="Mặc định 50 mUSDC, Issuer đổi được theo tài sản">
                <div className="ds-affix">
                  <input id="p1" className="ds-input num" defaultValue="50" />
                  <span>mUSDC</span>
                </div>
              </Field>
              <Field id="p2" label="Soft cap" error="Soft cap phải nhỏ hơn hard cap 134.400">
                <input id="p2" className="ds-input num" aria-invalid="true" aria-describedby="p2-err" defaultValue="140.000" />
              </Field>
              <Field id="p3" label="Ngày mở bán" hint="Công bố ít nhất 15 ngày trước">
                <input id="p3" className="ds-input num" defaultValue="24/11/2026" />
              </Field>
              <Field id="p4" label="Mã tài sản">
                <input id="p4" className="ds-input" defaultValue="LSR-02" disabled />
              </Field>
            </div>
          </section>
        </div>

        <section aria-labelledby="s" className="ds-stack">
          <h2 id="s">Thẻ trạng thái</h2>
          <p className="ds-muted">
            Màu theo việc ai đang cầm hồ sơ: xám là chưa bắt đầu, lam là đang chờ người khác, hổ phách là cần bạn, ngọc là đã
            qua hoặc đang chạy, đỏ là thất bại, hồng là bước pháp lý.
          </p>
          <div className="ds-panel">
            <table className="ds-table">
              <tbody>
                <tr>
                  <td style={{ width: 170 }} className="ds-muted">
                    Hồ sơ tài sản
                  </td>
                  <td>
                    <div className="ds-row" style={{ gap: 8 }}>
                      {(Object.keys(ASSET_STATES) as AssetState[]).map((s) => (
                        <AssetTag key={s} state={s} />
                      ))}
                    </div>
                  </td>
                </tr>
                <tr>
                  <td className="ds-muted">Đợt chào bán</td>
                  <td>
                    <div className="ds-row" style={{ gap: 8 }}>
                      {(Object.keys(OFFERING_STATES) as OfferingState[]).map((s) => (
                        <OfferingTag key={s} state={s} />
                      ))}
                    </div>
                  </td>
                </tr>
                <tr>
                  <td className="ds-muted">Lệnh đặt mua</td>
                  <td>
                    <div className="ds-row" style={{ gap: 8 }}>
                      {(Object.keys(SUBSCRIPTION_STATES) as SubscriptionState[]).map((s) => (
                        <SubscriptionTag key={s} state={s} />
                      ))}
                    </div>
                  </td>
                </tr>
                <tr>
                  <td className="ds-muted">KYC nhà đầu tư</td>
                  <td>
                    <div className="ds-row" style={{ gap: 8 }}>
                      {(Object.keys(KYC_STATES) as KycState[]).map((s) => (
                        <KycTag key={s} state={s} />
                      ))}
                    </div>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <div className="ds-grid2" style={{ gap: 32 }}>
          <section aria-labelledby="tr" className="ds-stack">
            <h2 id="tr">Tiến trình hồ sơ</h2>
            <div className="ds-panel">
              <table className="ds-table">
                <tbody>
                  {(
                    [
                      ["draft", undefined],
                      ["valuation", undefined],
                      ["needs_info", "legal_review"],
                      ["rejected", "legal_review"],
                      ["offering", undefined],
                    ] as [AssetState, AssetState | undefined][]
                  ).map(([s, at]) => (
                    <tr key={s}>
                      <td>
                        <AssetTag state={s} />
                      </td>
                      <td>
                        <ProcessTrack state={s} stoppedAt={at} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
          <section aria-labelledby="cap" className="ds-stack">
            <h2 id="cap">Thanh gọi vốn</h2>
            <div className="ds-panel ds-panel-body ds-stack" style={{ gap: 28 }}>
              <CapBar raised={52300} softCap={80640} hardCap={134400} />
              <CapBar raised={96250} softCap={80640} hardCap={134400} />
            </div>
            <p className="ds-note">Lam khi chưa tới soft cap, ngọc khi đã qua. Mốc soft cap và hard cap luôn hiện số cụ thể.</p>
          </section>
        </div>
      </div>
    </main>
  );
}
