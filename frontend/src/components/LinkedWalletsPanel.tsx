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
    if (status === "approving") return t("linkedWallets.status.approving", "Đang đăng ký on-chain");
    if (status === "approved") return t("linkedWallets.status.approved", "Đã liên kết");
    if (status === "unlinking") return t("linkedWallets.status.unlinking", "Đang gỡ liên kết");
    if (status === "rejected") return t("linkedWallets.status.rejected", "Đã từ chối");
    if (status === "unlinked") return t("linkedWallets.status.unlinked", "Đã gỡ liên kết");
    return t("linkedWallets.status.pending", "Chờ Compliance duyệt");
  }

  function onGetChallenge() {
    const trimmed = address.trim();
    if (!trimmed) {
      fail(new Error(t("linkedWallets.err.address", "Hãy nhập địa chỉ ví hợp lệ (0x...)")));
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
      fail(new Error(t("linkedWallets.err.address", "Hãy nhập địa chỉ ví hợp lệ (0x...)")));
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
        notify(t("linkedWallets.notify.signed", "Đã ký xác nhận bằng ví mới"));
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
      fail(new Error(t("linkedWallets.err.address", "Hãy nhập địa chỉ ví hợp lệ (0x...)")));
      return;
    }
    if (!trimmedSig) {
      fail(new Error(t("linkedWallets.err.signature", "Hãy ký hoặc dán chữ ký xác nhận của ví mới")));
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
        notify(t("linkedWallets.notify.requested", "Đã gửi yêu cầu liên kết ví — chờ Compliance duyệt"));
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
            {t("linkedWallets.title", "Ví liên kết ONCHAINID")}
          </h2>
          <p className="ds-muted" style={{ fontSize: 13 }}>
            {t(
              "linkedWallets.subtitle",
              "Gắn thêm ví vào cùng một ONCHAINID. Mọi hạn mức bậc KYC được tính gộp theo danh tính."
            )}
          </p>
        </div>
      )}

      <dl className="ds-figures" style={{ margin: 0 }}>
        <div>
          <dt>{t("linkedWallets.primary", "Ví chính")}</dt>
          <dd className="mono" style={{ fontSize: 13 }}>
            {data?.primary_address ? shortAddr(data.primary_address) : "—"}
          </dd>
        </div>
        <div>
          <dt>{t("linkedWallets.identity", "ONCHAINID")}</dt>
          <dd className="mono" style={{ fontSize: 13 }}>
            {data?.identity
              ? shortAddr(data.identity)
              : t("linkedWallets.identityPending", "Chưa cấp (cần duyệt KYC)")}
          </dd>
        </div>
      </dl>

      {data && data.wallets.length === 0 ? (
        <p className="ds-muted" style={{ fontSize: 13 }}>
          {t("linkedWallets.empty", "Chưa có ví phụ nào được liên kết.")}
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
                  {w.tx_hash ? ` · tx ${shortAddr(w.tx_hash)}` : ""}
                  {w.unlink_tx_hash ? ` · unlink ${shortAddr(w.unlink_tx_hash)}` : ""}
                  {w.review_note ? ` · ${w.review_note}` : ""}
                </div>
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
        <div style={{ fontWeight: 600, fontSize: 14 }}>
          {t("linkedWallets.addHeading", "Thêm ví phụ mới")}
        </div>
        {data && !canLink && (
          <p className="ds-empty" style={{ fontSize: 13 }}>
            {t(
              "linkedWallets.needKyc",
              "Cần hoàn tất duyệt KYC và được cấp ONCHAINID trước khi yêu cầu liên kết ví phụ."
            )}
          </p>
        )}
        <Field id={`lw-addr-${compact ? "c" : "p"}`} label={t("linkedWallets.field.address", "Địa chỉ ví mới")}>
          <input
            id={`lw-addr-${compact ? "c" : "p"}`}
            className="ds-input mono"
            placeholder="0x..."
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
        <Field id={`lw-label-${compact ? "c" : "p"}`} label={t("linkedWallets.field.label", "Nhãn gợi nhớ (tuỳ chọn)")}>
          <input
            id={`lw-label-${compact ? "c" : "p"}`}
            className="ds-input"
            placeholder={t("linkedWallets.field.labelPlaceholder", "Ví dụ: Ví cứng Ledger")}
            value={label}
            disabled={!canLink || Boolean(busy)}
            onChange={(e) => setLabel(e.target.value)}
          />
        </Field>

        <div className="flex flex-wrap gap-2">
          <Button type="button" disabled={!canLink || Boolean(busy) || !address.trim()} onClick={onSignWithWallet}>
            {t("linkedWallets.signWallet", "Ký bằng ví mới (MetaMask)")}
          </Button>
          <Button type="button" variant="quiet" disabled={!canLink || Boolean(busy) || !address.trim()} onClick={onGetChallenge}>
            {t("linkedWallets.getChallenge", "Lấy thông điệp ký")}
          </Button>
        </div>

        {challengeMsg && (
          <div className="ds-muted" style={{ fontSize: 12 }}>
            <div style={{ fontWeight: 600 }}>{t("linkedWallets.challenge", "Thông điệp cần ký")}:</div>
            <pre className="mono" style={{ whiteSpace: "pre-wrap", wordBreak: "break-all", marginTop: 2 }}>
              {challengeMsg}
            </pre>
          </div>
        )}

        <Field
          id={`lw-sig-${compact ? "c" : "p"}`}
          label={t("linkedWallets.field.signature", "Chữ ký xác nhận sở hữu (EIP-191)")}
        >
          <input
            id={`lw-sig-${compact ? "c" : "p"}`}
            className="ds-input mono"
            placeholder="0x..."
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
            {busy === "submit"
              ? t("linkedWallets.submitting", "Đang gửi…")
              : t("linkedWallets.submit", "Gửi yêu cầu liên kết ví")}
          </Button>
        </div>
      </form>
    </div>
  );

  if (compact) return body;
  return (
    <section className="ds-panel" aria-label={t("linkedWallets.title", "Ví liên kết ONCHAINID")}>
      <div className="ds-panel-body">{body}</div>
    </section>
  );
}
