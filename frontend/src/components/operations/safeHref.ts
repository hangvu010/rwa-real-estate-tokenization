/** Only allow safe document/link schemes for <a href>. Maps ipfs:// to a public gateway. */
export function safeDocHref(uri: string | null | undefined): string | null {
  const u = (uri || "").trim();
  if (!u) return null;
  const lower = u.toLowerCase();
  if (lower.startsWith("https://") || lower.startsWith("http://")) return u;
  if (lower.startsWith("ipfs://")) {
    const path = u.slice("ipfs://".length).replace(/^ipfs\//i, "");
    return `https://ipfs.io/ipfs/${path}`;
  }
  return null;
}

export function shortHash(h: string | null | undefined): string {
  if (!h || h.length < 12) return h || "—";
  return `${h.slice(0, 8)}…${h.slice(-4)}`;
}
