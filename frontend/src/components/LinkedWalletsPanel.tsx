"use client";

import { FormEvent, useState } from "react";
import { useShell } from "@/components/AppShell";
import { Button, Field, Tag } from "@/components/ds/primitives";
import type { Tone } from "@/components/ds/states";
import { useLanguage } from "@/context/LanguageContext";
import { api, type LinkedWallet } from "@/lib/api";
import { isoTime, shortAddr } from "@/lib/format";
import { useBusy, useData } from "@/lib/useData";
import { connectWallet, personalSign } from "@/lib/wallet";

const STATUS_TONE: Record<LinkedWallet["status"], Tone> = {
  pending: "review",
  approving: "action",
  approved: "good",
  unlinking: "action",
  rejected: "bad",
  unlinked: "closed",
};

export function LinkedWalletsPanel({ compact = false }: { compact?: boolean }) {
  const { t } = useLanguage();
  const { notify, fail } = useShell();
  const { data, reload } = useData(api.myLinkedWallets, fail);
  const { busy, run } = useBusy();
  const [address, setAddress] = useState("");
  const [label, setLabel] = useState("");
  const [challengeMsg, setChallengeMsg] = useState("");
  const [challengeNonce, setChallengeNonce] = useState("");
  const [signature, setSignature] = useState("");
  const canLink = Boolean(data?.identity);

  function statusLabel(status: LinkedWallet["status"]) {
    if (status === "approving") return t("comp.linkedWallets.status.approving");
    if (status === "approved") return t("comp.linkedWallets.status.approved");
    if (status === "unlinking") return t("comp.linkedWallets.status.unlinking");
    if (status === "rejected") return t("comp.linkedWallets.status.rejected");
    if (status === "unlinked") return t("comp.linkedWallets.status.unlinked");
    return t("comp.linkedWallets.status.pending");
  }

  function onGetChallenge() {
    const trimmed = address.trim();
    if (!trimmed) {
      fail(new Error(t("comp.linkedWallets.err.address")));
      return;
    }
    void run("challenge", async () => {
      try {
        const res = await api.linkedWalletChallenge(trimmed);
        setAddress(res.address);
        setChallengeMsg(res.message);
        setChallengeNonce(res.nonce);
      } catch (err) {
        fail(err);
      }
    });
  }

  function onSignWithWallet() {
    const trimmed = address.trim();
    if (!trimmed) {
      fail(new Error(t("comp.linkedWallets.err.address")));
      return;
    }
    void run("sign", async () => {
      try {
        const res = await api.linkedWalletChallenge(trimmed);
        setAddress(res.address);
        setChallengeMsg(res.message);
        setChallengeNonce(res.nonce);
        await connectWallet(res.address);
        const sig = await personalSign(res.address, res.message);
        setSignature(sig);
        notify(t("comp.linkedWallets.notify.signed"));
      } catch (err) {
        fail(err);
      }
    });
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    const trimmedAddr = address.trim();
    const trimmedSig = signature.trim();
    if (!trimmedAddr) {
      fail(new Error(t("comp.linkedWallets.err.address")));
      return;
    }
    if (!trimmedSig) {
      fail(new Error(t("comp.linkedWallets.err.signature")));
      return;
    }
    void run("submit", async () => {
      try {
        await api.requestLinkedWallet({
          address: trimmedAddr,
          signature: trimmedSig,
          nonce: challengeNonce || undefined,
          label: label.trim(),
        });
        notify(t("comp.linkedWallets.notify.requested"));
        setAddress("");
        setLabel("");
        setChallengeMsg("");
        setChallengeNonce("");
        setSignature("");
        await reload();
      } catch (err) {
        fail(err);
      }
    });
  }

  const body = (
    <div className="grid gap-4">
      {!compact && (
        <div>
          <h2 style={{ fontSize: 16, fontWeight: 600, marginBottom: 4 }}>
            {t("comp.linkedWallets.title")}
          </h2>
          <p className="ds-muted" style={{ fontSize: 13 }}>
            {t("comp.linkedWallets.subtitle")}
          </p>
        </div>
      )}

      <dl className="ds-figures" style={{ margin: 0 }}>
        <div>
          <dt>{t("comp.linkedWallets.primary")}</dt>
          <dd className="mono" style={{ fontSize: 13 }}>
            {data?.primary_address ? shortAddr(data.primary_address) : "—"}
          </dd>
        </div>
        <div>
          <dt>{t("comp.linkedWallets.identity")}</dt>
          <dd className="mono" style={{ fontSize: 13 }}>
            {data?.identity ? shortAddr(data.identity) : t("comp.linkedWallets.identityPending")}
          </dd>
        </div>
      </dl>

      {data && data.wallets.length === 0 ? (
        <p className="ds-muted" style={{ fontSize: 13 }}>
          {t("comp.linkedWallets.empty")}
        </p>
      ) : data ? (
        <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: 10 }}>
          {data.wallets.map((w) => (
            <li
              key={w.id}
              style={{
                borderTop: "1px solid var(--ds-line)",
                paddingTop: 10,
                display: "flex",
                flexWrap: "wrap",
                justifyContent: "space-between",
                gap: 8,
                alignItems: "center",
              }}
            >
              <div>
                <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                  <span className="mono" style={{ fontSize: 13, fontWeight: 600 }}>
                    {w.address}
                  </span>
                  {w.label && (
                    <span className="ds-muted" style={{ fontSize: 12 }}>
                      ({w.label})
                    </span>
                  )}
                </div>
                <div className="ds-muted" style={{ fontSize: 12, marginTop: 2 }}>
                  {isoTime(w.created_at)}
                  {w.review_note ? ` · ${w.review_note}` : ""}
                </div>
                {(w.tx_hash || w.unlink_tx_hash) && (
                  <details className="ds-muted" style={{ fontSize: 11, marginTop: 4 }}>
                    <summary style={{ cursor: "pointer" }}>{t("admin.techDetails")}</summary>
                    <div className="mono" style={{ marginTop: 2 }}>
                      {w.tx_hash && (
                        <div title={w.tx_hash}>
                          {t("admin.txId")}: {shortAddr(w.tx_hash)}
                        </div>
                      )}
                      {w.unlink_tx_hash && (
                        <div title={w.unlink_tx_hash}>
                          {t("comp.linkedWallets.unlinkTx")}: {shortAddr(w.unlink_tx_hash)}
                        </div>
                      )}
                    </div>
                  </details>
                )}
              </div>
              <Tag tone={STATUS_TONE[w.status]}>{statusLabel(w.status)}</Tag>
            </li>
          ))}
        </ul>
      ) : null}

      <form
        onSubmit={onSubmit}
        className="grid gap-3"
        style={{ borderTop: "1px solid var(--ds-line)", paddingTop: 14, maxWidth: 540 }}
      >
        <div style={{ fontWeight: 600, fontSize: 14 }}>{t("comp.linkedWallets.addHeading")}</div>
        {data && !canLink && (
          <p className="ds-empty" style={{ fontSize: 13 }}>
            {t("comp.linkedWallets.needKyc")}
          </p>
        )}
        <Field id={`lw-addr-${compact ? "c" : "p"}`} label={t("comp.linkedWallets.field.address")}>
          <input
            id={`lw-addr-${compact ? "c" : "p"}`}
            className="ds-input mono"
            placeholder={t("comp.linkedWallets.field.addressPlaceholder")}
            value={address}
            disabled={!canLink || Boolean(busy)}
            onChange={(e) => {
              setAddress(e.target.value);
              setChallengeMsg("");
              setChallengeNonce("");
              setSignature("");
            }}
          />
        </Field>
        <Field id={`lw-label-${compact ? "c" : "p"}`} label={t("comp.linkedWallets.field.label")}>
          <input
            id={`lw-label-${compact ? "c" : "p"}`}
            className="ds-input"
            placeholder={t("comp.linkedWallets.field.labelPlaceholder")}
            value={label}
            disabled={!canLink || Boolean(busy)}
            onChange={(e) => setLabel(e.target.value)}
          />
        </Field>

        <div className="flex flex-wrap gap-2">
          <Button type="button" disabled={!canLink || Boolean(busy) || !address.trim()} onClick={onSignWithWallet}>
            {t("comp.linkedWallets.signWallet")}
          </Button>
          <Button type="button" variant="quiet" disabled={!canLink || Boolean(busy) || !address.trim()} onClick={onGetChallenge}>
            {t("comp.linkedWallets.getChallenge")}
          </Button>
        </div>

        {challengeMsg && (
          <div className="ds-muted" style={{ fontSize: 12 }}>
            <div style={{ fontWeight: 600 }}>{t("comp.linkedWallets.challenge")}:</div>
            <pre className="mono" style={{ whiteSpace: "pre-wrap", wordBreak: "break-all", marginTop: 2 }}>
              {challengeMsg}
            </pre>
          </div>
        )}

        <Field
          id={`lw-sig-${compact ? "c" : "p"}`}
          label={t("comp.linkedWallets.field.signature")}
        >
          <input
            id={`lw-sig-${compact ? "c" : "p"}`}
            className="ds-input mono"
            placeholder={t("comp.linkedWallets.field.addressPlaceholder")}
            value={signature}
            disabled={!canLink || Boolean(busy)}
            onChange={(e) => setSignature(e.target.value)}
          />
        </Field>

        <div>
          <Button
            variant="secondary"
            type="submit"
            disabled={!canLink || Boolean(busy) || !address.trim() || !signature.trim()}
          >
            {busy === "submit" ? t("comp.linkedWallets.submitting") : t("comp.linkedWallets.submit")}
          </Button>
        </div>
      </form>
    </div>
  );

  if (compact) return body;
  return (
    <section className="ds-panel" aria-label={t("comp.linkedWallets.title")}>
      <div className="ds-panel-body">{body}</div>
    </section>
  );
}
