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
  t: (k: string, fb?: string) => string,
  res: { matched: boolean; offline?: boolean },
): string {
  if (res.offline) return t("disc.verifyOffline");
  return res.matched ? t("disc.verifyOk") : t("disc.verifyFail");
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
    return <p className="ds-faint text-sm">{t("ops.common.loading")}</p>;
  }

  if (published.length === 0) {
    return <p className="ds-faint text-sm">{t("disc.assetEmpty")}</p>;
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
                ? t("disc.badge.extraordinary")
                : t("disc.badge.periodic")}
            </Tag>
            <span>
              <strong>{row.title}</strong>
              <span className="block ds-faint">
                {t(`disc.kind.${row.kind}`, row.kind)}
                {row.period ? ` · ${row.period}` : ""}
                {row.halt_trading ? ` · ${t("disc.haltedTag")}` : ""}
              </span>
              {row.published_at ? (
                <span className="block ds-faint num">
                  {t("disc.publishedAt")} {isoTime(row.published_at)}
                </span>
              ) : null}
              {open ? (
                <span className="block ds-stack" style={{ marginTop: 6, gap: 4 }}>
                  {row.body ? (
                    <span className="ds-muted">{row.body}</span>
                  ) : (
                    <span className="ds-faint">{t("disc.noBody")}</span>
                  )}
                  {fileHref ? (
                    <a className="ds-link" href={fileHref} target="_blank" rel="noreferrer">
                      {t("disc.openFile")}
                    </a>
                  ) : row.file_uri ? (
                    <span className="ds-faint num">{row.file_uri}</span>
                  ) : null}
                </span>
              ) : null}
              <details className="mt-1 text-xs text-[var(--muted)]">
                <summary className="cursor-pointer">{t("ops.techDetails")}</summary>
                <span className="block ds-hash num">{shortAddr(`0x${row.file_sha256}`)}</span>
                {row.registry_tx ? (
                  <span className="block ds-hash num">{shortAddr(row.registry_tx)}</span>
                ) : null}
              </details>
              <span style={{ display: "flex", gap: 12, marginTop: 4, flexWrap: "wrap" }}>
                <button
                  className="ds-link"
                  type="button"
                  onClick={() => setExpanded((m) => ({ ...m, [row.id]: !open }))}
                >
                  {open ? t("disc.collapse") : t("disc.expand")}
                </button>
                <button
                  className="ds-link"
                  type="button"
                  disabled={busy === `ver-${row.id}`}
                  onClick={() => void onVerify(row.id)}
                >
                  {t("disc.verifyBtn")}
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
