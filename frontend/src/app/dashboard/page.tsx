"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ANVIL_RPC, readTokenBalance } from "@/lib/chain";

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

export default function DashboardPage() {
  const { user, loading, logout } = useAuth();
  const router = useRouter();
  const [assets, setAssets] = useState<Asset[]>([]);
  const [msg, setMsg] = useState("");
  const [balances, setBalances] = useState<Record<string, string>>({});
  const [pending, setPending] = useState<
    {
      id: number;
      full_name: string;
      id_number: string;
      note: string;
      user: { id: number; username: string; address: string } | null;
    }[]
  >([]);
  const [myKyc, setMyKyc] = useState<{ id: number; status: string; tx_hash?: string }[]>([]);

  const reload = useCallback(async () => {
    if (!user) return;
    const list = await api.listAssets();
    setAssets(list);
    if (user.role_label === "compliance" || user.role_label === "admin") {
      setPending(await api.pendingKyc());
    }
    if (user.role_label === "investor") {
      setMyKyc(await api.myKyc());
    }
    const next: Record<string, string> = {};
    for (const a of list) {
      if (!a.token_address) continue;
      try {
        const bal = await readTokenBalance(a.token_address, user.address);
        next[a.token_address] = `${bal.balance} ${bal.symbol}`;
      } catch {
        next[a.token_address] = "—";
      }
    }
    setBalances(next);
  }, [user]);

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
      setMsg(`Whitelisted ${res.address} · tx ${res.tx_hash}`);
      await reload();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Approve failed");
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
          <p className="mt-1 text-xs text-[var(--muted)]">RPC đọc: {ANVIL_RPC} (ethers JsonRpcProvider)</p>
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

      {user.role_label === "compliance" && (
        <section className="panel space-y-4 p-6">
          <h2 className="text-xl font-semibold">Duyệt KYC → whitelist on-chain</h2>
          {pending.length === 0 && <p className="text-sm text-[var(--muted)]">Không có hồ sơ chờ.</p>}
          <div className="space-y-3">
            {pending.map((p) => (
              <div key={p.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--line)] bg-white px-4 py-3">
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

      {user.role_label === "issuer" && (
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

      <section className="panel space-y-4 p-6">
        <h2 className="text-xl font-semibold">Danh sách BĐS / token</h2>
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
                  <div>
                    số dư ví lab: {balances[a.token_address] ?? "đang đọc…"}
                  </div>
                </div>
              )}
            </article>
          ))}
        </div>
      </section>
    </main>
  );
}
