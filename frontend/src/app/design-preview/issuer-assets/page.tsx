"use client";

import { useState } from "react";
import { Shell } from "@/components/ds/Shell";
import { AssetTag, Button, Field, ProcessTrack } from "@/components/ds/primitives";
import { ASSETS, ASSET_GROUPS } from "@/components/ds/mock";
import { date, num } from "@/components/ds/format";

const WIZARD = [
  { t: "Thông tin tài sản", s: "Loại, địa chỉ, diện tích, hiện trạng" },
  { t: "Giấy chứng nhận", s: "Sổ hồng hoặc sổ đỏ" },
  { t: "Điều kiện chuyển nhượng", s: "Tranh chấp, thế chấp, quy hoạch" },
  { t: "Ảnh và hiện trạng", s: "Ảnh, bản vẽ, hợp đồng thuê" },
  { t: "Định giá độc lập", s: "Ít nhất 2 thẩm định viên" },
  { t: "SPV và sang tên", s: "Pháp nhân đứng tên tài sản" },
  { t: "Điều khoản chào bán", s: "Giá, soft cap, hard cap, lockup" },
];
const CURRENT = 1;

export default function IssuerAssetsPreview() {
  const [group, setGroup] = useState("all");
  const g = ASSET_GROUPS.find((x) => x.key === group)!;
  const rows = g.states ? ASSETS.filter((a) => g.states!.includes(a.state)) : ASSETS;

  return (
    <Shell role="issuer" current="Tài sản" user={{ name: "Công ty CP Lam Sơn Land", role: "Chủ tài sản, đã KYB" }}>
      <div className="ds-pagehead">
        <div>
          <h1>Tài sản</h1>
          <p>
            Mỗi bất động sản đi qua thẩm định pháp lý, định giá độc lập, SPV và hai khóa duyệt trước khi được phát hành
            token. Token chỉ được mint khi đợt chào bán đạt soft cap.
          </p>
        </div>
        <Button variant="primary">Tạo hồ sơ tài sản</Button>
      </div>

      <section className="ds-panel" aria-labelledby="wiz-title" style={{ marginBottom: 28 }}>
        <div className="ds-panel-head">
          <div>
            <h2 id="wiz-title">Biệt thự Bãi Dài</h2>
            <p className="ds-muted" style={{ fontSize: 13, marginTop: 2 }}>
              Hồ sơ nháp, lưu tự động lúc 09:12. Bước {CURRENT + 1} trên {WIZARD.length}.
            </p>
          </div>
          <AssetTag state="draft" />
        </div>
        <div className="ds-wizard">
          <ol className="ds-steps">
            {WIZARD.map((st, i) => (
              <li key={st.t} className={i < CURRENT ? "done" : i === CURRENT ? "now" : ""} aria-current={i === CURRENT ? "step" : undefined}>
                <b>{i < CURRENT ? "✓" : i + 1}</b>
                <span>
                  {st.t}
                  <small>{st.s}</small>
                </span>
              </li>
            ))}
          </ol>
          <div className="ds-wizard-body">
            <div>
              <h3>Giấy chứng nhận quyền sử dụng đất, quyền sở hữu nhà</h3>
              <p className="ds-muted" style={{ marginTop: 4, fontSize: 13 }}>
                Nhập đúng như trên giấy. Tệp scan được lưu mã hóa; chỉ mã băm SHA-256 được ghi lên DocumentRegistry.
              </p>
            </div>
            <div className="ds-drop">
              <div>
                <strong>GCN_BaiDai_2mat.pdf</strong>
                <div className="ds-faint" style={{ fontSize: 12 }}>
                  2 trang, 3,4 MB. Đã đọc OCR: 8 trên 9 trường, cần bạn kiểm tra lại.
                </div>
              </div>
              <Button size="sm">Thay tệp</Button>
            </div>
            <div className="ds-grid3">
              <Field id="gcn-serial" label="Số phát hành (seri)">
                <input id="gcn-serial" className="ds-input num" defaultValue="DĐ 482915" />
              </Field>
              <Field id="gcn-book" label="Số vào sổ cấp GCN">
                <input id="gcn-book" className="ds-input num" defaultValue="CS 07731" />
              </Field>
              <Field id="gcn-date" label="Ngày cấp">
                <input id="gcn-date" className="ds-input num" defaultValue="14/03/2023" />
              </Field>
              <Field id="gcn-parcel" label="Thửa đất số">
                <input id="gcn-parcel" className="ds-input num" defaultValue="219" />
              </Field>
              <Field id="gcn-map" label="Tờ bản đồ số">
                <input id="gcn-map" className="ds-input num" defaultValue="11" />
              </Field>
              <Field id="gcn-area" label="Diện tích đất">
                <div className="ds-affix">
                  <input id="gcn-area" className="ds-input num" defaultValue="312,5" />
                  <span>m²</span>
                </div>
              </Field>
              <Field id="gcn-use" label="Mục đích sử dụng">
                <select id="gcn-use" className="ds-input" defaultValue="ODT">
                  <option value="ODT">Đất ở tại đô thị (ODT)</option>
                  <option value="ONT">Đất ở tại nông thôn (ONT)</option>
                  <option value="TMD">Đất thương mại, dịch vụ (TMD)</option>
                </select>
              </Field>
              <Field id="gcn-term" label="Thời hạn sử dụng">
                <input id="gcn-term" className="ds-input" defaultValue="Lâu dài" />
              </Field>
              <Field
                id="gcn-owner"
                label="Người sử dụng đất ghi trên GCN"
                error="OCR đọc được “Công ty CP Lam Son Land”, khác tên KYB. Kiểm tra dấu tiếng Việt."
              >
                <input id="gcn-owner" className="ds-input" aria-invalid="true" aria-describedby="gcn-owner-err" defaultValue="Công ty CP Lam Son Land" />
              </Field>
            </div>
            <div className="ds-wizard-foot">
              <Button variant="quiet">Quay lại bước 1</Button>
              <div className="ds-row">
                <span className="ds-faint" style={{ fontSize: 12 }}>Còn 1 trường cần sửa</span>
                <Button variant="primary" disabled>
                  Lưu và sang bước 3
                </Button>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section className="ds-panel" aria-labelledby="list-title">
        <div className="ds-panel-head">
          <h2 id="list-title">Hồ sơ của bạn</h2>
          <input className="ds-input" style={{ width: 260, height: 32 }} placeholder="Tìm theo tên, mã hoặc thửa đất" aria-label="Tìm hồ sơ" />
        </div>
        <div className="ds-tabs" role="tablist" aria-label="Lọc theo trạng thái">
          {ASSET_GROUPS.map((x) => {
            const n = x.states ? ASSETS.filter((a) => x.states!.includes(a.state)).length : ASSETS.length;
            return (
              <button key={x.key} role="tab" aria-selected={group === x.key} onClick={() => setGroup(x.key)}>
                {x.label}
                <span className="num">{n}</span>
              </button>
            );
          })}
        </div>
        <table className="ds-table">
          <thead>
            <tr>
              <th>Tài sản</th>
              <th>Trạng thái</th>
              <th>Tiến trình</th>
              <th className="r">Định giá (mUSDC)</th>
              <th>Việc tiếp theo</th>
              <th>Cập nhật</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((a) => (
              <tr key={a.id}>
                <td>
                  <a className="ds-asset-name" href="#">
                    {a.name}
                  </a>
                  <div className="ds-faint" style={{ fontSize: 12 }}>
                    {a.kind}, {a.address}
                  </div>
                  <div className="ds-parcel">{a.parcel}</div>
                </td>
                <td>
                  <AssetTag state={a.state} />
                </td>
                <td>
                  <ProcessTrack state={a.state} stoppedAt={a.stoppedAt} />
                </td>
                <td className="r num">{a.valuation ? num(a.valuation) : <span className="ds-faint">Chưa định giá</span>}</td>
                <td>
                  {a.next}
                  <div className="ds-faint" style={{ fontSize: 12 }}>
                    {a.handler}
                  </div>
                </td>
                <td className="num ds-muted">{date(a.updated)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </Shell>
  );
}
