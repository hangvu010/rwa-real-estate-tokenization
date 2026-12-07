import { expect, test, type Browser, type Page } from "@playwright/test";
import { Wallet } from "ethers";
import { TOKEN, advanceChain, api, chainNowMs, approveDossier, login, merkleDividend, whitelist } from "./lab";
import { injectWallet } from "./wallet";

/**
 * Journeys through the real UI. Investors sign with an injected test wallet (no custodial keys):
 * 1. register with an own wallet + Compliance approves the KYC,
 * 2. issuer wizard: dossier (asset, certificate hash, SPV) and submit; staff review goes through the API;
 *    then tokenize, offering terms and scheduling on chain in the wizard,
 * 3. primary purchase in sales v2: subscribe into OfferingEscrow (OTP + approve/subscribe transactions),
 *    issuer closes the offering and allocates in the UI,
 * 4. secondary trade (escrow listing, another investor buys),
 * 5. Merkle dividend claim.
 */

const INVESTOR_B_KEY = "0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a"; // Anvil #4 (lab investorB)
const stamp = Date.now().toString(36);
const title = `E2E Playwright ${stamp}`;
const symbol = `PW${stamp.slice(-4).toUpperCase()}`;
const username = `pw${stamp}`;
const password = "e2e-password-123";
const fullName = `Nguyen Playwright ${stamp}`;
const investorKey = Wallet.createRandom().privateKey;
const SUPPLY = 20; // the whole supply is offered; the investor buys all of it, so the hard cap closes the offering
let assetId = 0;
let offeringPath = "";
let investorAddress = "";

test.describe.configure({ mode: "serial" });

test.beforeAll(async () => {
  await whitelist("issuer", false, 2);
  await whitelist("investorB", false, 1);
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

/** "YYYY-MM-DDTHH:mm" in the browser's zone, for <input type="datetime-local">. */
function localInput(d: Date) {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

test("issuer wizard: dossier, review, tokenize, terms, schedule on chain", async ({ browser }) => {
  const page = await (await browser.newContext()).newPage();
  await loginLab(page, "Issuer Lab");
  // The issuer's asset list is the only way in: no one-page create-and-tokenize form that skips review.
  await page.goto("/dashboard");
  await expect(page.getByRole("heading", { name: "Tài sản", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: /Tạo & token hóa|Lưu nháp/ })).toHaveCount(0);
  await page.getByRole("link", { name: "Hồ sơ phát hành mới" }).first().click();

  // 1. asset
  await page.getByLabel("Tên tài sản").fill(title);
  await page.getByLabel("Diện tích sử dụng").fill("74");
  await page.getByLabel("Địa chỉ").fill("12 Lam Sơn, phường Bến Nghé, TP.HCM");
  await page.getByRole("button", { name: "Tạo hồ sơ nháp", exact: true }).click();
  await page.waitForURL(/\/dashboard\/dossiers\/\d+/);
  const dossierId = Number(page.url().match(/dossiers\/(\d+)/)![1]);

  // 2. certificate: the hash is computed in the browser from the chosen file
  await page.getByLabel("Số vào sổ cấp GCN").fill(`CS ${stamp.toUpperCase()}`);
  await page.locator('input[type="file"]').setInputFiles({ name: "gcn.pdf", mimeType: "application/pdf", buffer: Buffer.from(`GCN ${stamp}`) });
  await expect(page.getByLabel("Mã băm SHA-256")).toHaveValue(/^[0-9a-f]{64}$/);
  await page.getByRole("button", { name: "Lưu và tiếp tục", exact: true }).click();

  // 3. supply + SPV (the SPV wallet defaults to the issuer's)
  await page.getByLabel("Tổng cung tối đa").fill(String(SUPPLY));
  await page.getByLabel("Tên pháp nhân SPV").fill(`SPV ${title}`);
  await page.getByRole("button", { name: "Lưu và tiếp tục", exact: true }).click();

  // 4. submit
  await page.getByRole("button", { name: "Nộp hồ sơ", exact: true }).click();
  await expect(page.getByText("Đã nộp hồ sơ")).toBeVisible();

  await approveDossier(dossierId, SUPPLY * 50);
  await page.reload();

  // 5. tokenize
  await page.getByLabel("Mã token").fill(symbol);
  await page.getByRole("button", { name: "Tạo token", exact: true }).click();
  await expect(page.getByText(new RegExp(`Đã tạo token ${symbol}`))).toBeVisible({ timeout: 90_000 });

  // 6. terms: everything is offered, opening in two minutes (the test then moves the lab chain clock)
  await page.getByLabel("Giá mỗi token").fill("50");
  await page.getByLabel("Soft cap").fill(String(SUPPLY));
  await page.getByLabel("Hard cap").fill(String(SUPPLY));
  await page.getByLabel("Hạn mức KYC cấp 1").fill(String(SUPPLY));
  await page.getByLabel("Hạn mức KYC cấp 2").fill(String(SUPPLY));
  const chainNow = await chainNowMs();
  await page.getByLabel("Mở nhận đăng ký").fill(localInput(new Date(chainNow + 3 * 60_000)));
  await page.getByLabel("Đóng đợt").fill(localInput(new Date(chainNow + 14 * 86_400_000)));
  await page.getByRole("button", { name: "Lưu điều khoản", exact: true }).click();

  // 7. schedule on OfferingEscrow
  await page.getByRole("button", { name: "Lên lịch trên chain", exact: true }).click();
  await expect(page.getByText("Đợt chào bán đã ghi lên chain").first()).toBeVisible({ timeout: 90_000 });
  await page.getByRole("link", { name: "Mở trang đợt chào bán" }).click();
  await page.waitForURL(/\/dashboard\/offerings\/\d+/);
  offeringPath = new URL(page.url()).pathname;
  const dossier = await api<{ real_estate_id: number }>("GET", `/workflow/dossiers/${dossierId}`, await login("issuer"));
  assetId = dossier.real_estate_id;

  // Back on the asset list the dossier sits at step 8 of 9 with the next action for the issuer.
  await page.goto("/dashboard");
  const row = page.getByRole("row").filter({ hasText: title });
  await expect(row.getByText("Đang chào bán")).toBeVisible();
  await expect(row.getByText("Bước 8/9")).toBeVisible();
  await expect(row.getByRole("link", { name: "Theo dõi đợt chào bán" })).toBeVisible();
  await advanceChain(5 * 60);
});

test("primary purchase: subscribe into escrow with OTP and wallet, issuer closes and allocates", async ({ browser }) => {
  const page = await investorPage(browser, investorKey);
  await loginWithPassword(page);
  await page.getByRole("button", { name: /Nhận 10\.000 mUSDC/ }).click();
  await expect(page.getByText("Đã nhận 10.000 mUSDC")).toBeVisible();

  await page.goto("/dashboard/offerings");
  await page.locator("tr").filter({ hasText: title }).getByRole("link", { name: "Xem và đăng ký" }).click();
  await page.getByLabel("Số token").fill(String(SUPPLY));
  await expect(page.getByText("1.000 mUSDC").first()).toBeVisible();
  await page.getByRole("button", { name: "Đăng ký và ký quỹ", exact: true }).click();
  await confirmOtp(page);
  await expect(page.getByText(new RegExp(`Đã ký quỹ đăng ký ${SUPPLY} token`))).toBeVisible({ timeout: 90_000 });
  await expect(page.getByText("Đang ký quỹ").first()).toBeVisible();

  const issuer = await (await browser.newContext()).newPage();
  await loginLab(issuer, "Issuer Lab");
  await issuer.goto(offeringPath);
  await issuer.getByRole("button", { name: "Chốt đợt, đạt soft cap", exact: true }).click();
  await expect(issuer.getByText("Đã chốt đợt chào bán")).toBeVisible({ timeout: 90_000 });
  await issuer.getByRole("button", { name: "Phân bổ token, chuyển tiền cho SPV", exact: true }).click();
  await expect(issuer.getByText("Đã phân bổ token và chuyển tiền")).toBeVisible({ timeout: 90_000 });

  await page.reload();
  await expect(page.getByText("Đã nhận token").first()).toBeVisible();
  expect(await balance(investorAddress)).toBe(BigInt(SUPPLY) * TOKEN);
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
  expect(await balance(investorAddress)).toBe(BigInt(SUPPLY - 5) * TOKEN); // 5 escrowed by the Marketplace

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
