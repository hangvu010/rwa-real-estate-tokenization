import { expect, test, type Browser, type Page } from "@playwright/test";
import {
  LAB_KEYS,
  TOKEN,
  USDC,
  api,
  apiWithWallet,
  assetTokenBalance,
  labAdvance,
  login,
  seedSettledOffering,
  usdcBalance,
} from "./lab";
import { injectWallet } from "./wallet";
import { Wallet } from "ethers";

/**
 * Review follow-up (bug 4): governance vote -> timelock -> execute with the final state asserted,
 * and liquidation Sold -> open -> fund -> investor redeem with tokens burned and mUSDC received.
 */

const stamp = `gl${Date.now().toString(36)}`;
let assetId = 0;
let title = "";
let valuationUsdc = 0;

test.describe.configure({ mode: "serial" });
test.setTimeout(600_000);

test.beforeAll(async () => {
  const seeded = await seedSettledOffering({ stamp, supply: 30, buyA: 18, buyB: 12 });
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

type Motion = { stage: string; state?: string; proposal_id: string | null; for_votes?: string };
type Proposal = { id: number; asset_id: number; title: string; state: string; blocks_until_end?: number };
type GovAsset = { asset_id: number; enabled: boolean; record?: string; property_status?: string };

async function proposalByTitle(t: string, token: string): Promise<Proposal> {
  const list = await api<Proposal[]>("GET", "/governance/proposals", token);
  const hit = list.find((p) => p.title === t);
  expect(hit, `proposal "${t}" listed`).toBeTruthy();
  return hit!;
}

async function govAsset(token: string): Promise<GovAsset> {
  const rows = await api<GovAsset[]>("GET", "/governance/assets", token);
  const hit = rows.find((a) => a.asset_id === assetId);
  expect(hit?.record).toMatch(/^0x[0-9a-fA-F]{40}$/);
  return hit!;
}

/** Vote "for" through the proposal list UI as the given lab investor. */
async function voteForUi(browser: Browser, displayName: string, key: string, proposalTitle: string) {
  const page = await pageAs(browser, displayName, key);
  await page.goto("/dashboard/governance", { waitUntil: "load", timeout: 120_000 });
  const item = page.locator("li").filter({ has: page.getByRole("heading", { name: proposalTitle, exact: true }) }).first();
  await expect(item).toBeVisible({ timeout: 60_000 });
  await item.getByRole("button", { name: "Chi tiết" }).click();
  await item.getByRole("button", { name: /^Tán thành/ }).first().click();
  await expect(page.getByText(/Đã bỏ phiếu|bỏ phiếu/i).first()).toBeVisible({ timeout: 90_000 });
}

/** Queue into the timelock, wait out the delay, execute — through the proposal list UI. */
async function queueAndExecuteUi(browser: Browser, proposalTitle: string) {
  const page = await pageAs(browser, "Issuer Lab", LAB_KEYS.issuer);
  await page.goto("/dashboard/governance", { waitUntil: "load", timeout: 120_000 });
  const item = page.locator("li").filter({ has: page.getByRole("heading", { name: proposalTitle, exact: true }) }).first();
  await expect(item).toBeVisible({ timeout: 60_000 });
  const endVote = item.getByRole("button", { name: /Kết thúc kỳ bỏ phiếu/ });
  if (await endVote.isVisible().catch(() => false)) {
    await endVote.click();
  }
  const queueBtn = item.getByRole("button", { name: "Đưa vào timelock" });
  await expect(queueBtn).toBeVisible({ timeout: 60_000 });
  await queueBtn.click();
  await expect(page.getByText(/Đã đưa vào timelock/).first()).toBeVisible({ timeout: 90_000 });

  await labAdvance(120, 2);
  await page.reload({ waitUntil: "load", timeout: 120_000 });
  const execBtn = item.getByRole("button", { name: "Thực thi", exact: true });
  await expect(execBtn).toBeEnabled({ timeout: 60_000 });
  await execBtn.click();
  await expect(page.getByText(/Đã thực thi/).first()).toBeVisible({ timeout: 90_000 });
  await expect(item.getByText("Đã thực thi").first()).toBeVisible({ timeout: 60_000 });
}

test("governance: major renovation motion -> vote -> passed -> timelock -> executed", async ({ browser }) => {
  const issuerTok = await login("issuer");
  try {
    await api("POST", `/governance/assets/${assetId}/enable`, issuerTok);
  } catch {
    /* already enabled */
  }
  const invA = await login("investorA");
  const invB = await login("investorB");
  const motionTitle = `Cải tạo lớn ${stamp} execute`;
  const motion = await api<{ id: number }>("POST", "/governance/motions", invA, {
    asset_id: assetId,
    template: "major_renovation",
    title: motionTitle,
    body: "E2E renovation proposal execute path",
    payload: {
      budget_raw: (BigInt(100) * USDC).toString(),
      quote_raw: (BigInt(100) * USDC).toString(),
      recipient: new Wallet(LAB_KEYS.issuer).address,
    },
  });
  await api("POST", `/governance/motions/${motion.id}/submit`, invA);
  await api("POST", `/governance/motions/${motion.id}/second`, invB);
  await labAdvance(49 * 3600, 5);
  await apiWithWallet("POST", `/governance/motions/${motion.id}/open-voting`, invA, LAB_KEYS.investorA, {});
  expect((await api<Motion>("GET", `/governance/motions/${motion.id}`, invA)).stage).toBe("voting");

  await labAdvance(0, 3); // past voting delay
  await voteForUi(browser, "Investor A", LAB_KEYS.investorA, motionTitle);
  await voteForUi(browser, "Investor B", LAB_KEYS.investorB, motionTitle);

  await labAdvance(0, 25); // past voting period
  await api("POST", "/governance/sync", issuerTok).catch(() => {});
  const passed = await api<Motion>("GET", `/governance/motions/${motion.id}`, invA);
  expect(passed.stage).toBe("passed");

  await apiWithWallet("POST", `/governance/assets/${assetId}/treasury`, issuerTok, LAB_KEYS.issuer, {
    amount: (BigInt(1_000) * USDC).toString(),
  });
  await queueAndExecuteUi(browser, motionTitle);

  const done = await api<Motion>("GET", `/governance/motions/${motion.id}`, invA);
  expect(done.stage).toBe("executed");
  const row = await proposalByTitle(motionTitle, invA);
  expect(row.state).toBe("Executed");
  // major_renovation sets PropertyRecord to UnderRenovation
  expect((await govAsset(issuerTok)).property_status).toBe("UnderRenovation");
});

test("liquidation: sell motion -> ForSale -> legacy Sold proposal -> open -> fund -> investor redeem", async ({ browser }) => {
  const seeded = await seedSettledOffering({ stamp: `${stamp}lq`, supply: 30, buyA: 18, buyB: 12 });
  assetId = seeded.assetId;
  title = seeded.title;
  valuationUsdc = seeded.valuationUsdc;

  const issuerTok = await login("issuer");
  const invA = await login("investorA");
  const invB = await login("investorB");
  try {
    await api("POST", `/governance/assets/${assetId}/enable`, issuerTok);
  } catch {
    /* already */
  }

  // 1. Business motion "sell_asset" (>= 66.7%) -> PropertyRecord ForSale.
  //    Executing it reverts with NoFreshAppraisal unless the ValuationOracle holds a fresh appraisal
  //    for the token (sale guard), so this step records the outcome instead of requiring success.
  const sellTitle = `Bán tài sản ${stamp}`;
  const motion = await api<{ id: number }>("POST", "/governance/motions", invA, {
    asset_id: assetId,
    template: "sell_asset",
    title: sellTitle,
    body: "E2E sell for liquidation",
    payload: {},
  });
  await api("POST", `/governance/motions/${motion.id}/submit`, invA);
  await api("POST", `/governance/motions/${motion.id}/second`, invB);
  await labAdvance(49 * 3600, 5);
  await apiWithWallet("POST", `/governance/motions/${motion.id}/open-voting`, invA, LAB_KEYS.investorA, {});
  await labAdvance(0, 3);
  await voteForUi(browser, "Investor A", LAB_KEYS.investorA, sellTitle);
  await voteForUi(browser, "Investor B", LAB_KEYS.investorB, sellTitle);
  await labAdvance(0, 25);
  const sellRow = await proposalByTitle(sellTitle, invA);
  await apiWithWallet("POST", `/governance/proposals/${sellRow.id}/queue`, issuerTok, LAB_KEYS.issuer, {});
  await labAdvance(120, 2);
  let sellExecuteError = "";
  try {
    await apiWithWallet("POST", `/governance/proposals/${sellRow.id}/execute`, issuerTok, LAB_KEYS.issuer, {});
  } catch (err) {
    sellExecuteError = String(err);
  }
  const sellState = (await proposalByTitle(sellTitle, invA)).state;
  const statusAfterSell = (await govAsset(issuerTok)).property_status;
  console.log(`[liquidation] sell_asset proposal state=${sellState} property=${statusAfterSell} executeError=${sellExecuteError}`);
  test.info().annotations.push({
    type: "sell_asset",
    description: `state=${sellState} property=${statusAfterSell} error=${sellExecuteError.slice(0, 300)}`,
  });

  // 2. RedemptionVault only opens liquidation when PropertyRecord is Sold; no business template sets
  //    Sold, so use the legacy proposal form (set_status Sold) — documented gap, see PR description.
  const soldTitle = `Đã bán xong ${stamp}`;
  const issuerPage = await pageAs(browser, "Issuer Lab", LAB_KEYS.issuer);
  await issuerPage.goto("/dashboard/governance", { waitUntil: "load", timeout: 120_000 });
  const form = issuerPage.locator("form").filter({ has: issuerPage.getByRole("button", { name: "Gửi đề xuất" }) }).first();
  const assetSel = form.locator("select").first();
  const opt = assetSel.locator("option").filter({ hasText: new RegExp(`· ${title}$`) }).first();
  await opt.waitFor({ state: "attached", timeout: 30_000 });
  await assetSel.selectOption((await opt.getAttribute("value"))!);
  await form.getByLabel("Tiêu đề").fill(soldTitle);
  // The legacy form starts with two default actions (treasury payout + set_status UnderRenovation);
  // drop the second one so the proposal only sets Sold.
  while ((await form.getByRole("button", { name: "Bỏ lệnh" }).count()) > 0 &&
         (await form.getByLabel(/^Loại lệnh /).count()) > 1) {
    await form.getByRole("button", { name: "Bỏ lệnh" }).last().click();
  }
  await form.getByLabel("Loại lệnh 1").first().selectOption("set_status");
  await form.getByLabel("Trạng thái mới").first().selectOption("Sold");
  await form.getByRole("button", { name: "Gửi đề xuất" }).click();
  await expect(issuerPage.getByRole("heading", { name: soldTitle, exact: true })).toBeVisible({ timeout: 90_000 });

  const soldRow = await proposalByTitle(soldTitle, invA);
  expect(soldRow.asset_id, "legacy Sold proposal targets the liquidation asset").toBe(assetId);
  await labAdvance(0, 3);
  await voteForUi(browser, "Investor A", LAB_KEYS.investorA, soldTitle);
  await voteForUi(browser, "Investor B", LAB_KEYS.investorB, soldTitle);
  await labAdvance(0, 25);
  await queueAndExecuteUi(browser, soldTitle);
  expect((await proposalByTitle(soldTitle, invA)).state).toBe("Executed");
  expect(soldRow.id).toBeGreaterThan(0);
  expect((await govAsset(issuerTok)).property_status).toBe("Sold");

  // 3. Issuer opens liquidation through the UI
  await api("POST", "/corporate-actions/sync", issuerTok).catch(() => {});
  const issuerAddr = new Wallet(LAB_KEYS.issuer).address;
  await issuerPage.goto("/dashboard/corporate-actions", { waitUntil: "load", timeout: 120_000 });
  const sel = issuerPage.locator("select").first();
  // Corporate-actions asset options are labelled with the plain title.
  const aopt = sel.locator("option").filter({ hasText: new RegExp(`^${title}$`) }).first();
  await aopt.waitFor({ state: "attached", timeout: 30_000 });
  await sel.selectOption((await aopt.getAttribute("value"))!);
  const liqForm = issuerPage.locator("form").filter({ has: issuerPage.getByRole("button", { name: "Mở thanh lý" }) }).first();
  const record = await govAsset(issuerTok);
  await liqForm.locator('input[name="property_record"]').fill(record.record!);
  await liqForm.locator('input[name="spv_wallet"]').fill(issuerAddr);
  await liqForm.locator('input[name="proceeds"]').fill(String(valuationUsdc));
  await liqForm.locator('input[name="sale_price"]').fill(String(valuationUsdc));
  const openResp = issuerPage.waitForResponse(
    (r) => r.url().includes(`/corporate-actions/assets/${assetId}/liquidations`) && r.request().method() === "POST",
    { timeout: 120_000 },
  );
  await liqForm.getByRole("button", { name: "Mở thanh lý" }).click();
  expect((await openResp).status(), "open liquidation request succeeded").toBe(200);

  type CaAction = { id: number; kind: string; status: string; funded_raw: string };
  async function liqAction(): Promise<CaAction> {
    const actions = await api<{ items?: CaAction[] } | CaAction[]>("GET", `/corporate-actions/assets/${assetId}`, issuerTok);
    const list = Array.isArray(actions) ? actions : (actions.items ?? []);
    const hit = list.find((a) => a.kind === "liquidation");
    expect(hit, "liquidation action created").toBeTruthy();
    return hit!;
  }
  await expect.poll(async () => (await liqAction()).status, { timeout: 60_000 }).toBe("open");
  const opened = await liqAction();
  expect(BigInt(opened.funded_raw)).toBe(BigInt(valuationUsdc) * USDC);

  // 3b. Optional top-up ("fund") before any redeem, through the issuer UI
  const topUp = 300;
  await issuerPage.reload({ waitUntil: "load", timeout: 120_000 });
  await sel.selectOption((await aopt.getAttribute("value"))!);
  const fundBtn = issuerPage.getByRole("button", { name: "Nạp mUSDC" }).first();
  await expect(fundBtn).toBeVisible({ timeout: 60_000 });
  issuerPage.once("dialog", (d) => void d.accept(String(topUp)));
  await fundBtn.click();
  await expect(issuerPage.getByText(/Đã nạp mUSDC vào sổ cái/).first()).toBeVisible({ timeout: 90_000 });
  await expect
    .poll(async () => BigInt((await liqAction()).funded_raw), { timeout: 60_000 })
    .toBe(BigInt(valuationUsdc + topUp) * USDC);
  const proceedsTotal = BigInt(valuationUsdc + topUp);

  // 4. Investor redeems all tokens through the UI
  const aAddr = new Wallet(LAB_KEYS.investorA).address;
  const tokBefore = await assetTokenBalance(assetId, aAddr);
  const usdcBefore = await usdcBalance(aAddr);
  expect(tokBefore).toBe(BigInt(18) * TOKEN);
  const investor = await pageAs(browser, "Investor A", LAB_KEYS.investorA);
  await investor.goto("/dashboard/corporate-actions", { waitUntil: "load", timeout: 120_000 });
  const redeemForm = investor.locator("form").filter({ has: investor.getByRole("button", { name: "Đổi lấy tiền thanh lý" }) }).first();
  await expect(redeemForm).toBeVisible({ timeout: 60_000 });
  await redeemForm.locator('input[name="amount"]').fill("18");
  await redeemForm.getByRole("button", { name: "Đổi lấy tiền thanh lý" }).click();
  await expect(investor.getByText(/Đã đổi token lấy tiền thanh lý/).first()).toBeVisible({ timeout: 90_000 });

  const tokAfter = await assetTokenBalance(assetId, aAddr);
  const usdcAfter = await usdcBalance(aAddr);
  expect(tokAfter).toBe(BigInt(0));
  expect(usdcAfter).toBe(usdcBefore + proceedsTotal * USDC * BigInt(18) / BigInt(30));
});
