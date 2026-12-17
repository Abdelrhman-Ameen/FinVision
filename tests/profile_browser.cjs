"use strict";

const { chromium } = require("playwright-core");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");

const samples = "data/financial-examples/company-financials-2026-11-20";
const payroll = { A: ["2234400", "186200"], B: ["3767400", "313950"], C: ["5881200", "490100"] };

async function evidence(page, profile, selection) {
  const response = await page.request.post("http://127.0.0.1:8168/api/company/evidence", {
    data: { profile, ...selection },
  });
  assert.equal(response.status(), 200);
  assert.equal(response.headers()["cache-control"], "no-store");
  return response.json();
}

async function checkCompany(page, company) {
  await page.goto("http://127.0.0.1:8167/");
  await page.setInputFiles("#file", samples + "/Company_" + company + "_Financials.xlsx");
  await page.click("#preview-button");
  await page.waitForSelector("#review");
  await page.fill("#default-currency", "EGP");
  await page.selectOption("#default-scale", "1");
  await page.click("#apply-defaults");
  await page.check("#ppe-verified");
  await page.check("#reviewed");
  await page.click("#confirm-button");
  await page.waitForSelector("#results");

  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.click("#download-profile"),
  ]);
  const profile = JSON.parse(await fs.readFile(await download.path(), "utf8"));
  assert.equal(profile.company, "Company " + company);
  assert.equal(profile.sources[0].sheets.length, 8);
  assert.equal(profile.schedules.length, 4);
  const actual = profile.periods.find(row => row.basis === "actual");
  assert.equal(actual.research.tiers["2"].vector.length, 12);
  const annual = await evidence(page, profile, {
    question: "كانت الرواتب كام؟", period_end: "2025-12-31", currency: "EGP",
  });
  assert.equal(annual.items[0].amount, payroll[company][0]);
  assert.equal(annual.items[0].sources[0].cell, "B12");
  const monthly = await evidence(page, profile, {
    table_index: profile.schedules.findIndex(t => t.kind === "monthly_cash_flow"),
    row_index: 0, field: "payroll",
  });
  assert.equal(monthly.location.month, "2025-01-01");
  assert.equal(monthly.value, payroll[company][1]);
  await page.uncheck("#ppe-verified");
  assert(await page.isHidden("#results"));
  assert(!(await page.isChecked("#reviewed")));
  console.log("Verified upload, JSON, private evidence and review reset for Company " + company);
}

async function main() {
  const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || "chrome" });
  try {
    const page = await browser.newPage({ acceptDownloads: true });
    page.setDefaultTimeout(60000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    for (const company of Object.keys(payroll)) await checkCompany(page, company);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
