import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const PAGES = ["", "record/", "4cp/", "backtest/", "uri/", "method/", "kit/"];

function watch(page: Page): string[] {
  const problems: string[] = [];
  page.on("pageerror", (e) => problems.push(e.message));
  page.on("console", (m) => {
    if (m.type() === "error") problems.push(m.text());
  });
  return problems;
}

for (const path of PAGES) {
  test(`${path || "forecast"} renders cleanly and is accessible`, async ({ page }) => {
    const problems = watch(page);
    await page.goto(path, { waitUntil: "networkidle" });
    await expect(page.locator("h1")).toBeVisible();
    // The kit shows a failed load on purpose.
    if (path !== "kit/") await expect(page.locator(".problem")).toHaveCount(0);
    expect(problems).toEqual([]);

    const spill = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(spill, "the page itself never scrolls sideways").toBe(0);

    const { violations } = await new AxeBuilder({ page }).analyze();
    const bad = violations.filter((v) => v.impact === "serious" || v.impact === "critical");
    expect(bad.map((v) => `${v.id}: ${v.nodes[0]?.target}`)).toEqual([]);
  });
}

test("the strip opens on the newest forecast and reads out values", async ({ page }) => {
  await page.goto("");
  const strip = page.locator(".strip-scroll");
  await expect(page.locator(".strip-tile svg").first()).toBeVisible();
  const atEnd = await strip.evaluate((s) => s.scrollLeft + s.clientWidth >= s.scrollWidth - 2);
  expect(atEnd).toBe(true);

  await strip.focus();
  await page.keyboard.press("End");
  const readout = page.locator(".readout");
  await expect(readout).toContainText("23:00 to 24:00");
  await expect(readout.locator(".forecast dd")).toHaveText(/^\d+\.\d$/);
  await page.keyboard.press("ArrowLeft");
  await expect(readout).toContainText("22:00 to 23:00");
  await page.keyboard.press("Escape");
  await expect(readout.locator(".forecast dd")).toHaveText("–");
});

test("a link can open the strip on any day in the record", async ({ page }) => {
  await page.goto("?at=2023-08-10");
  await expect(page.locator(".strip-tile svg text", { hasText: "Thu 10 Aug" })).toBeInViewport();
  await expect(page.locator(".strip-tile svg").first()).toContainText("Backtest");
});

test("the strip keeps only nearby weeks in the document", async ({ page }) => {
  await page.goto("");
  const strip = page.locator(".strip-scroll");
  for (const x of [200_000, 100_000, 50_000, 0]) {
    await strip.evaluate((s, left) => (s.scrollLeft = left), x);
    await page.waitForTimeout(150);
  }
  expect(await page.locator(".strip-tile").count()).toBeLessThan(12);
});

test("missing data is reported, not hidden", async ({ page }) => {
  await page.route("**/data/record.json", (route) => route.fulfill({ status: 404, body: "" }));
  await page.goto("record/");
  await expect(page.getByRole("alert")).toContainText("could not load its data");
});

test("the feed files are served and agree with each other", async ({ request }) => {
  const latest = await (await request.get("data/latest.json")).json();
  expect(latest.schema).toBe(1);
  for (const band of ["p2_5", "p10", "p50", "p90", "p97_5"]) expect(latest.forecast[band]).toHaveLength(latest.hours.length);
  expect(latest.hourEnding).toHaveLength(latest.hours.length);
  expect(typeof latest.fourcp.season).toBe("boolean");

  const sameDay = await request.get(`data/forecasts/${latest.day}.json`);
  expect(sameDay.ok()).toBe(true);
  expect(await sameDay.json()).toEqual(latest);

  const csv = (await (await request.get("data/record.csv")).text()).trim().split("\n");
  expect(csv[0]).toMatch(/^day,issued_at,late,forecast_peak_mw,/);
  expect(csv.at(-1)).toMatch(new RegExp(`^${latest.day},`));

  const season = await (await request.get("data/4cp.json")).json();
  expect(season.day).toBe(latest.day);
  expect(season.backtest.test.summers).toEqual([2022, 2023, 2024, 2025, 2026]);
});

test("in season the 4CP page leads with tomorrow's chance", async ({ page }) => {
  await page.route("**/data/4cp.json", async (route) => {
    const body = await (await route.fetch()).json();
    const today = {
      season: true, probability: 0.27, hourEnding: 17, forecastPeak: 84_100, monthMax: { mw: 83_200, day: "2027-07-12" },
      daysLeft: 16, late: false, reason: "Forecast peak 84.1 GW at hour ending 17, 0.9 GW above the month's highest published so far.",
    };
    await route.fulfill({
      json: {
        ...body, day: "2027-07-15", season: true, seasonYear: 2027, nextSeason: null, today, official: [],
        days: [{ day: "2027-07-14", probability: 0.12, hourEnding: 17, late: false }, { day: "2027-07-15", probability: 0.27, hourEnding: 17, late: false }],
      },
    });
  });
  await page.goto("4cp/");
  await expect(page.locator("#status")).toContainText("Thursday 15 July 2027");
  await expect(page.locator(".readout .forecast dd").first()).toHaveText("27%");
  await expect(page.getByRole("heading", { name: "This season, 2027" })).toBeVisible();
  await expect(page.locator(".problem")).toHaveCount(0);
});
