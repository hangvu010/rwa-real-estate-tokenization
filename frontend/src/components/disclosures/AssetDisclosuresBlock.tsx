"use client";

import { useState } from "react";
import { Tag } from "@/components/ds/primitives";
import { useLanguage } from "@/context/LanguageContext";
import { api, type DisclosureItem } from "@/lib/api";
import { friendlyError, isoTime, shortAddr } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";

function safeFileHref(uri: string): string | null {
  const u = (uri || "").trim();
  if (!u) return null;
  if (u.startsWith("https://") || u.startsWith("http://")) return u;
  if (u.startsWith("ipfs://")) {
    const cid = u.slice("ipfs://".length).replace(/^ipfs\//, "");
    if (!cid || cid.includes("..") || cid.includes(":")) return null;
    return `https://ipfs.io/ipfs/${cid}`;
  }
  return null;
}

function verifyLabel(
  t: (k: string, fb: string) => string,
  res: { matched: boolean; offline?: boolean },
): string {
  if (res.offline) return t("disc.verifyOffline", "Chưa thể đối chiếu với sổ cái (offline)");
  return res.matched
    ? t("disc.verifyOk", "Hash khớp sổ cái")
    : t("disc.verifyFail", "Hash không khớp hoặc chưa neo");
}

export function AssetDisclosuresBlock({ assetId }: { assetId: number }) {
  const { t } = useLanguage();
  const { busy, run } = useBusy();
  const [loadErr, setLoadErr] = useState("");
  const [verifyMsg, setVerifyMsg] = useState<Record<number, string>>({});
  const [expanded, setExpanded] = useState<Record<number, boolean>>({});

  const listQ = useData(
    () => api.listDisclosures(assetId),
    (e) => setLoadErr(friendlyError(e)),
    assetId,
  );

  const published = (listQ.data ?? []).filter((r) => r.status === "published");

  async function onVerify(id: number) {
    await run(`ver-${id}`, async () => {
      try {
        const res = await api.verifyDisclosure(id);
        setVerifyMsg((m) => ({ ...m, [id]: verifyLabel(t, res) }));
      } catch (ex) {
        setVerifyMsg((m) => ({ ...m, [id]: friendlyError(ex) }));
      }
    });
  }

  if (loadErr) {
    return <p className="ds-error text-sm">{loadErr}</p>;
  }

  if (!listQ.data) {
    return <p className="ds-faint text-sm">{t("common.loading", "Đang tải…")}</p>;
  }

  if (published.length === 0) {
    return <p className="ds-faint text-sm">{t("disc.assetEmpty", "Chưa có công bố công khai.")}</p>;
  }

  return (
    <ul className="ds-check">
      {published.map((row: DisclosureItem) => {
        const open = !!expanded[row.id];
        const fileHref = safeFileHref(row.file_uri);
        return (
          <li key={row.id}>
            <Tag tone={row.category === "extraordinary" ? "action" : "review"}>
              {row.category === "extraordinary"
                ? t("disc.badge.extraordinary", "Bất thường")
                : t("disc.badge.periodic", "Định kỳ")}
            </Tag>
            <span>
              <strong>{row.title}</strong>
              <span className="block ds-faint">
                {t(`disc.kind.${row.kind}`, row.kind)}
                {row.period ? ` · ${row.period}` : ""}
                {row.halt_trading ? ` · ${t("disc.haltedTag", "Có tạm dừng GD")}` : ""}
              </span>
              {row.published_at ? (
                <span className="block ds-faint num">
                  {t("disc.publishedAt", "Công bố lúc")} {isoTime(row.published_at)}
                </span>
              ) : null}
              <span className="block ds-hash num">{shortAddr(`0x${row.file_sha256}`)}</span>
              {row.registry_tx ? (
                <span className="block ds-hash num">tx {shortAddr(row.registry_tx)}</span>
              ) : null}
              {open ? (
                <span className="block ds-stack" style={{ marginTop: 6, gap: 4 }}>
                  {row.body ? <span className="ds-muted">{row.body}</span> : (
                    <span className="ds-faint">{t("disc.noBody", "Không có nội dung văn bản.")}</span>
                  )}
                  {fileHref ? (
                    <a className="ds-link" href={fileHref} target="_blank" rel="noreferrer">
                      {t("disc.openFile", "Mở tệp đính kèm")}
                    </a>
                  ) : row.file_uri ? (
                    <span className="ds-faint num">{row.file_uri}</span>
                  ) : null}
                </span>
              ) : null}
              <span style={{ display: "flex", gap: 12, marginTop: 4, flexWrap: "wrap" }}>
                <button
                  className="ds-link"
                  type="button"
                  onClick={() => setExpanded((m) => ({ ...m, [row.id]: !open }))}
                >
                  {open ? t("disc.collapse", "Thu gọn") : t("disc.expand", "Xem nội dung")}
                </button>
                <button
                  className="ds-link"
                  type="button"
                  disabled={busy === `ver-${row.id}`}
                  onClick={() => void onVerify(row.id)}
                >
                  {t("disc.verifyBtn", "Đối chiếu hash")}
                </button>
              </span>
              {verifyMsg[row.id] ? <span className="block ds-muted">{verifyMsg[row.id]}</span> : null}
            </span>
          </li>
        );
      })}
    </ul>
  );
}
