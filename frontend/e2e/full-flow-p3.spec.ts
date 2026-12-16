/**
 * P3-06: complaint tickets; buyback tender/claim; auditor reconcile+CSV; NQ05 domestic block;
 * liquidation path as far as governance allows (ForSale / Sold dependency documented).
 */
import { expect, test, type Browser, type Page } from "@playwright/test";
import { Wallet, keccak256, toUtf8Bytes } from "ethers";
import {
  LAB_KEYS,
  TOKEN,
  USDC,
  advanceChain,
  api,
  apiWithWallet,
  assetTokenBalance,
  chainNowMs,
  labAdvance,
  login,
  seedSettledOffering,
  usdcBalance,
  whitelist,
} from "./lab";
import { injectWallet } from "./wallet";

const stamp = `p3${Date.now().toString(36)}`;
let assetId = 0;
let title = "";
let valuationUsdc = 0;

test.describe.configure({ mode: "serial" });
test.setTimeout(480_000);

test.beforeAll(async () => {
  const seeded = await seedSettledOffering({ stamp, supply: 40, buyA: 28, buyB: 12 });
  assetId = seeded.assetId;
  title = seeded.title;
  valuationUsdc = seeded.valuationUsdc;
});

const openContexts: import("@playwright/test").BrowserContext[] = [];
test.afterEach(async () => {
  while (openContexts.length) {
    await openContexts.pop()?.close().catch(() => {});
  }
});

async function pageAs(browser: Browser, displayName: string, key?: string): Promise<Page> {
  const ctx = await browser.newContext();
  openContexts.push(ctx);
  const page = await ctx.newPage();
  if (key) await injectWallet(page, key);
  await page.goto("/login", { waitUntil: "domcontentloaded", timeout: 90_000 });
  await page.getByRole("button", { name: new RegExp(displayName) }).click();
  await page.waitForURL(/\/dashboard/, { waitUntil: "domcontentloaded", timeout: 90_000 });
  return page;
}

test("complaint ticket: investor submits, compliance resolves", async ({ browser }) => {
  const investor = await pageAs(browser, "Investor A", LAB_KEYS.investorA);
  await investor.goto("/dashboard/tickets");
  await investor.getByLabel(/Tiêu đề|Chủ đề|Subject/i).fill(`E2E khiếu nại ${stamp}`).catch(async () => {
    await investor.locator('input[name="subject"]').fill(`E2E khiếu nại ${stamp}`);
  });
  await investor.getByLabel(/Nội dung|Body/i).fill("Mô tả sự cố e2e để compliance xử lý.").catch(async () => {
    await investor.locator("textarea").first().fill("Mô tả sự cố e2e để compliance xử lý.");
  });
  // Category select if present
  const cat = investor.locator("select").first();
  if (await cat.count()) {
    const opts = await cat.locator("option").allTextContents();
    if (opts.length > 1) await cat.selectOption({ index: 1 });
  }
  await investor.getByRole("button", { name: /Gửi phiếu|Gửi khiếu nại|Gửi/ }).last().click();
  await expect(investor.getByText(/KN-\d{4}-\d+|Đã gửi|đã tạo/i).first()).toBeVisible({ timeout: 60_000 });

  const invTok = await login("investorA");
  const mine = await api<{ id: number; public_code: string; state: string }[]>("GET", "/tickets/mine", invTok);
  const ticket = mine.find((t) => t.public_code || t.id);
  expect(ticket).toBeTruthy();

  const staff = await pageAs(browser, "Compliance Lab");
  await staff.goto("/dashboard/tickets");
  await staff.getByText(ticket!.public_code || String(ticket!.id)).first().click();
  await staff.waitForURL(/\/dashboard\/tickets\/\d+/);

  const assign = staff.getByRole("button", { name: /Nhận xử lý/ });
  await expect(assign).toBeVisible({ timeout: 30_000 });
  await assign.click();
  await expect(staff.getByText(/Đã nhận xử lý phiếu/i).first()).toBeVisible({ timeout: 30_000 });

  // Transition via UI: new -> in_progress -> resolved (reason required for resolved)
  const stateSelect = staff.locator("select").filter({ has: staff.locator("option") }).last();
  await expect(stateSelect.locator('option[value="in_progress"]')).toBeAttached({ timeout: 30_000 });
  await stateSelect.selectOption("in_progress");
  await staff.getByRole("button", { name: /Áp dụng/ }).click();
  await expect(staff.getByText("Đang xử lý").first()).toBeVisible({ timeout: 30_000 });

  await expect(stateSelect.locator('option[value="resolved"]')).toBeAttached({ timeout: 30_000 });
  await stateSelect.selectOption("resolved");
  await staff.getByLabel(/Lý do|Reason/i).fill("E2E resolved");
  await staff.getByRole("button", { name: /Áp dụng/ }).click();
  await expect(staff.getByText("Đã giải quyết").first()).toBeVisible({ timeout: 30_000 });

  const compliance = await login("compliance");
  const done = await api<{ state: string }>("GET", `/tickets/${ticket!.id}`, compliance);
  expect(done.state).toBe("resolved");
});

test("buyback: issuer create+fund, investor tender, finalize, claim mUSDC and burn tokens", async ({ browser }) => {
  const issuerTok = await login("issuer");
  await api("POST", "/usdc/faucet", issuerTok, { amount: (BigInt(50_000) * USDC).toString() });

  const now = Math.floor((await chainNowMs()) / 1000);
  const maxAmt = BigInt(5) * TOKEN;
  const price = BigInt(50) * USDC;

  const issuerPage = await pageAs(browser, "Issuer Lab", LAB_KEYS.issuer);
  await issuerPage.goto("/dashboard/corporate-actions", { waitUntil: "load", timeout: 120_000 });

  // Use chainNowMs()-aligned timestamps (Anvil clock may be warped ahead of wall-clock Date.now())
  const created = await apiWithWallet<{ id: number }>(
    "POST",
    `/corporate-actions/assets/${assetId}/buybacks`,
    issuerTok,
    LAB_KEYS.issuer,
    {
      price_per_token_raw: price.toString(),
      max_amount_raw: maxAmt.toString(),
      start: now + 30,
      end: now + 7200,
    },
  );
  const actionId = created.id;

  const selectIssuerAsset = async () => {
    const sel = issuerPage.locator("select").first();
    const opt = sel.locator("option").filter({ hasText: title }).first();
    await opt.waitFor({ state: "attached", timeout: 30_000 });
    const val = await opt.getAttribute("value");
    expect(val).toBeTruthy();
    await sel.selectOption(val!);
  };

  // Fund buyback via Issuer UI
  await issuerPage.reload({ waitUntil: "load", timeout: 120_000 });
  await selectIssuerAsset();
  const issuerItem = issuerPage.locator("li").filter({ hasText: new RegExp(`#${actionId}\\b`) }).first();
  await expect(issuerItem).toBeVisible({ timeout: 30_000 });
  const fundBtn = issuerItem.getByRole("button", { name: /^Nạp thêm mUSDC$/ });
  await expect(fundBtn).toBeVisible({ timeout: 30_000 });
  issuerPage.once("dialog", (d) => void d.accept("250"));
  await fundBtn.click();
  await expect(issuerPage.getByText(/Đã nạp mUSDC vào quỹ chi trả/i).first()).toBeVisible({ timeout: 90_000 });

  // Advance into tender window
  await advanceChain(60);

  const sellerBefore = await assetTokenBalance(assetId, new Wallet(LAB_KEYS.investorA).address);
  const usdcBefore = await usdcBalance(new Wallet(LAB_KEYS.investorA).address);

  // Investor tenders via UI (wallet injected)
  const investor = await pageAs(browser, "Investor A", LAB_KEYS.investorA);
  await investor.goto("/dashboard/corporate-actions", { waitUntil: "load", timeout: 120_000 });
  const invItem = investor.locator("li").filter({ hasText: new RegExp(`#${actionId}\\b`) }).first();
  await expect(invItem.locator('input[name="amount"]')).toBeVisible({ timeout: 30_000 });
  await invItem.locator('input[name="amount"]').fill("5");
  await invItem.getByRole("button", { name: /^Đăng ký bán lại$/ }).click();
  await expect(investor.getByText(/Đã đăng ký bán token vào đợt mua lại/i).first()).toBeVisible({ timeout: 90_000 });

  // RedemptionVault.finalizeBuyback requires block.timestamp > end; finalize via Issuer UI
  await advanceChain(7300);
  await issuerPage.reload({ waitUntil: "load", timeout: 120_000 });
  await selectIssuerAsset();
  const finBtn = issuerItem.getByRole("button", { name: /^Chốt phân bổ$/ });
  await expect(finBtn).toBeVisible({ timeout: 30_000 });
  await finBtn.click();
  await expect(issuerPage.getByText(/Đã chốt tỷ lệ phân bổ mua lại/i).first()).toBeVisible({ timeout: 90_000 });

  // Investor claims mUSDC via UI
  await investor.reload({ waitUntil: "load", timeout: 120_000 });
  const claimBtn = invItem.getByRole("button", { name: /^Nhận mUSDC$/ });
  await expect(claimBtn).toBeVisible({ timeout: 30_000 });
  await claimBtn.click();
  await expect(investor.getByText(/Đã nhận mUSDC từ đợt mua lại/i).first()).toBeVisible({ timeout: 90_000 });

  const sellerAfter = await assetTokenBalance(assetId, new Wallet(LAB_KEYS.investorA).address);
  const usdcAfter = await usdcBalance(new Wallet(LAB_KEYS.investorA).address);
  expect(sellerAfter).toBe(sellerBefore - maxAmt);
  expect(usdcAfter).toBe(usdcBefore + price * BigInt(5));
});

test("auditor portal: view audit log, reconcile holders, export CSV", async ({ browser }) => {
  const page = await pageAs(browser, "Kiểm toán Lab", LAB_KEYS.auditor);
  await page.goto("/dashboard/auditor");
  await expect(page.getByRole("button", { name: /Nhật ký kiểm toán/ })).toBeVisible({ timeout: 60_000 });
  await page.getByRole("button", { name: /Nhật ký kiểm toán/ }).click();
  await expect(page.locator("table, .ds-table, tbody").first()).toBeVisible({ timeout: 60_000 });

  await page.getByRole("button", { name: /Đối chiếu/ }).click();
  // Trigger holders reconcile for our asset
  const assetSelect = page.locator("select").first();
  if (await assetSelect.count()) {
    const opt = page.locator("option").filter({ hasText: title }).first();
    if (await opt.count()) {
      const val = await opt.getAttribute("value");
      if (val) await assetSelect.selectOption(val);
    }
  }
  await expect(page.getByText(/Khớp|Lệch|đối chiếu|holders/i).first()).toBeVisible({ timeout: 90_000 });

  const auditorTok = await login("auditor");
  const holders = await api<{ mismatches?: unknown[]; ok?: boolean; items?: unknown[] }>(
    "GET",
    `/auditor/reconcile/holders/${assetId}`,
    auditorTok,
  );
  expect(holders).toBeTruthy();

  const csvRes = await fetch(
    `${process.env.E2E_API_URL ?? "http://127.0.0.1:8000"}/auditor/export/audit-log.csv`,
    { headers: { authorization: `Bearer ${auditorTok}` } },
  );
  expect(csvRes.ok).toBeTruthy();
  const csv = await csvRes.text();
  expect(csv.length).toBeGreaterThan(10);
  expect(csv.toLowerCase()).toMatch(/actor|entity|action|id/);

  const exportBtn = page.getByRole("button", { name: /Xuất CSV nhật ký/ });
  if (await exportBtn.isVisible().catch(() => false)) {
    const [download] = await Promise.all([page.waitForEvent("download").catch(() => null), exportBtn.click()]);
    if (download) expect(download.suggestedFilename()).toMatch(/\.csv$/i);
  }
});

test("NQ05 offering: domestic investor blocked from primary subscribe and order-book receive", async ({
  browser,
}) => {
  await whitelist("investorA", false, 2);
  await whitelist("investorB", false, 2);
  const compliance = await login("compliance");
  const allAccounts = await api<{ username: string; id: number }[]>("GET", "/auth/accounts");
  const invBId = allAccounts.find((a) => a.username === "investorB")!.id;
  await api("POST", "/kyc/nationality", compliance, { user_id: invBId, foreign: true });
  try {
    const nq = await seedSettledOffering({
      stamp: `nq${stamp}`,
      supply: 20,
      softCap: 20,
      hardCap: 20,
      foreignOnly: true,
      settle: false,
    });

    const invA = await login("investorA");
    await api("POST", "/usdc/faucet", invA, { amount: (BigInt(20_000) * USDC).toString() });

    // 1. Domestic subscribe via API must fail specifically due to NQ05 foreign-only gate
    let blocked = "";
    try {
      await apiWithWallet("POST", `/offerings/${nq.offeringId}/subscribe`, invA, LAB_KEYS.investorA, {
        amount: "1",
      });
    } catch (err) {
      blocked = String(err);
    }
    expect(blocked).toMatch(/chỉ dành cho nhà đầu tư nước ngoài|foreign|nq05/i);

    const offPage = await pageAs(browser, "Investor A", LAB_KEYS.investorA);
    await offPage.goto(`/dashboard/offerings/${nq.offeringId}`, { waitUntil: "domcontentloaded", timeout: 120_000 });
    await expect(offPage.getByText(/NQ05|nước ngoài|foreign/i).first()).toBeVisible({ timeout: 60_000 });

    // 2. Foreign investor (investorB) subscribes full hard cap and settles so asset transitions to operating
    const issuer = await login("issuer");
    const invB = await login("investorB");
    await api("POST", "/usdc/faucet", invB, { amount: (BigInt(20_000) * USDC).toString() });
    await apiWithWallet("POST", `/offerings/${nq.offeringId}/subscribe`, invB, LAB_KEYS.investorB, {
      amount: "20",
    });
    await api("POST", `/offerings/${nq.offeringId}/finalize`, issuer);
    await api("POST", `/offerings/${nq.offeringId}/settle`, issuer, { max_count: 50 });

    try {
      await api("PUT", `/rules/${nq.assetId}/foreign-only`, compliance, { foreign_only: true });
    } catch {
      /* already true */
    }

    await offPage.goto(`/dashboard/trading?asset=${nq.assetId}`, { waitUntil: "domcontentloaded", timeout: 120_000 });
    await expect(offPage.getByText(/Đặt lệnh giới hạn/i).first()).toBeVisible({ timeout: 60_000 });

    // 3. Asset is now operating; domestic investor with valid EIP-712 signature must be blocked by 403 foreign_only
    let obBlocked = "";
    try {
      const td = await api<{
        order: Record<string, unknown>;
        typed_data: {
          domain: Record<string, unknown>;
          types: Record<string, { name: string; type: string }[]>;
          message: Record<string, unknown>;
        };
      }>("POST", `/orderbook/assets/${nq.assetId}/typed-data`, invA, {
        side: "buy",
        amount: (BigInt(1) * TOKEN).toString(),
        price: (BigInt(50) * USDC).toString(),
      });
      const types = { ...td.typed_data.types };
      delete types.EIP712Domain;
      const signature = await new Wallet(LAB_KEYS.investorA).signTypedData(
        td.typed_data.domain,
        types,
        td.typed_data.message,
      );
      await apiWithWallet("POST", "/orderbook/orders", invA, LAB_KEYS.investorA, {
        order: td.order,
        signature,
        asset_id: nq.assetId,
      });
    } catch (err) {
      obBlocked = String(err);
    }
    expect(obBlocked).toMatch(/foreign_only|nq05|chỉ nhà đầu tư nước ngoài/i);
  } finally {
    await api("POST", "/kyc/nationality", compliance, { user_id: invBId, foreign: false }).catch(() => {});
  }
});

test("liquidation: enable governance and sell_asset motion path (Sold/ForSale gate documented)", async ({
  browser,
}) => {
  const issuerTok = await login("issuer");
  try {
    await api("POST", `/governance/assets/${assetId}/enable`, issuerTok);
  } catch {
    /* already */
  }

  const invA = await login("investorA");
  const motion = await api<{ id: number }>("POST", "/governance/motions", invA, {
    asset_id: assetId,
    template: "sell_asset",
    title: `Bán tài sản ${stamp}`,
    body: "E2E sell for liquidation",
    payload: {},
  });
  await api("POST", `/governance/motions/${motion.id}/submit`, invA);
  const invB = await login("investorB");
  await api("POST", `/governance/motions/${motion.id}/second`, invB);
  const stage = (await api<{ stage: string }>("GET", `/governance/motions/${motion.id}`, invA)).stage;
  expect(stage).toBe("discussion");

  const page = await pageAs(browser, "Investor A", LAB_KEYS.investorA);
  await page.goto(`/dashboard/governance/motions/${motion.id}`, { waitUntil: "domcontentloaded", timeout: 120_000 });
  await expect(page.getByText(/Bán tài sản|sell|ForSale|rao bán/i).first()).toBeVisible({ timeout: 60_000 });

  // Lab time travel past 48h discussion window unlocks open-voting on chain
  await labAdvance(49 * 3600, 5);
  await apiWithWallet("POST", `/governance/motions/${motion.id}/open-voting`, invA, LAB_KEYS.investorA, {});
  const votingStage = (await api<{ stage: string }>("GET", `/governance/motions/${motion.id}`, invA)).stage;
  expect(votingStage).toBe("voting");

  // Attempt liquidation before PropertyRecord reaches Sold — expects PropertyNotSold
  const accounts = await api<{ username: string; address: string }[]>("GET", "/auth/accounts");
  const issuerAddr = accounts.find((a) => a.username === "issuer")!.address;
  const govAssets = await api<{ asset_id: number; enabled: boolean; record?: string }[]>(
    "GET",
    "/governance/assets",
    issuerTok,
  );
  const hit = govAssets.find((a) => a.asset_id === assetId && a.enabled);
  expect(hit?.record).toMatch(/^0x[0-9a-fA-F]{40}$/);
  const record = hit!.record!;

  const now = Math.floor((await chainNowMs()) / 1000);
  let liqError = "";
  try {
    await apiWithWallet("POST", `/corporate-actions/assets/${assetId}/liquidations`, issuerTok, LAB_KEYS.issuer, {
      property_record: record,
      spv_wallet: issuerAddr,
      deadline: now + 40 * 86400,
      proceeds_raw: (BigInt(valuationUsdc) * USDC).toString(),
      sale_price_raw: (BigInt(valuationUsdc) * USDC).toString(),
    });
  } catch (err) {
    liqError = String(err);
  }
  const propertyNotSoldSelector = keccak256(toUtf8Bytes("PropertyNotSold(address)")).slice(2, 10);
  expect(liqError).toBeTruthy();
  expect(liqError).toMatch(new RegExp(`PropertyNotSold|Property.*Sold|${propertyNotSoldSelector}`, "i"));

  const issuerPage = await pageAs(browser, "Issuer Lab", LAB_KEYS.issuer);
  await issuerPage.goto("/dashboard/corporate-actions");
  await expect(issuerPage.getByText(/Mở thanh lý|Mua lại|corporate/i).first()).toBeVisible({ timeout: 60_000 });
});
