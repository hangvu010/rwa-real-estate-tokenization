/**
 * P3-06: primary OfferingEscrow path (dossier → approve → tokenize → schedule → subscribe → settle)
 * exercised via lab helpers + UI verification that the investor received tokens.
 */
import { expect, test, type Page } from "@playwright/test";
import { Wallet } from "ethers";
import { LAB_KEYS, TOKEN, assetTokenBalance, seedSettledOffering } from "./lab";
import { injectWallet } from "./wallet";

const stamp = `pr${Date.now().toString(36)}`;

test.setTimeout(360_000);

test("primary flow: dossier approve tokenize schedule subscribe settle — investor holds tokens on UI", async ({
  browser,
}) => {
  const seeded = await seedSettledOffering({
    stamp,
    supply: 20,
    buyA: 12,
    buyB: 8,
  });

  const balA = await assetTokenBalance(seeded.assetId, new Wallet(LAB_KEYS.investorA).address);
  const balB = await assetTokenBalance(seeded.assetId, new Wallet(LAB_KEYS.investorB).address);
  expect(balA).toBe(BigInt(12) * TOKEN);
  expect(balB).toBe(BigInt(8) * TOKEN);

  const ctx = await browser.newContext();
  const page: Page = await ctx.newPage();
  try {
    await injectWallet(page, LAB_KEYS.investorA);
    await page.goto("/login", { waitUntil: "domcontentloaded", timeout: 90_000 });
    await page.getByRole("button", { name: /Investor A/ }).click();
    await page.waitForURL(/\/dashboard/, { waitUntil: "domcontentloaded", timeout: 90_000 });
    await page.goto(`/dashboard/assets/${seeded.assetId}`, { waitUntil: "domcontentloaded", timeout: 120_000 });
    await expect(page.getByText(seeded.title).first()).toBeVisible({ timeout: 60_000 });
    await expect(page.getByText(seeded.symbol).first()).toBeVisible();
    // Balance shown with tabular numbers / token amount
    await expect(page.getByText(/12/).first()).toBeVisible();
  } finally {
    await ctx.close().catch(() => {});
  }
});
