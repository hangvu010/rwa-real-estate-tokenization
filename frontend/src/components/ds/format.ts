const nf = new Intl.NumberFormat("vi-VN");
const nf2 = new Intl.NumberFormat("vi-VN", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

export const num = (n: number) => nf.format(n);
export const pct = (n: number) => `${nf2.format(n)}%`;
export const date = (iso: string) => {
  const [y, m, d] = iso.split("-");
  return `${d}/${m}/${y}`;
};
