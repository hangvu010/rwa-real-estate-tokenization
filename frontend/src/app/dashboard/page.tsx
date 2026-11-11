"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { formatUnits, parseUnits } from "ethers";
import { api, type LabUser } from "@/lib/api";
import { useAuth } from "@/lib/auth";

type Asset = {
  id: number;
  title: string;
  subtype: string;
  location: string;
  description: string;
  metadata_uri: string;
  token_address: string | null;
  symbol: string;
  create_tx_hash?: string;
};

const TOKEN_DECIMALS = 18;

function toRawAmount(human: string): string {
  return parseUnits(human.trim() || "0", TOKEN_DECIMALS).toString();
}

function formatBalance(raw: string, symbol: string): string {
  try {
    return `${formatUnits(BigInt(raw), TOKEN_DECIMALS)} ${symbol}`;
  } catch {
    return `${raw} (raw)`;
  }
}

export default function DashboardPage() {
  const { user, loading, logout } = useAuth();
  const router = useRouter();
  const [assets, setAssets] = useState<Asset[]>([]);
  const [accounts, setAccounts] = useState<LabUser[]>([]);
  const [msg, setMsg] = useState("");
  const [myBalances, setMyBalances] = useState<Record<number, string>>({});
  const [lookupBalance, setLookupBalance] = useState("");
  const [pending, setPending] = useState<
    {
      id: number;
      full_name: string;
      id_number: string;
      note: string;
      user: { id: number; username: string; address: string } | null;
    }[]
  >([]);
  const [labWallets, setLabWallets] = useState<
    {
      id: number;
      username: string;
      display_name: string;
      role_label: string;
      address: string;
      verified: boolean;
      kyc_status: string | null;
      pending_kyc_id: number | null;
    }[]
  >([]);
  const [myKyc, setMyKyc] = useState<{ id: number; status: string; tx_hash?: string }[]>([]);

  const canApproveKyc = user?.role_label === "compliance" || user?.role_label === "admin";
  const canMint = user?.role_label === "issuer";
  const canTransfer =
    user?.role_label === "issuer" ||
    user?.role_label === "investor" ||
    user?.role_label === "admin";

  const reload = useCallback(async () => {
    if (!user) return;
    const [list, labs] = await Promise.all([api.listAssets(), api.accounts()]);
    setAssets(list);
    setAccounts(labs);
    if (canApproveKyc) {
      const [pendingRows, wallets] = await Promise.all([api.pendingKyc(), api.labWallets()]);
      setPending(pendingRows);
      setLabWallets(wallets);
    }
    if (user.role_label === "investor") {
      setMyKyc(await api.myKyc());
    }
    const next: Record<number, string> = {};
    for (const a of list) {
      if (!a.token_address) continue;
      try {
        const bal = await api.balance(a.id, user.address);
        next[a.id] = formatBalance(bal.balance, a.symbol);
      } catch {
        next[a.id] = "—";
      }
    }
    setMyBalances(next);
  }, [user, canApproveKyc]);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  useEffect(() => {
    if (user) void reload().catch((e: Error) => setMsg(e.message));
  }, [user, reload]);

  if (loading || !user) {
    return (
      <main className="grid min-h-screen place-items-center">
        <p className="text-[var(--muted)]">Đang tải…</p>
      </main>
    );
  }

  const tokenAssets = assets.filter((a) => a.token_address);

  async function onSubmitKyc(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const fd = new FormData(form);
    setMsg("");
    try {
      const res = await api.submitKyc({
        full_name: String(fd.get("full_name") || ""),
        id_number: String(fd.get("id_number") || ""),
        note: String(fd.get("note") || ""),
      });
      setMsg(`KYC submitted #${res.id}`);
      form?.reset();
      await reload();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "KYC failed");
    }
  }

  async function onApprove(id: number) {
    setMsg("");
    try {
      const res = await api.approveKyc(id);
      setMsg(`Whitelisted ${res.address} · tx ${res.tx_hash ?? "(already on-chain)"}`);
      await reload();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Approve failed");
    }
  }

  async function onWhitelistLabWallet(userId: number) {
    setMsg("");
    try {
      const res = await api.whitelistLabWallet(userId);
      setMsg(
        res.already_whitelisted
          ? `${res.username} already whitelisted · ${res.address}`
          : `Whitelisted ${res.username} · ${res.address} · tx ${res.tx_hash}`
      );
      await reload();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Whitelist failed");
    }
  }

  async function onCreateAsset(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const fd = new FormData(form);
    setMsg("");
    try {
      const res = await api.createAsset({
        title: String(fd.get("title") || ""),
        subtype: String(fd.get("subtype") || "apartment"),
        location: String(fd.get("location") || ""),
        description: String(fd.get("description") || ""),
        symbol: String(fd.get("symbol") || ""),
      });
      setMsg(`AssetToken ${res.token_address} · tx ${res.tx_hash}`);
      form?.reset();
      await reload();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Create asset failed");
    }
  }

  async function onMint(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const fd = new FormData(form);
    const assetId = Number(fd.get("asset_id"));
    const to = String(fd.get("to") || "");
    const amountHuman = String(fd.get("amount") || "");
    setMsg("");
    try {
      const res = await api.mint(assetId, { to, amount: toRawAmount(amountHuman) });
      setMsg(`Minted ${amountHuman} → ${res.to} · tx ${res.tx_hash}`);
      form?.reset();
      await reload();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Mint failed");
    }
  }

  async function onLookupBalance(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const fd = new FormData(form);
    const assetId = Number(fd.get("asset_id"));
    const address = String(fd.get("address") || "");
    const asset = assets.find((a) => a.id === assetId);
    setMsg("");
    setLookupBalance("");
    try {
      const res = await api.balance(assetId, address);
      setLookupBalance(
        `${asset?.title ?? `Asset #${assetId}`} · ${address}: ${formatBalance(
          res.balance,
          asset?.symbol ?? ""
        )}`
      );
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Balance lookup failed");
    }
  }

  async function onTransfer(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const fd = new FormData(form);
    const assetId = Number(fd.get("asset_id"));
    const to = String(fd.get("to") || "");
    const amountHuman = String(fd.get("amount") || "");
    setMsg("");
    try {
      const res = await api.transfer(assetId, { to, amount: toRawAmount(amountHuman) });
      setMsg(`Transferred ${amountHuman} → ${res.to} · tx ${res.tx_hash}`);
      form?.reset();
      await reload();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Transfer failed");
    }
  }

  return (
    <main className="mx-auto max-w-5xl space-y-8 px-6 py-10">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-sm uppercase tracking-[0.18em] text-[var(--muted)]">ttcs-RWA lab</p>
          <h1 className="text-3xl font-semibold" style={{ fontFamily: "var(--font-fraunces), serif" }}>
            {user.display_name}
          </h1>
          <p className="text-sm text-[var(--muted)]">
            {user.role_label} · <span className="font-mono">{user.address}</span>
          </p>
          <p className="mt-1 text-xs text-[var(--muted)]">
            Balance/mint/transfer qua API (server-side signing) · mật khẩu lab
          </p>
        </div>
        <button
          className="btn btn-ghost"
          onClick={() => {
            logout();
            router.push("/login");
          }}
        >
          Đăng xuất
        </button>
      </header>

      {msg && (
        <p className="panel break-all px-4 py-3 text-sm text-[var(--accent)]" style={{ background: "var(--accent-soft)" }}>
          {msg}
        </p>
      )}

      {user.role_label === "investor" && (
        <section className="panel space-y-4 p-6">
          <h2 className="text-xl font-semibold">Nộp KYC</h2>
          <form className="grid gap-3 sm:grid-cols-2" onSubmit={onSubmitKyc}>
            <div>
              <label className="label">Họ tên</label>
              <input className="input" name="full_name" required />
            </div>
            <div>
              <label className="label">CMND/CCCD</label>
              <input className="input" name="id_number" required />
            </div>
            <div className="sm:col-span-2">
              <label className="label">Ghi chú</label>
              <input className="input" name="note" />
            </div>
            <button className="btn sm:col-span-2 sm:w-fit" type="submit">
              Gửi hồ sơ
            </button>
          </form>
          <ul className="space-y-2 text-sm text-[var(--muted)]">
            {myKyc.map((k) => (
              <li key={k.id}>
                #{k.id} · {k.status}
                {k.tx_hash ? ` · ${k.tx_hash}` : ""}
              </li>
            ))}
          </ul>
        </section>
      )}

      {canApproveKyc && (
        <section className="panel space-y-4 p-6">
          <h2 className="text-xl font-semibold">Whitelist ví lab (on-chain)</h2>
          <p className="text-sm text-[var(--muted)]">
            Duyệt Issuer Lab / investor / admin trực tiếp — không cần issuer nộp KYC như investor.
            Mint/transfer chỉ thành công khi địa chỉ đã verified.
          </p>
          <div className="space-y-3">
            {labWallets.map((w) => (
              <div
                key={w.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--line)] bg-white px-4 py-3"
              >
                <div>
                  <div className="font-medium">
                    {w.display_name}{" "}
                    <span className="text-sm font-normal text-[var(--muted)]">
                      @{w.username} · {w.role_label}
                    </span>
                  </div>
                  <div className="font-mono text-xs text-[var(--muted)]">{w.address}</div>
                  <div className="mt-1 text-sm text-[var(--muted)]">
                    on-chain: {w.verified ? "verified ✓" : "chưa whitelist"}
                    {w.kyc_status ? ` · KYC ${w.kyc_status}` : " · chưa có hồ sơ KYC"}
                  </div>
                </div>
                {w.verified ? (
                  <span className="btn btn-ghost pointer-events-none opacity-70">Đã whitelist</span>
                ) : (
                  <button className="btn" onClick={() => onWhitelistLabWallet(w.id)}>
                    Whitelist
                  </button>
                )}
              </div>
            ))}
          </div>

          <h3 className="pt-2 text-lg font-semibold">Hồ sơ KYC investor chờ duyệt</h3>
          {pending.length === 0 && <p className="text-sm text-[var(--muted)]">Không có hồ sơ chờ.</p>}
          <div className="space-y-3">
            {pending.map((p) => (
              <div
                key={p.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--line)] bg-white px-4 py-3"
              >
                <div>
                  <div className="font-medium">
                    #{p.id} {p.full_name}
                  </div>
                  <div className="text-sm text-[var(--muted)]">
                    {p.user?.username} · {p.user?.address}
                  </div>
                </div>
                <button className="btn" onClick={() => onApprove(p.id)}>
                  Approve + whitelist
                </button>
              </div>
            ))}
          </div>
        </section>
      )}

      {canMint && (
        <section className="panel space-y-4 p-6">
          <h2 className="text-xl font-semibold">Đăng ký BĐS → createAsset</h2>
          <form className="grid gap-3 sm:grid-cols-2" onSubmit={onCreateAsset}>
            <div className="sm:col-span-2">
              <label className="label">Tên tài sản</label>
              <input className="input" name="title" required placeholder="Căn hộ Landmark 81" />
            </div>
            <div>
              <label className="label">Loại</label>
              <select className="input" name="subtype" defaultValue="apartment">
                <option value="apartment">Căn hộ</option>
                <option value="land">Đất nền</option>
                <option value="building">Tòa nhà</option>
              </select>
            </div>
            <div>
              <label className="label">Symbol</label>
              <input className="input" name="symbol" required placeholder="LM81" maxLength={8} />
            </div>
            <div className="sm:col-span-2">
              <label className="label">Địa điểm</label>
              <input className="input" name="location" required />
            </div>
            <div className="sm:col-span-2">
              <label className="label">Mô tả</label>
              <input className="input" name="description" />
            </div>
            <button className="btn sm:col-span-2 sm:w-fit" type="submit">
              Tạo AssetToken
            </button>
          </form>
        </section>
      )}

      {canMint && (
        <section className="panel space-y-4 p-6">
          <h2 className="text-xl font-semibold">Mint token</h2>
          <p className="text-sm text-[var(--muted)]">
            Người nhận phải đã được compliance whitelist (KYC). Số lượng tính theo đơn vị token (18
            decimals).
          </p>
          {tokenAssets.length === 0 ? (
            <p className="text-sm text-[var(--muted)]">Chưa có AssetToken — tạo asset trước.</p>
          ) : (
            <form className="grid gap-3 sm:grid-cols-2" onSubmit={onMint}>
              <div className="sm:col-span-2">
                <label className="label">Asset</label>
                <select className="input" name="asset_id" required defaultValue="">
                  <option value="" disabled>
                    Chọn asset
                  </option>
                  {tokenAssets.map((a) => (
                    <option key={a.id} value={a.id}>
                      #{a.id} {a.title} ({a.symbol})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="label">Mint tới ví lab</label>
                <select className="input" name="to" required defaultValue="">
                  <option value="" disabled>
                    Chọn địa chỉ
                  </option>
                  {accounts.map((a) => (
                    <option key={a.id} value={a.address}>
                      {a.display_name} · {a.username}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="label">Số lượng</label>
                <input className="input" name="amount" required placeholder="1000" inputMode="decimal" />
              </div>
              <button className="btn sm:col-span-2 sm:w-fit" type="submit">
                Mint
              </button>
            </form>
          )}
        </section>
      )}

      <section className="panel space-y-4 p-6">
        <h2 className="text-xl font-semibold">Xem số dư token</h2>
        <p className="text-sm text-[var(--muted)]">
          Chọn asset + ví lab để đọc số dư on-chain qua API.
        </p>
        {tokenAssets.length === 0 ? (
          <p className="text-sm text-[var(--muted)]">Chưa có token để tra cứu.</p>
        ) : (
          <form className="grid gap-3 sm:grid-cols-2" onSubmit={onLookupBalance}>
            <div>
              <label className="label">Asset</label>
              <select className="input" name="asset_id" required defaultValue={tokenAssets[0]?.id}>
                {tokenAssets.map((a) => (
                  <option key={a.id} value={a.id}>
                    #{a.id} {a.title} ({a.symbol})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="label">Ví lab</label>
              <select className="input" name="address" required defaultValue={user.address}>
                {accounts.map((a) => (
                  <option key={a.id} value={a.address}>
                    {a.display_name} · {a.username}
                  </option>
                ))}
              </select>
            </div>
            <button className="btn sm:col-span-2 sm:w-fit" type="submit">
              Tra cứu số dư
            </button>
          </form>
        )}
        {lookupBalance && (
          <p className="rounded-xl border border-[var(--line)] bg-white px-4 py-3 font-mono text-sm">
            {lookupBalance}
          </p>
        )}
      </section>

      {canTransfer && (
        <section className="panel space-y-4 p-6">
          <h2 className="text-xl font-semibold">Transfer giữa ví lab</h2>
          <p className="text-sm text-[var(--muted)]">
            Ký server-side bằng key của bạn. Cả người gửi và người nhận phải đã whitelist KYC.
          </p>
          {tokenAssets.length === 0 ? (
            <p className="text-sm text-[var(--muted)]">Chưa có token để transfer.</p>
          ) : (
            <form className="grid gap-3 sm:grid-cols-2" onSubmit={onTransfer}>
              <div className="sm:col-span-2">
                <label className="label">Asset</label>
                <select className="input" name="asset_id" required defaultValue="">
                  <option value="" disabled>
                    Chọn asset
                  </option>
                  {tokenAssets.map((a) => (
                    <option key={a.id} value={a.id}>
                      #{a.id} {a.title} ({a.symbol}) · số dư của bạn:{" "}
                      {myBalances[a.id] ?? "…"}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="label">Người nhận (ví lab)</label>
                <select className="input" name="to" required defaultValue="">
                  <option value="" disabled>
                    Chọn địa chỉ
                  </option>
                  {accounts
                    .filter((a) => a.address.toLowerCase() !== user.address.toLowerCase())
                    .map((a) => (
                      <option key={a.id} value={a.address}>
                        {a.display_name} · {a.username}
                      </option>
                    ))}
                </select>
              </div>
              <div>
                <label className="label">Số lượng</label>
                <input className="input" name="amount" required placeholder="10" inputMode="decimal" />
              </div>
              <button className="btn sm:col-span-2 sm:w-fit" type="submit">
                Transfer
              </button>
            </form>
          )}
        </section>
      )}

      <section className="panel space-y-4 p-6">
        <h2 className="text-xl font-semibold">Danh sách BĐS / token (chỉ xem)</h2>
        {assets.length === 0 && <p className="text-sm text-[var(--muted)]">Chưa có tài sản.</p>}
        <div className="space-y-3">
          {assets.map((a) => (
            <article key={a.id} className="rounded-xl border border-[var(--line)] bg-white px-4 py-3">
              <div className="font-medium">
                {a.title}{" "}
                <span className="text-sm text-[var(--muted)]">
                  ({a.subtype} · {a.symbol})
                </span>
              </div>
              <div className="text-sm text-[var(--muted)]">{a.location}</div>
              {a.token_address && (
                <div className="mt-2 space-y-1 font-mono text-xs">
                  <div>token: {a.token_address}</div>
                  <div>số dư ví của bạn: {myBalances[a.id] ?? "đang đọc…"}</div>
                </div>
              )}
            </article>
          ))}
        </div>
      </section>
    </main>
  );
}
