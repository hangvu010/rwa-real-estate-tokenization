/** Mặt bằng căn hộ vẽ bằng SVG, dùng thay ảnh thật trong bản xem trước. */
export function FloorPlan() {
  const wall = "#142030";
  return (
    <svg viewBox="0 0 640 300" role="img" aria-label="Mặt bằng minh họa căn hộ 2 phòng ngủ, 74 m²" style={{ display: "block", width: "100%", height: "auto", background: "#f4f6f8" }}>
      <g fill="none" stroke={wall} strokeWidth="5">
        <rect x="40" y="30" width="560" height="240" />
        <line x1="250" y1="30" x2="250" y2="170" />
        <line x1="400" y1="30" x2="400" y2="170" />
        <line x1="40" y1="170" x2="160" y2="170" />
        <line x1="210" y1="170" x2="360" y2="170" />
        <line x1="440" y1="170" x2="600" y2="170" />
      </g>
      <g stroke="#a9b3bf" strokeWidth="1.5" fill="none">
        <path d="M160 170 A50 50 0 0 1 210 120" />
        <path d="M360 170 A40 40 0 0 0 400 130" />
      </g>
      <rect x="40" y="262" width="560" height="8" fill="#b0305a" opacity="0.18" />
      <g fontFamily="var(--ds-font)" fontSize="14" fill="#3f4b5a">
        <text x="110" y="100">Phòng ngủ 1</text>
        <text x="110" y="118" fontSize="12">14,2 m²</text>
        <text x="290" y="100">Phòng ngủ 2</text>
        <text x="290" y="118" fontSize="12">10,8 m²</text>
        <text x="460" y="100">Bếp và ăn</text>
        <text x="460" y="118" fontSize="12">12,5 m²</text>
        <text x="270" y="225">Phòng khách</text>
        <text x="270" y="243" fontSize="12">24,6 m²</text>
        <text x="48" y="292" fontSize="12">Ban công hướng Đông Nam</text>
      </g>
    </svg>
  );
}
