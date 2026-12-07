import { expect, test, type Browser, type Page } from "@playwright/test";
import { Wallet } from "ethers";
import { TOKEN, api, login, merkleDividend, openSaleAsset } from "./lab";
import { injectWallet } from "./wallet";

/**
 * Investor journeys through the real UI, signed by an injected test wallet (no custodial keys):
 * 1. register with an own wallet + Compliance approves the KYC,
 * 2. primary purchase (EIP-712 PurchaseAck + OTP + approve/buy transactions),
 * 3. secondary trade (escrow listing, another investor buys),
 * 4. Merkle dividend claim.
 * Staff steps that are not under test (asset setup, dividend funding) go through the API.
 */

const INVESTOR_B_KEY = "0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a"; // Anvil #4 (lab investorB)
const stamp = Date.now().toString(36);
const title = `E2E Playwright ${stamp}`;
const symbol = `PW${stamp.slice(-4).toUpperCase()}`;
const username = `pw${stamp}`;
const password = "e2e-password-123";
const fullName = `Nguyen Playwright ${stamp}`;
const investorKey = Wallet.createRandom().privateKey;
let assetId = 0;
let investorAddress = "";

test.describe.configure({ mode: "serial" });

test.beforeAll(async () => {
  assetId = await openSaleAsset(title, symbol);
  const compliance = await login("compliance");
  const accounts = await api<{ username: string; id: number }[]>("GET", "/auth/accounts");
  const b = accounts.find((a) => a.username === "investorB")!;
  await api("POST", `/kyc/whitelist/${b.id}?foreign=true`, compliance);
});

async function investorPage(browser: Browser, key: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await injectWallet(page, key);
  return page;
}

async function loginWithPassword(page: Page) {
  await page.goto("/login");
  await page.locator('select[name="username"]').selectOption(username);
  await page.locator('input[name="password"]').fill(password);
  await page.getByRole("button", { name: "Đăng nhập", exact: true }).click();
  await page.waitForURL(/\/dashboard/);
}

async function loginLab(page: Page, displayName: string) {
  await page.goto("/login");
  await page.getByRole("button", { name: new RegExp(displayName) }).click();
  await page.waitForURL(/\/dashboard/);
}

/** Payment OTP modal in lab mode shows the code; type it and confirm. */
async function confirmOtp(page: Page) {
  const code = page.locator('[data-no-i18n="true"]').filter({ hasText: /^\d{6}$/ });
  await expect(code).toBeVisible();
  await page.getByPlaceholder("••••••").fill((await code.innerText()).trim());
  await page.getByRole("button", { name: "Xác nhận & thanh toán" }).click();
}

async function balance(address: string): Promise<bigint> {
  return BigInt((await api<{ balance: string }>("GET", `/assets/${assetId}/balance/${address}`)).balance);
}

test("register with my own wallet, then Compliance approves the KYC", async ({ browser }) => {
  const page = await investorPage(browser, investorKey);
  investorAddress = new Wallet(investorKey).address;
  await page.goto("/register");
  await page.locator('input[name="username"]').fill(username);
  await page.locator('input[name="display_name"]').fill(`Playwright ${stamp}`);
  await page.locator('input[name="email"]').fill(`${username}@example.com`);
  await page.locator('input[name="password"]').fill(password);
  await page.locator('input[name="password2"]').fill(password);
  await page.locator('input[name="full_name"]').fill(fullName);
  await page.locator('input[name="cccd"]').fill("0790" + String(Date.now()).slice(-8));
  await page.getByText("Ví MetaMask của tôi").click();
  await page.getByRole("button", { name: "Đăng ký" }).click();
  await page.waitForURL(/\/dashboard/);
  await expect(page.getByText("Chờ duyệt").first()).toBeVisible();
  await expect(page.getByText(`${investorAddress.slice(0, 6)}`).first()).toBeVisible();

  const staff = await (await browser.newContext()).newPage();
  await loginLab(staff, "Compliance Lab");
  const item = staff.locator("li").filter({ hasText: fullName });
  await item.locator("select").selectOption("0");
  await item.getByRole("button", { name: "Duyệt" }).click();
  await expect(staff.getByText(`Đã duyệt ${fullName}`)).toBeVisible();

  await page.reload();
  await expect(page.getByText("Đã xác minh").first()).toBeVisible();
});

test("primary purchase: EIP-712 acknowledgement, OTP, wallet-signed payment", async ({ browser }) => {
  const page = await investorPage(browser, investorKey);
  await loginWithPassword(page);
  await page.getByRole("button", { name: /Nhận 10\.000 mUSDC/ }).click();
  await expect(page.getByText("Đã nhận 10.000 mUSDC")).toBeVisible();

  await page.goto("/dashboard/sale");
  const row = page.locator("tr").filter({ hasText: title });
  await row.getByLabel("Số lượng mua").fill("20");
  await row.getByRole("button", { name: "Mua" }).click();
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Ký EIP-712 & tiếp tục" }).click();
  await confirmOtp(page);
  await expect(page.getByText(new RegExp(`Đã mua 20 ${symbol}`))).toBeVisible({ timeout: 90_000 });
  expect(await balance(investorAddress)).toBe(BigInt(20) * TOKEN);
});

test("secondary trade: escrow listing, another investor buys", async ({ browser }) => {
  const seller = await investorPage(browser, investorKey);
  await loginWithPassword(seller);
  await seller.goto("/dashboard/market");
  const assetOption = seller.locator('select[name="asset_id"] option').filter({ hasText: title });
  await seller.locator('select[name="asset_id"]').selectOption(await assetOption.getAttribute("value"));
  await seller.locator('input[name="amount"]').last().fill("5");
  await seller.locator('input[name="price"]').fill("70");
  await seller.getByRole("button", { name: "Niêm yết" }).click();
  await expect(seller.getByText("Đã niêm yết")).toBeVisible({ timeout: 90_000 });
  expect(await balance(investorAddress)).toBe(BigInt(15) * TOKEN); // 5 escrowed by the Marketplace

  const buyerB = new Wallet(INVESTOR_B_KEY).address;
  const before = await balance(buyerB);
  const buyer = await investorPage(browser, INVESTOR_B_KEY);
  await loginLab(buyer, "Investor B");
  const usdcB = BigInt((await api<{ balance: string }>("GET", `/usdc/balance/${buyerB}`, await login("investorB"))).balance);
  if (usdcB < BigInt(1_000) * BigInt(10) ** BigInt(6)) {
    await buyer.getByRole("button", { name: /Nhận 10\.000 mUSDC/ }).click();
    await expect(buyer.getByText("Đã nhận 10.000 mUSDC")).toBeVisible();
  }
  await buyer.goto("/dashboard/market");
  const row = buyer.locator("tr").filter({ hasText: title });
  await row.getByLabel("Số lượng mua").fill("2");
  await row.getByRole("button", { name: "Mua" }).click(); // lab accounts have no email, so no OTP step
  await expect(buyer.getByText(new RegExp(`Đã mua 2 ${symbol}`))).toBeVisible({ timeout: 90_000 });
  expect(await balance(buyerB)).toBe(before + BigInt(2) * TOKEN);
});

test("dividend claim from the investor's wallet", async ({ browser }) => {
  const label = `E2E cổ tức ${stamp}`;
  await merkleDividend(assetId, 1_000, label);
  const page = await investorPage(browser, investorKey);
  await loginWithPassword(page);
  await page.goto("/dashboard/dividends");
  const row = page.locator("tr").filter({ hasText: label });
  await row.getByRole("button", { name: "Nhận cổ tức" }).click();
  await expect(page.getByText(/Đã nhận .* về ví/)).toBeVisible({ timeout: 90_000 });
  await expect(row.getByRole("button", { name: "Nhận cổ tức" })).toHaveCount(0);
});
