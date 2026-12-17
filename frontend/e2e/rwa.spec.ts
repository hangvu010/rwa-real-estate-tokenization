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

// Track every context so it is closed after each test: leaked contexts keep memory on small
// machines, and Playwright writes a failure's error-context.md from the first context still open.
const openContexts: import("@playwright/test").BrowserContext[] = [];
test.afterEach(async () => {
  while (openContexts.length) {
    await openContexts.pop()?.close().catch(() => {});
  }
});

async function newTrackedPage(browser: Browser): Promise<Page> {
  const ctx = await browser.newContext();
  openContexts.push(ctx);
  return ctx.newPage();
}

async function investorPage(browser: Browser, key: string): Promise<Page> {
  const page = await newTrackedPage(browser);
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
  await page.getByText("Ví trình duyệt của tôi (MetaMask)").click();
  await page.getByRole("button", { name: "Đăng ký" }).click();
  await page.waitForURL(/\/dashboard/);
  await expect(page.getByText("Chờ duyệt").first()).toBeVisible();
  await expect(page.getByText(`${investorAddress.slice(0, 6)}`).first()).toBeVisible();

  const staff = await newTrackedPage(browser);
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
  const page = await newTrackedPage(browser);
  await loginLab(page, "Issuer Lab");
  // The issuer's asset list is the only way in: no one-page create-and-tokenize form that skips review.
  await page.goto("/dashboard");
  await expect(page.getByRole("heading", { name: "Tài sản", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: /Tạo & token hóa|Lưu nháp/ })).toHaveCount(0);
  await page.getByRole("link", { name: "Hồ sơ phát hành mới" }).first().click();

  // 1. basic info
  await page.getByLabel("Tên tài sản").fill(title);
  await page.getByLabel("Diện tích sử dụng").fill("74");
  await page.getByLabel("Địa chỉ").fill("12 Lam Sơn, phường Bến Nghé, TP.HCM");
  await page.getByLabel("Tỉnh / thành phố").fill("TP. Hồ Chí Minh");
  await page.getByLabel("Xã / phường").fill("Phường Bến Nghé");
  await page.getByLabel("Hiện trạng").fill("đang cho thuê");
  await page.getByLabel("Năm xây").fill("2019");
  await page.getByLabel("Số tầng").fill("20");
  await page.getByLabel("Diện tích đất").fill("50");
  await page.getByLabel("Diện tích sàn").fill("74");
  await page.getByRole("button", { name: "Tạo hồ sơ nháp", exact: true }).click();
  await page.waitForURL(/\/dashboard\/dossiers\/\d+/);
  const dossierId = Number(page.url().match(/dossiers\/(\d+)/)![1]);
  await expect(page.getByRole("heading", { name: "Tóm tắt hồ sơ" })).toBeVisible();

  // 2. certificate
  await page.getByLabel("Số vào sổ cấp GCN").fill(`CS ${stamp.toUpperCase()}`);
  await page.getByLabel("Số phát hành").fill(`CT ${stamp.toUpperCase()}`);
  await page.getByLabel("Thửa").fill("12");
  await page.getByLabel("Tờ bản đồ").fill("1");
  await page.getByLabel("Mục đích sử dụng").fill("ở tại đô thị");
  await page.getByLabel("Thời hạn").fill("lâu dài");
  await page.getByLabel("Hình thức sở hữu").fill("sở hữu riêng");
  await page.getByLabel("Tên chủ sở hữu").fill("Cong ty TNHH Lam Son");
  await page.locator('input[type="file"]').first().setInputFiles({ name: "gcn.pdf", mimeType: "application/pdf", buffer: Buffer.from(`GCN ${stamp}`) });
  await expect(page.getByLabel("Mã xác thực bản scan")).toHaveValue(/^[0-9a-f]{64}$/);
  await page.getByRole("button", { name: "Lưu và tiếp tục", exact: true }).click();

  // 3. owner legal papers
  // lease_contract is optional ("nếu có") and must not block submit when unticked.
  for (const label of [
    "CCCD / ĐKKD chủ sở hữu",
    "Đồng ý của đồng sở hữu",
    "Không tranh chấp",
    "Không kê biên",
    "Thế chấp đã giải chấp / không thế chấp",
    "Không vướng quy hoạch",
    "Giấy phép xây dựng",
  ]) {
    await page.getByLabel(label).check();
  }
  await page.getByRole("button", { name: "Lưu và tiếp tục", exact: true }).click();

  // 4. photos + inspection (≥6 + 1)
  const photoBuf = { name: "p.jpg", mimeType: "image/jpeg", buffer: Buffer.from(`photo-${stamp}`) };
  for (let i = 0; i < 6; i++) {
    await page.locator(".ds-drop").filter({ hasText: "Ảnh tài sản" }).locator('input[type="file"]').setInputFiles({ ...photoBuf, name: `p${i}.jpg`, buffer: Buffer.from(`photo-${stamp}-${i}`) });
    await expect(page.getByText(`${i + 1}/6`)).toBeVisible();
  }
  await page.locator(".ds-drop").filter({ hasText: "Báo cáo kiểm định" }).locator('input[type="file"]').setInputFiles({
    name: "kd.pdf", mimeType: "application/pdf", buffer: Buffer.from(`kd-${stamp}`),
  });
  await page.getByRole("button", { name: "Lưu và tiếp tục", exact: true }).click();

  // 5. two appraisers
  const until = localInput(new Date(Date.now() + 60 * 86_400_000));
  for (const i of [0, 1]) {
    await page.getByLabel("Tên thẩm định viên").nth(i).fill(`TDV ${i + 1}`);
    await page.getByLabel("Giá trị thẩm định").nth(i).fill(String(SUPPLY * 50));
    await page.getByLabel("Hiệu lực đến").nth(i).fill(until);
    await page.getByLabel("Chữ ký xác nhận số").nth(i).fill(`0x${"ab".repeat(65)}`);
    await page.locator(".ds-drop").filter({ hasText: "Báo cáo thẩm định" }).nth(i).locator('input[type="file"]').setInputFiles({
      name: `ap${i}.pdf`, mimeType: "application/pdf", buffer: Buffer.from(`ap-${stamp}-${i}`),
    });
  }
  await page.getByRole("button", { name: "Lưu và tiếp tục", exact: true }).click();

  // 6. SPV + supply
  await page.getByLabel("Tổng cung tối đa").fill(String(SUPPLY));
  await page.getByLabel("Tên Pháp nhân sở hữu tài sản (SPV)").fill(`SPV ${title}`);
  await page.getByLabel("Mã số doanh nghiệp").fill("0312345678");
  await page.getByLabel("Vốn điều lệ (đơn vị cơ sở mUSDC)").fill("1000000000");
  await page.getByLabel("Người đại diện").fill("Nguyen Van A");
  const spvFiles = page.locator(".ds-drop").filter({ hasText: /Điều lệ SPV|Hợp đồng chuyển nhượng|GCN mới đứng tên SPV/ });
  for (let i = 0; i < 3; i++) {
    await spvFiles.nth(i).locator('input[type="file"]').setInputFiles({
      name: `spv${i}.pdf`, mimeType: "application/pdf", buffer: Buffer.from(`spv-${stamp}-${i}`),
    });
  }
  await page.getByRole("button", { name: "Lưu và tiếp tục", exact: true }).click();

  // 7. offering terms (draft on dossier; NQ05 stays off)
  await page.getByLabel("Giá mỗi token").fill("50");
  await page.getByLabel("Mục tiêu tối thiểu (token)").fill(String(SUPPLY));
  await page.getByLabel("Mục tiêu tối đa (token)").fill(String(SUPPLY));
  await page.getByLabel("Hạn mức KYC bậc 1").fill(String(SUPPLY));
  await page.getByLabel("Hạn mức KYC bậc 2").fill(String(SUPPLY));
  const chainNow = await chainNowMs();
  await page.getByLabel("Thời điểm mở bán").fill(localInput(new Date(chainNow + 3 * 60_000)));
  await page.getByLabel("Thời điểm đóng bán").fill(localInput(new Date(chainNow + 14 * 86_400_000)));
  await page.getByRole("button", { name: "Lưu điều khoản", exact: true }).click();
  await expect(page.getByText("Đã lưu điều khoản")).toBeVisible();
  await expect(page.getByText("Tắt (mặc định)")).toBeVisible();

  // Submit from the summary panel (not a wizard step)
  await page.getByRole("button", { name: "Gửi duyệt", exact: true }).click();
  await expect(page.getByText("Đã nộp hồ sơ")).toBeVisible();

  await approveDossier(dossierId, SUPPLY * 50);
  await page.reload();

  // Tokenize + create offering from terms draft + schedule (state actions)
  await page.getByLabel("Mã token").fill(symbol);
  await page.getByRole("button", { name: "Tạo token", exact: true }).click();
  await expect(page.getByText(new RegExp(`Đã khởi tạo token tài sản`))).toBeVisible({ timeout: 90_000 });
  await page.getByRole("button", { name: "Lưu điều khoản", exact: true }).click();
  await expect(page.getByText("Đã lưu bản nháp điều khoản chào bán")).toBeVisible();
  await page.getByRole("button", { name: "Lên lịch mở bán", exact: true }).click();
  await expect(page.getByText("Đợt chào bán đã được thiết lập.").first()).toBeVisible({ timeout: 90_000 });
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

test("issuer wizard summary lists missing steps until photos and inspection are complete", async ({ browser }) => {
  const page = await newTrackedPage(browser);
  await loginLab(page, "Issuer Lab");
  await page.goto("/dashboard/dossiers/new");
  await page.getByLabel("Tên tài sản").fill(`Summary ${stamp}`);
  await page.getByLabel("Diện tích sử dụng").fill("40");
  await page.getByLabel("Địa chỉ").fill("1 Test");
  await page.getByRole("button", { name: "Tạo hồ sơ nháp", exact: true }).click();
  await page.waitForURL(/\/dashboard\/dossiers\/\d+/);
  await expect(page.getByRole("heading", { name: "Tóm tắt hồ sơ" })).toBeVisible();
  await expect(page.getByText("Thiếu").first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Gửi duyệt", exact: true })).toBeDisabled();
});

test("primary purchase: subscribe into escrow with OTP and wallet, issuer closes and allocates", async ({ browser }) => {
  const page = await investorPage(browser, investorKey);
  await loginWithPassword(page);
  await page.getByRole("button", { name: /Nhận tiền thử nghiệm/ }).click();
  await expect(page.getByText(/Đã nhận 10\.000 mUSDC/)).toBeVisible();

  await page.goto("/dashboard/offerings");
  await page.locator("tr").filter({ hasText: title }).getByRole("link", { name: "Xem và đăng ký" }).click();
  await page.getByLabel("Số token").fill(String(SUPPLY));
  await expect(page.getByText("1.000 mUSDC").first()).toBeVisible();
  await page.getByRole("button", { name: "Đăng ký và ký quỹ", exact: true }).click();
  await confirmOtp(page);
  await expect(page.getByText(new RegExp(`Đã ký quỹ đăng ký ${SUPPLY} token`))).toBeVisible({ timeout: 90_000 });
  await expect(page.getByText("Đang ký quỹ").first()).toBeVisible();

  const issuer = await newTrackedPage(browser);
  await loginLab(issuer, "Issuer Lab");
  await issuer.goto(offeringPath);
  await issuer.getByRole("button", { name: "Chốt đợt (đã đạt mục tiêu tối thiểu)", exact: true }).click();
  await expect(issuer.getByText("Đã chốt đợt chào bán")).toBeVisible({ timeout: 90_000 });
  await issuer.getByRole("button", { name: "Phân bổ token & chuyển tiền cho SPV", exact: true }).click();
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
    await buyer.getByRole("button", { name: /Nhận tiền thử nghiệm/ }).click();
    await expect(buyer.getByText(/Đã nhận 10\.000 mUSDC/)).toBeVisible();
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

test("secondary trading orderbook: compact asset view, EIP-712 limit order match, and signed cancel", async ({ browser }) => {
  test.setTimeout(360_000);
  const seller = await investorPage(browser, investorKey);
  await loginWithPassword(seller);

  // 1. Investor asset page replaces P1 placeholder with compact order book + "Đặt lệnh" CTA
  await seller.goto(`/dashboard/assets/${assetId}`, { timeout: 180_000 });
  await expect(seller.getByRole("heading", { name: "Thị trường thứ cấp" })).toBeVisible({ timeout: 60_000 });
  await expect(seller.getByText("chỗ giữ chỗ")).toHaveCount(0);
  await seller.getByRole("link", { name: "Đặt lệnh", exact: true }).click();
  await seller.waitForURL(new RegExp(`/dashboard/trading\\?asset=${assetId}`), { timeout: 180_000 });

  // 2. Trading screen has sidebar "Giao dịch" and two tabs
  await expect(seller.getByRole("link", { name: "Giao dịch" })).toBeVisible();
  await expect(seller.getByRole("tab", { name: "Sổ lệnh" })).toBeVisible();
  await expect(seller.getByRole("tab", { name: "Niêm yết ký gửi" })).toBeVisible();
  await expect(seller.getByText(/±20% so với định giá/)).toBeVisible({ timeout: 30_000 });

  // 3. Out-of-band warning + fee/tax preview + OrderSettlement approval + EIP-712 sell order
  await seller.getByRole("button", { name: "Bán", exact: true }).click();
  await seller.locator('input[name="amount"]').fill("1");
  await seller.locator('input[name="price"]').fill("75");
  await expect(seller.getByRole("alert").filter({ hasText: "nằm ngoài biên độ cho phép" })).toBeVisible();

  await seller.locator('input[name="price"]').fill("55");
  await expect(seller.getByText("Phí sàn (0,5%) dự kiến")).toBeVisible();
  await expect(seller.getByText("Thuế chuyển nhượng (0,1%) dự kiến")).toBeVisible();

  const approveSellerBtn = seller.getByRole("button", { name: new RegExp(`Cấp quyền ${symbol}`) });
  await expect(approveSellerBtn).toBeVisible({ timeout: 30_000 });
  await approveSellerBtn.click();
  await expect(seller.getByText(new RegExp(`Đã cấp quyền giao dịch ${symbol}`))).toBeVisible({
    timeout: 90_000,
  });
  await expect(approveSellerBtn).toBeHidden({ timeout: 30_000 });

  await seller.getByRole("button", { name: "Ký xác nhận và đặt lệnh", exact: true }).click();
  await expect(seller.getByText(/Đã đặt lệnh #\d+ lên sổ lệnh/)).toBeVisible({ timeout: 90_000 });
  const myOrdersSection = seller.locator("section").filter({ hasText: "Lệnh của tôi" });
  await expect(myOrdersSection.locator("tbody tr").filter({ hasText: "55" }).filter({ hasText: "Đang mở" }).first()).toBeVisible();

  // 4. Buyer B places matching EIP-712 buy order at 55 mUSDC -> on-chain DvP settlement
  const buyerB = new Wallet(INVESTOR_B_KEY).address;
  const before = await balance(buyerB);
  const buyer = await investorPage(browser, INVESTOR_B_KEY);
  await loginLab(buyer, "Investor B");
  await buyer.goto(`/dashboard/trading?asset=${assetId}`, { timeout: 120_000 });
  await expect(buyer.getByText(/±20% so với định giá/)).toBeVisible({ timeout: 30_000 });
  await buyer.getByRole("button", { name: "Mua", exact: true }).click();
  await buyer.locator('input[name="amount"]').fill("1");
  await buyer.locator('input[name="price"]').fill("55");

  const approveBuyerBtn = buyer.getByRole("button", { name: /Cấp quyền mUSDC/ });
  await expect(approveBuyerBtn).toBeVisible({ timeout: 30_000 });
  await approveBuyerBtn.click();
  await expect(buyer.getByText("Đã cấp quyền giao dịch mUSDC")).toBeVisible({ timeout: 90_000 });
  await expect(approveBuyerBtn).toBeHidden({ timeout: 30_000 });

  await buyer.getByRole("button", { name: "Ký xác nhận và đặt lệnh", exact: true }).click();
  await expect(buyer.getByText(/đã khớp thành công \d+ giao dịch/)).toBeVisible({ timeout: 90_000 });
  expect(await balance(buyerB)).toBe(before + BigInt(1) * TOKEN);

  // 5. Seller places another order at 58 mUSDC and cancels it with EIP-712 CancelOrder signature
  await seller.getByRole("button", { name: "Làm mới" }).click();
  await expect(myOrdersSection.locator("tbody tr").filter({ hasText: "55" }).filter({ hasText: "Khớp hết" }).first()).toBeVisible();
  await seller.locator('input[name="amount"]').fill("1");
  await seller.locator('input[name="price"]').fill("58");
  await expect(approveSellerBtn).toBeVisible({ timeout: 30_000 });
  await approveSellerBtn.click();
  await expect(seller.getByText(new RegExp(`Đã cấp quyền giao dịch ${symbol}`))).toBeVisible({
    timeout: 90_000,
  });
  await expect(approveSellerBtn).toBeHidden({ timeout: 30_000 });
  await seller.getByRole("button", { name: "Ký xác nhận và đặt lệnh", exact: true }).click();
  await expect(seller.getByText(/Đã đặt lệnh #\d+ lên sổ lệnh/)).toBeVisible({ timeout: 90_000 });

  const cancelTargetRow = myOrdersSection.locator("tbody tr").filter({ hasText: "58" }).filter({ hasText: "Đang mở" }).first();
  await cancelTargetRow.getByRole("button", { name: "Hủy", exact: true }).click();
  await expect(seller.getByText(/Đã hủy lệnh #\d+/)).toBeVisible({ timeout: 90_000 });
  await expect(myOrdersSection.locator("tbody tr").filter({ hasText: "58" }).filter({ hasText: "Đã hủy" }).first()).toBeVisible();
});
