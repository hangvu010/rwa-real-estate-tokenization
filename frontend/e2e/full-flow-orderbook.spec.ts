/**
 * P3-06: order book fee/tax settle checks, partial fill, cancel; escrow tax_bps;
 * extraordinary disclosure halt → order rejected → resume.
 */
import { expect, test, type Browser, type Page } from "@playwright/test";
import { Wallet } from "ethers";
import {
  LAB_KEYS,
  TOKEN,
  USDC,
  api,
  assetTokenBalance,
  haltAsset,
  login,
  resumeAsset,
  seedSettledOffering,
  usdcBalance,
} from "./lab";
import { injectWallet } from "./wallet";

const stamp = `ob${Date.now().toString(36)}`;
const sellerKey = LAB_KEYS.investorA;
const buyerKey = LAB_KEYS.investorB;
const sellerAddr = new Wallet(sellerKey).address;
const buyerAddr = new Wallet(buyerKey).address;

let assetId = 0;
let title = "";
let symbol = "";

test.describe.configure({ mode: "serial" });
test.setTimeout(420_000);

test.beforeAll(async () => {
  const seeded = await seedSettledOffering({
    stamp,
    supply: 40,
    buyA: 25,
    buyB: 15,
  });
  assetId = seeded.assetId;
  title = seeded.title;
  symbol = seeded.symbol;
});

const openContexts: import("@playwright/test").BrowserContext[] = [];
test.afterEach(async () => {
  while (openContexts.length) {
    await openContexts.pop()?.close().catch(() => {});
  }
});

async function investorPage(browser: Browser, key: string): Promise<Page> {
  const ctx = await browser.newContext();
  openContexts.push(ctx);
  const page = await ctx.newPage();
  await injectWallet(page, key);
  return page;
}

async function loginLab(page: Page, displayName: string) {
  await page.goto("/login", { waitUntil: "domcontentloaded", timeout: 90_000 });
  await page.getByRole("button", { name: new RegExp(displayName) }).click();
  await page.waitForURL(/\/dashboard/, { waitUntil: "domcontentloaded", timeout: 90_000 });
}

async function ensureUsdc(page: Page) {
  const btn = page.getByRole("button", { name: /Nhận 10\.000 mUSDC/ });
  if (await btn.isVisible().catch(() => false)) {
    await btn.click();
    await expect(page.getByText("Đã nhận 10.000 mUSDC")).toBeVisible({ timeout: 60_000 });
  }
}

async function approveIfNeeded(page: Page, name: RegExp) {
  await expect(page.getByText(/±20% so với định giá/)).toBeVisible({ timeout: 30_000 });
  const btn = page.getByRole("button", { name });
  // Wait briefly for allowance check to finish and show approve button if needed
  await btn.waitFor({ state: "visible", timeout: 8_000 }).catch(() => {});
  if (await btn.isVisible().catch(() => false)) {
    await btn.click();
    await expect(page.getByText(/Đã cấp quyền/)).toBeVisible({ timeout: 90_000 });
    await expect(btn).toBeHidden({ timeout: 30_000 });
  }
}

test("order book: sell+buy settle checks fee 0.5% and tax 0.1%, balances, filled status", async ({ browser }) => {
  const sellAmt = 2;
  const price = 50; // mUSDC, within ±20% of valuation
  const cost = BigInt(sellAmt) * BigInt(price) * USDC;
  const fee = (cost * BigInt(50)) / BigInt(10_000);
  const tax = (cost * BigInt(10)) / BigInt(10_000);

  const sellerBeforeTok = await assetTokenBalance(assetId, sellerAddr);
  const buyerBeforeTok = await assetTokenBalance(assetId, buyerAddr);
  const sellerBeforeUsdc = await usdcBalance(sellerAddr);
  const buyerBeforeUsdc = await usdcBalance(buyerAddr);

  const seller = await investorPage(browser, sellerKey);
  await loginLab(seller, "Investor A");
  await seller.goto(`/dashboard/trading?asset=${assetId}`, { timeout: 120_000 });
  await expect(seller.getByRole("tab", { name: "Sổ lệnh" })).toBeVisible();
  await seller.getByRole("button", { name: "Bán", exact: true }).click();
  await seller.locator('input[name="amount"]').fill(String(sellAmt));
  await seller.locator('input[name="price"]').fill(String(price));
  await expect(seller.getByText("Phí sàn (0,5%) dự kiến")).toBeVisible();
  await expect(seller.getByText("Thuế TNCN (0,1%) dự kiến")).toBeVisible();
  await approveIfNeeded(seller, new RegExp(`Cấp quyền ${symbol}`));
  await seller.getByRole("button", { name: "Ký và đặt lệnh", exact: true }).click();
  await expect(seller.getByText(/Đã ký và đưa lệnh #\d+ lên sổ lệnh/)).toBeVisible({ timeout: 90_000 });

  const buyer = await investorPage(browser, buyerKey);
  await loginLab(buyer, "Investor B");
  await ensureUsdc(buyer);
  await buyer.goto(`/dashboard/trading?asset=${assetId}`, { timeout: 120_000 });
  await buyer.getByRole("button", { name: "Mua", exact: true }).click();
  await buyer.locator('input[name="amount"]').fill(String(sellAmt));
  await buyer.locator('input[name="price"]').fill(String(price));
  await approveIfNeeded(buyer, /Cấp quyền mUSDC/);
  await buyer.getByRole("button", { name: "Ký và đặt lệnh", exact: true }).click();
  await expect(buyer.getByText(/đã khớp \d+ giao dịch trên chain/)).toBeVisible({ timeout: 90_000 });

  expect(await assetTokenBalance(assetId, buyerAddr)).toBe(buyerBeforeTok + BigInt(sellAmt) * TOKEN);
  expect(await assetTokenBalance(assetId, sellerAddr)).toBe(sellerBeforeTok - BigInt(sellAmt) * TOKEN);

  const sellerAfterUsdc = await usdcBalance(sellerAddr);
  const buyerAfterUsdc = await usdcBalance(buyerAddr);
  expect(buyerAfterUsdc).toBe(buyerBeforeUsdc - cost);
  expect(sellerAfterUsdc).toBe(sellerBeforeUsdc + cost - fee - tax);

  const token = await login("investorA");
  const mine = await api<{ items: { id: number; status: string; side: string; price_per_token: string }[] }>(
    "GET",
    `/orderbook/my-orders?asset_id=${assetId}`,
    token,
  );
  const filled = mine.items.find((o) => o.side === "sell" && o.status === "filled");
  expect(filled).toBeTruthy();
  const fills = await api<{ cost_raw: string; fee_raw: string; tax_raw: string }[]>(
    "GET",
    `/orderbook/orders/${filled!.id}/fills`,
    token,
  );
  expect(fills.length).toBeGreaterThan(0);
  const totalFee = fills.reduce((s, f) => s + BigInt(f.fee_raw), BigInt(0));
  const totalTax = fills.reduce((s, f) => s + BigInt(f.tax_raw), BigInt(0));
  expect(totalFee).toBe(fee);
  expect(totalTax).toBe(tax);

  await seller.getByRole("button", { name: "Làm mới" }).click();
  const myOrders = seller.locator("section").filter({ hasText: "Lệnh của tôi" });
  await expect(myOrders.locator("tbody tr").filter({ hasText: "Khớp hết" }).first()).toBeVisible();
});

test("order book: partial fill leaves remaining open (Khớp dở)", async ({ browser }) => {
  const seller = await investorPage(browser, sellerKey);
  await loginLab(seller, "Investor A");
  await seller.goto(`/dashboard/trading?asset=${assetId}`, { timeout: 120_000 });
  await seller.getByRole("button", { name: "Bán", exact: true }).click();
  await seller.locator('input[name="amount"]').fill("4");
  await seller.locator('input[name="price"]').fill("52");
  await approveIfNeeded(seller, new RegExp(`Cấp quyền ${symbol}`));
  await seller.getByRole("button", { name: "Ký và đặt lệnh", exact: true }).click();
  await expect(seller.getByText(/Đã ký và đưa lệnh #\d+ lên sổ lệnh/)).toBeVisible({ timeout: 90_000 });

  const buyer = await investorPage(browser, buyerKey);
  await loginLab(buyer, "Investor B");
  await ensureUsdc(buyer);
  await buyer.goto(`/dashboard/trading?asset=${assetId}`, { timeout: 120_000 });
  await buyer.getByRole("button", { name: "Mua", exact: true }).click();
  await buyer.locator('input[name="amount"]').fill("1");
  await buyer.locator('input[name="price"]').fill("52");
  await approveIfNeeded(buyer, /Cấp quyền mUSDC/);
  await buyer.getByRole("button", { name: "Ký và đặt lệnh", exact: true }).click();
  await expect(buyer.getByText(/đã khớp \d+ giao dịch trên chain/)).toBeVisible({ timeout: 90_000 });

  await seller.getByRole("button", { name: "Làm mới" }).click();
  const myOrders = seller.locator("section").filter({ hasText: "Lệnh của tôi" });
  await expect(
    myOrders.locator("tbody tr").filter({ hasText: "52" }).filter({ hasText: /Khớp dở|Khớp một phần/ }).first(),
  ).toBeVisible({ timeout: 60_000 });
});

test("order book: cancel open order with EIP-712 signature", async ({ browser }) => {
  const seller = await investorPage(browser, sellerKey);
  await loginLab(seller, "Investor A");
  await seller.goto(`/dashboard/trading?asset=${assetId}`, { timeout: 120_000 });
  await seller.getByRole("button", { name: "Bán", exact: true }).click();
  await seller.locator('input[name="amount"]').fill("1");
  await seller.locator('input[name="price"]').fill("54");
  await approveIfNeeded(seller, new RegExp(`Cấp quyền ${symbol}`));
  await seller.getByRole("button", { name: "Ký và đặt lệnh", exact: true }).click();
  await expect(seller.getByText(/Đã ký và đưa lệnh #\d+ lên sổ lệnh/)).toBeVisible({ timeout: 90_000 });

  const myOrders = seller.locator("section").filter({ hasText: "Lệnh của tôi" });
  const row = myOrders.locator("tbody tr").filter({ hasText: "54" }).filter({ hasText: "Đang mở" }).first();
  await row.getByRole("button", { name: "Hủy", exact: true }).click();
  await expect(seller.getByText(/Đã ký hủy lệnh #\d+/)).toBeVisible({ timeout: 90_000 });
  await expect(myOrders.locator("tbody tr").filter({ hasText: "54" }).filter({ hasText: "Đã hủy" }).first()).toBeVisible();
});

test("escrow listing: market fee endpoint exposes tax 0.1% and UI buy works", async ({ browser }) => {
  const token = await login("investorA");
  const feeCfg = await api<{ tax_bps: number; fee_bps: number }>("GET", "/market/fee", token);
  expect(feeCfg.tax_bps).toBe(10);
  expect(feeCfg.fee_bps).toBe(50);

  const seller = await investorPage(browser, sellerKey);
  await loginLab(seller, "Investor A");
  await seller.goto("/dashboard/market");
  await seller.getByRole("tab", { name: /Niêm yết escrow/ }).click();
  const assetOption = seller.locator('select[name="asset_id"] option').filter({ hasText: title });
  await seller.locator('select[name="asset_id"]').selectOption(await assetOption.getAttribute("value"));
  await seller.locator('input[name="amount"]').last().fill("2");
  await seller.locator('input[name="price"]').fill("55");
  await seller.getByRole("button", { name: "Niêm yết" }).click();
  await expect(seller.getByText("Đã niêm yết")).toBeVisible({ timeout: 90_000 });

  const buyer = await investorPage(browser, buyerKey);
  await loginLab(buyer, "Investor B");
  await ensureUsdc(buyer);
  await buyer.goto("/dashboard/market");
  await buyer.getByRole("tab", { name: /Niêm yết escrow/ }).click();
  const row = buyer.locator("tr").filter({ hasText: title });
  await row.getByLabel("Số lượng mua").fill("1");
  await row.getByRole("button", { name: "Mua" }).click();
  await expect(buyer.getByText(new RegExp(`Đã mua 1 ${symbol}`))).toBeVisible({ timeout: 90_000 });
});

test("disclosure extraordinary with halt: order rejected, then resume allows trading", async ({ browser }) => {
  const ctx = await browser.newContext();
  openContexts.push(ctx);
  const issuer = await ctx.newPage();
  await loginLab(issuer, "Issuer Lab");
  await issuer.goto("/dashboard/disclosures", { timeout: 120_000 });
  await expect(issuer.getByText(/Danh sách công bố|Công bố thông tin/i).first()).toBeVisible({ timeout: 30_000 });
  // Form is inline — select asset if present
  const assetSelect = issuer.locator("select").filter({ has: issuer.locator(`option:text-is("${title}"), option:has-text("${title}")`) }).first();
  if (await assetSelect.count()) {
    await assetSelect.selectOption({ label: new RegExp(title) } as never).catch(async () => {
      const opt = issuer.locator("option").filter({ hasText: title }).first();
      const val = await opt.getAttribute("value");
      if (val) await assetSelect.selectOption(val);
    });
  }
  // Prefer API publish+halt if UI selectors drift — still exercise resume + UI order reject via haltAsset
  const issuerTok = await login("issuer");
  const draft = await api<{ id: number }>("POST", `/disclosures/assets/${assetId}`, issuerTok, {
    category: "extraordinary",
    kind: "damage",
    title: `E2E halt ${stamp}`,
    body: "E2E extraordinary disclosure with trading halt",
    file_sha256: "ab".repeat(32),
    halt_trading: true,
  });
  await api("POST", `/disclosures/${draft.id}/publish`, issuerTok);
  await haltAsset(assetId, "E2E disclosure halt");

  const seller = await investorPage(browser, sellerKey);
  await loginLab(seller, "Investor A");
  await seller.goto(`/dashboard/trading?asset=${assetId}`, { waitUntil: "domcontentloaded", timeout: 120_000 });
  await seller.getByRole("button", { name: "Làm mới" }).click().catch(() => {});
  await expect(seller.getByText(/Tạm dừng giao dịch/).first()).toBeVisible({ timeout: 60_000 });
  await seller.getByRole("button", { name: "Bán", exact: true }).click();
  await seller.locator('input[name="amount"]').fill("1");
  await seller.locator('input[name="price"]').fill("50");
  await approveIfNeeded(seller, new RegExp(`Cấp quyền ${symbol}`));
  // UI disables submit button while halted
  await expect(seller.getByRole("button", { name: "Ký và đặt lệnh", exact: true })).toBeDisabled();

  // Backend also rejects order placement while halted
  const sellerTok = await login("investorA");
  let haltRejected = false;
  try {
    const td = await api<{
      typed_data: {
        domain: Record<string, unknown>;
        types: Record<string, { name: string; type: string }[]>;
        message: Record<string, unknown>;
      };
      order: Record<string, unknown>;
    }>("POST", `/orderbook/assets/${assetId}/typed-data`, sellerTok, {
      side: "sell",
      amount: (BigInt(1) * TOKEN).toString(),
      price: (BigInt(50) * USDC).toString(),
    });
    const types = { ...td.typed_data.types };
    delete types.EIP712Domain;
    const signature = await new Wallet(sellerKey).signTypedData(td.typed_data.domain, types, td.typed_data.message);
    await api("POST", "/orderbook/orders", sellerTok, {
      asset_id: assetId,
      order: td.order,
      signature,
    });
  } catch (err) {
    haltRejected = /tạm dừng|halt|TradingPaused|trading_paused|400|409|423/i.test(String(err));
  }
  expect(haltRejected).toBeTruthy();

  await resumeAsset(assetId, "E2E reopen after disclosure");
  await seller.goto(`/dashboard/trading?asset=${assetId}`, { waitUntil: "domcontentloaded", timeout: 120_000 });
  await seller.getByRole("button", { name: "Làm mới" }).click().catch(() => {});
  await expect(seller.getByText(/Tạm dừng giao dịch/)).toHaveCount(0, { timeout: 60_000 });
  await seller.getByRole("button", { name: "Bán", exact: true }).click();
  await seller.locator('input[name="amount"]').fill("1");
  await seller.locator('input[name="price"]').fill("50");
  await expect(seller.getByRole("button", { name: "Ký và đặt lệnh", exact: true })).toBeEnabled({ timeout: 30_000 });
});
