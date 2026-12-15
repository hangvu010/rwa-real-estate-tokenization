/**
 * P3-06: operations ledger → period report (Issuer+Auditor sign) → Merkle → claim;
 * governance major_renovation motion → second → discussion (+ lab advance).
 */
import { expect, test, type Browser, type Page } from "@playwright/test";
import {
  LAB_KEYS,
  USDC,
  api,
  labAdvance,
  login,
  seedSettledOffering,
} from "./lab";
import { injectWallet } from "./wallet";
import { Wallet, keccak256, toUtf8Bytes } from "ethers";

const stamp = `og${Date.now().toString(36)}`;
let assetId = 0;
let title = "";
let period = "";

test.describe.configure({ mode: "serial" });
test.setTimeout(420_000);

test.beforeAll(async () => {
  const seeded = await seedSettledOffering({ stamp, supply: 30, buyA: 18, buyB: 12 });
  assetId = seeded.assetId;
  title = seeded.title;
  const d = new Date();
  period = `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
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

test("operations: record income/expense, create period report, Issuer+Auditor sign, Merkle distribute, investor claims", async ({
  browser,
}) => {
  const pm = await login("property_manager");
  const docHash = keccak256(toUtf8Bytes(`ledger-${stamp}`)).slice(2);
  await api("POST", `/operations/assets/${assetId}/ledger`, pm, {
    period,
    kind: "income",
    category: "rent",
    amount_raw: (BigInt(5_000) * USDC).toString(),
    doc_sha256: docHash,
    note: "E2E rent",
  });
  await api("POST", `/operations/assets/${assetId}/ledger`, pm, {
    period,
    kind: "expense",
    category: "maintenance",
    amount_raw: (BigInt(500) * USDC).toString(),
    doc_sha256: keccak256(toUtf8Bytes(`exp-${stamp}`)).slice(2),
    note: "E2E maintenance",
  });

  const issuerPage = await pageAs(browser, "Issuer Lab", LAB_KEYS.issuer);
  await issuerPage.goto("/dashboard/operations");
  const assetSelect = issuerPage.locator("select").first();
  const opt = assetSelect.locator("option").filter({ hasText: title }).first();
  await opt.waitFor({ state: "attached", timeout: 30_000 });
  const val = await opt.getAttribute("value");
  if (val) await assetSelect.selectOption(val);
  await issuerPage.getByRole("tab", { name: /Sổ cái/ }).click();
  await expect(issuerPage.getByText(/thu|chi|rent|maintenance/i).first()).toBeVisible({ timeout: 30_000 });

  await issuerPage.goto("/dashboard/dividends");
  const divSelect = issuerPage.locator("select").first();
  const divOpt = divSelect.locator("option").filter({ hasText: title }).first();
  await divOpt.waitFor({ state: "attached", timeout: 30_000 });
  const divVal = await divOpt.getAttribute("value");
  if (divVal) await divSelect.selectOption(divVal);
  await issuerPage.locator('input[placeholder="2026-03"]').fill(period).catch(async () => {
    await issuerPage.getByLabel(/Kỳ/).fill(period);
  });
  await issuerPage.getByRole("button", { name: "Tạo báo cáo kỳ" }).click();
  await expect(issuerPage.getByText(period).first()).toBeVisible({ timeout: 60_000 });

  // Sign as issuer (wallet injected)
  const signBtn = issuerPage.getByRole("button", { name: "Ký báo cáo" }).first();
  await expect(signBtn).toBeVisible({ timeout: 30_000 });
  await signBtn.click();
  await expect(issuerPage.getByText("Issuer đã ký").first()).toBeVisible({ timeout: 90_000 });

  const auditorPage = await pageAs(browser, "Kiểm toán Lab", LAB_KEYS.auditor);
  await auditorPage.goto("/dashboard/dividends");
  const audSelect = auditorPage.locator("select").first();
  const audOpt = audSelect.locator("option").filter({ hasText: title }).first();
  await audOpt.waitFor({ state: "attached", timeout: 30_000 });
  const audVal = await audOpt.getAttribute("value");
  if (audVal) await audSelect.selectOption(audVal);
  const auditorSign = auditorPage.getByRole("button", { name: "Ký báo cáo" }).first();
  await expect(auditorSign).toBeVisible({ timeout: 60_000 });
  await auditorSign.click();
  await expect(auditorPage.getByText("Kiểm toán đã ký").first()).toBeVisible({ timeout: 90_000 });

  // Ensure issuer has enough mUSDC before distributing from approved report
  await api("POST", "/usdc/faucet", await login("issuer"), { amount: (BigInt(20_000) * USDC).toString() });

  // Issuer distributes from approved report
  await issuerPage.reload({ waitUntil: "load", timeout: 120_000 });
  const divSelect2 = issuerPage.locator("select").first();
  const divOpt2 = divSelect2.locator("option").filter({ hasText: title }).first();
  await divOpt2.waitFor({ state: "attached", timeout: 30_000 });
  const divVal2 = await divOpt2.getAttribute("value");
  if (divVal2) await divSelect2.selectOption(divVal2);
  const distBtn = issuerPage.getByRole("button", { name: /Tạo phân phối từ báo cáo|Phân phối từ báo cáo/ }).first();
  await expect(distBtn).toBeVisible({ timeout: 30_000 });
  await distBtn.click();
  await expect(issuerPage.getByText(/Đã nạp .* NĐT|vào DividendDistributor/i).first()).toBeVisible({
    timeout: 120_000,
  });

  const investor = await pageAs(browser, "Investor A", LAB_KEYS.investorA);
  await investor.goto("/dashboard/dividends");
  const claimRow = investor.locator("tr").filter({ hasText: new RegExp(`${period}|E2E`) }).first();
  const claimBtn = claimRow.getByRole("button", { name: /Nhận cổ tức|Nhận/ }).first();
  await expect(claimBtn).toBeVisible({ timeout: 30_000 });
  await claimBtn.click();
  await expect(investor.getByText(/Đã nhận .* về ví|Đã nhận/i).first()).toBeVisible({ timeout: 90_000 });
});

test("governance: major renovation motion → submit → second → discussion comment → lab advance", async ({
  browser,
}) => {
  const issuerTok = await login("issuer");
  // Enable governance for the asset (issuer)
  try {
    await api("POST", `/governance/assets/${assetId}/enable`, issuerTok);
  } catch {
    /* already enabled */
  }

  const author = await pageAs(browser, "Investor A", LAB_KEYS.investorA);
  await author.goto("/dashboard/governance/new", { waitUntil: "domcontentloaded", timeout: 120_000 });
  // Step 1: pick template
  const tplBtn = author.getByRole("button", { name: /Cải tạo lớn/i }).first();
  await expect(tplBtn).toBeVisible({ timeout: 60_000 });
  await tplBtn.click();
  await author.getByRole("button", { name: /^Tiếp$/ }).click();

  // Step 2: asset, title, body, renovation fields
  const assetSel = author.locator("select").first();
  const assetOpt = assetSel.locator("option").filter({ hasText: title }).first();
  await assetOpt.waitFor({ state: "attached", timeout: 30_000 });
  const assetVal = await assetOpt.getAttribute("value");
  expect(assetVal).toBeTruthy();
  await assetSel.selectOption(assetVal!);
  await author.getByLabel(/Tiêu đề/i).fill(`Cải tạo lớn ${stamp}`);
  await author.getByLabel(/Mô tả/i).fill("E2E renovation proposal");
  await author.getByLabel(/Ngân sách/i).fill("1000");
  await author.getByLabel(/Báo giá/i).fill("1000");
  await author.getByLabel(/Ví nhận chi từ quỹ/i).fill(new Wallet(LAB_KEYS.issuer).address);
  await author.getByRole("button", { name: /^Tiếp$/ }).click();

  // Step 3: create + submit
  const submitBtn = author.getByRole("button", { name: /Tạo & nộp đề xuất/i });
  await expect(submitBtn).toBeVisible({ timeout: 30_000 });
  await submitBtn.click();
  await author.waitForURL(/\/dashboard\/governance\/motions\/\d+/, { timeout: 60_000 });
  const urlMatch = author.url().match(/motions\/(\d+)/);
  expect(urlMatch).toBeTruthy();
  const motionId = Number(urlMatch![1]);

  const invA = await login("investorA");

  // Second by investor B via UI
  const invBPage = await pageAs(browser, "Investor B", LAB_KEYS.investorB);
  await invBPage.goto(`/dashboard/governance/motions/${motionId}`, { waitUntil: "domcontentloaded", timeout: 120_000 });
  const secondBtn = invBPage.getByRole("button", { name: /^Ủng hộ$/ });
  await expect(secondBtn).toBeVisible({ timeout: 60_000 });
  await secondBtn.click();
  await expect(invBPage.getByText(/Đã ủng hộ đề xuất/i).first()).toBeVisible({ timeout: 60_000 });

  const afterSecond = await api<{ stage: string }>("GET", `/governance/motions/${motionId}`, invA);
  expect(afterSecond.stage).toBe("discussion");

  const page = await pageAs(browser, "Investor A", LAB_KEYS.investorA);
  await page.goto(`/dashboard/governance/motions/${motionId}`, { waitUntil: "domcontentloaded", timeout: 120_000 });
  await page.getByPlaceholder(/Viết bình luận/i).fill(`E2E discussion comment ${stamp}`);
  await page.getByRole("button", { name: /^Gửi$/ }).click();
  await expect(page.getByText(`E2E discussion comment ${stamp}`)).toBeVisible({ timeout: 30_000 });

  // Lab time travel (Anvil) unlocks 48h discussion gate -> open-voting succeeds directly in UI
  await labAdvance(49 * 3600, 5);
  await page.reload({ waitUntil: "load", timeout: 120_000 });
  const openBtn = page.getByRole("button", { name: /^Mở bỏ phiếu$/ });
  await expect(openBtn).toBeVisible({ timeout: 30_000 });
  await openBtn.click();
  await expect(page.getByText(/Đã mở bỏ phiếu on-chain/i).first()).toBeVisible({ timeout: 90_000 });
  const afterOpen = await api<{ stage: string; proposal_id: string | null }>(
    "GET",
    `/governance/motions/${motionId}`,
    invA,
  );
  expect(afterOpen.stage).toBe("voting");
  expect(afterOpen.proposal_id).not.toMatch(/^motion:/);
});
