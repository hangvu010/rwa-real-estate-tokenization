// Usage: node shots.mjs <outdir> [filter]  (run from frontend/ so @playwright/test resolves)
import { chromium } from "@playwright/test";
const WEB = process.env.E2E_WEB_URL ?? "http://127.0.0.1:3121";
const API = process.env.E2E_API_URL ?? "http://127.0.0.1:8621";
const out = process.argv[2];
const filter = process.argv[3] ?? "";
const roles = {
  public: { who: null, pages: ["/", "/login", "/register"] },
  admin: { who: "Admin Lab", pages: ["/dashboard", "/dashboard/roles", "/dashboard/review", "/dashboard/offerings", "/dashboard/sync", "/dashboard/audit", "/dashboard/network", "/dashboard/dividends", "/dashboard/governance", "/dashboard/valuation", "/dashboard/notifications", "/dashboard/profile"] },
  compliance: { who: "Compliance Lab", pages: ["/dashboard", "/dashboard/review", "/dashboard/rules", "/dashboard/freeze", "/dashboard/forced", "/dashboard/aml", "/dashboard/audit", "/dashboard/sync", "/dashboard/dividends", "/dashboard/valuation", "/dashboard/notifications", "@dossier", "@offering"] },
  issuer: { who: "Issuer Lab", pages: ["/dashboard", "/dashboard/dossiers", "/dashboard/dossiers/new", "@dossier", "/dashboard/offerings", "@offering", "/dashboard/sale", "/dashboard/transfer", "/dashboard/dividends", "/dashboard/governance", "/dashboard/valuation", "@asset", "/dashboard/sync", "/dashboard/network"] },
  investor: { who: "Investor A", pages: ["/dashboard", "/dashboard/offerings", "@offering", "/dashboard/sale", "/dashboard/market", "/dashboard/transfer", "/dashboard/dividends", "/dashboard/governance", "/dashboard/valuation", "@asset", "/dashboard/notifications", "/dashboard/profile"] },
};
async function j(path, token) {
  const r = await fetch(API + path, { headers: token ? { authorization: `Bearer ${token}` } : {} });
  return r.json();
}
const tok = (await (await fetch(API + "/auth/login", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ username: "issuer", password: "lab" }) })).json()).access_token;
const dossiers = await j("/workflow/dossiers", tok);
const dossier = dossiers.find((d) => d.state === "operating" || d.state === "offering") ?? dossiers[0];
const offerings = await j("/offerings", tok);
const offering = offerings.find((o) => o.state === "open") ?? offerings[0];
const assets = await j("/assets", tok);
const asset = (Array.isArray(assets) ? assets : assets.items ?? []).slice(-1)[0];
const special = { "@dossier": dossier && `/dashboard/dossiers/${dossier.id}`, "@offering": offering && `/dashboard/offerings/${offering.id}`, "@asset": asset && `/dashboard/assets/${asset.id}` };
const browser = await chromium.launch();
for (const [role, cfg] of Object.entries(roles)) {
  if (filter && !role.startsWith(filter)) continue;
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  if (cfg.who) {
    await page.goto(WEB + "/login");
    await page.getByRole("button", { name: new RegExp(cfg.who) }).click();
    await page.waitForURL(/\/dashboard/);
  }
  for (const p0 of cfg.pages) {
    const p = special[p0] ?? p0;
    if (!p || p.startsWith("@")) continue;
    await page.goto(WEB + p);
    await page.waitForLoadState("networkidle").catch(() => {});
    await page.waitForTimeout(1200);
    const name = `${role}${p.replace(/\//g, "_")}`.replace(/_+$/, "") || role;
    await page.screenshot({ path: `${out}/${name}.png`, fullPage: true });
    console.log(name);
  }
  await ctx.close();
}
// narrow width checks for two key screens
const ctx = await browser.newContext({ viewport: { width: 390, height: 844 } });
const page = await ctx.newPage();
await page.goto(WEB + "/login");
await page.screenshot({ path: `${out}/mobile_login.png`, fullPage: true });
await browser.close();
