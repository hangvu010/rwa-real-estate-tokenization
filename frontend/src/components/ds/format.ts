function activeLocale(): string {
  if (typeof window === "undefined") return "vi-VN";
  try {
    return window.localStorage.getItem("rwa_platform_lang") === "en" ? "en-US" : "vi-VN";
  } catch {
    return "vi-VN";
  }
}

export const num = (n: number) => new Intl.NumberFormat(activeLocale()).format(n);
export const pct = (n: number) =>
  `${new Intl.NumberFormat(activeLocale(), { minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(n)}%`;
export const date = (iso: string) => {
  const [y, m, d] = iso.split("-");
  return activeLocale() === "en-US" ? `${m}/${d}/${y}` : `${d}/${m}/${y}`;
};
