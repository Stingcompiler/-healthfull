/**
 * Batches on hold and the temperature log (FEATURES 8.17, 8.18; ADR 0037). A pharmacist holds a
 * batch in a few seconds; the dispense screen says why and offers the next one; the patients who
 * were given it are listed for those who may see patients; and another person releases it. A
 * reading outside a fridge's limits proposes what is kept there, and a person decides.
 * Items, batches and the freezer are this spec's own.
 */
import { expect, test, type Page } from "@playwright/test";

import {
  apiAs,
  disposeApiClients,
  expectNoHorizontalScroll,
  holdItem,
  setPrefs,
  snap,
  tr,
  type HoldItem,
} from "../../helpers";
import { choose, openDispense, pageAs, prescription, stamp, t } from "./kit";

const VIEWPORTS = [
  { width: 375, height: 812 },
  { width: 768, height: 1024 },
  { width: 1280, height: 900 },
];

/** The screen fits at every width of the responsive check; the screenshots are the review's. */
async function fits(page: Page, name: string): Promise<void> {
  for (const size of VIEWPORTS) {
    await page.setViewportSize(size);
    await expectNoHorizontalScroll(page);
    await snap(page, name);
  }
}

/** The same screen in the other language, after a reload. */
async function inArabic(page: Page): Promise<void> {
  await setPrefs(page, { theme: "light", lang: "ar" });
}

const LONG_NOTE =
  "The supplier called: this batch stood for two days in a truck without cooling before it reached Khartoum";

test.describe("@pharmacy batches on hold", () => {
  test.describe.configure({ mode: "serial", timeout: 150_000 });

  const mark = stamp();
  let made: HoldItem;
  let holdUrl = "";

  test.beforeAll(async () => {
    made = await holdItem(mark, "fridge");
  });
  test.afterAll(async () => {
    await disposeApiClients();
  });

  test("a held batch is not given: the screen says why and offers the next", async ({ browser }) => {
    const page = await pageAs(browser, "pharmacist");
    const first = await openDispense(page, await prescription(made.code, 2));
    await expect(first.getByText(made.near.no)).toBeVisible();
    await first.getByTestId("dispense-submit").click();
    await expect(first.getByTestId("dispense-done")).toBeVisible();

    // The second patient's prescription is open while the call about the batch comes in.
    const waiting = await openDispense(page, await prescription(made.code, 3));
    await expect(waiting.getByText(made.near.no)).toBeVisible();

    const other = await page.context().newPage();
    await other.goto(`/pharmacy/items/${String(made.itemId)}`);
    const row = other.getByRole("row").filter({ hasText: made.near.no }).first();
    await row.getByTestId("batch-hold").click();
    const dialog = other.getByTestId("hold-dialog");
    await expect(dialog).toContainText(made.near.no);
    await dialog.getByTestId("hold-submit").click();
    await expect(dialog.getByText(t("pharmacy:common.required")).first()).toBeVisible();
    await choose(dialog, t("pharmacy:holds.reason"), "Suspected counterfeit");
    await dialog.getByTestId("hold-note").fill(LONG_NOTE);
    await fits(other, "pharmacy-hold-dialog");
    await other.setViewportSize({ width: 1280, height: 900 });
    await dialog.getByTestId("hold-submit").click();
    await expect(other).toHaveURL(/\/pharmacy\/holds\/\d+$/);
    holdUrl = new URL(other.url()).pathname;
    await expect(other.getByTestId("hold-recipient")).toHaveCount(1);
    await expect(other.getByTestId("hold-details")).toContainText(t("pharmacy:holds.otherPersonTitle"));
    await expect(other.getByTestId("hold-release-open")).toHaveCount(0);
    await other.close();

    // The box in the pharmacist's hand is refused, and the next batch is offered with the reason.
    await waiting.getByTestId("dispense-submit").click();
    await expect(waiting.getByText(tr("en", "errors:BATCH_ON_HOLD"))).toBeVisible();
    await expect(waiting.getByTestId("held-note")).toContainText(LONG_NOTE);
    await expect(waiting.locator('[data-held="true"]')).toContainText(made.near.no);
    await fits(page, "pharmacy-dispense-held");
    await page.setViewportSize({ width: 1280, height: 900 });
    await waiting.getByTestId("dispense-submit").click();
    await expect(waiting.getByTestId("dispense-done")).toContainText(made.far.no);
    await page.context().close();
  });

  test("held stock is marked wherever it is counted", async ({ browser }) => {
    const page = await pageAs(browser, "pharmacist");
    await inArabic(page);
    await page.goto(`/pharmacy/items/${String(made.itemId)}`);
    await expect(page.getByTestId("held-note").first()).toBeVisible();
    await fits(page, "pharmacy-item-held");
    await page.goto("/pharmacy/items");
    await page.getByRole("searchbox").fill(made.code);
    await expect(page.getByTestId("held-units").first()).toBeVisible();
    await fits(page, "pharmacy-items-held");
    await page.goto("/pharmacy/sale");
    await page.getByTestId("sale-item-search").fill(made.code);
    await expect(page.getByTestId("held-units").first()).toBeVisible();
    await fits(page, "pharmacy-sale-held");
    await page.context().close();
  });

  test("another person releases the hold, with a reason", async ({ browser }) => {
    const page = await pageAs(browser, "manager");
    await page.goto("/");
    await expect(page.getByTestId("dashboard-alerts")).toContainText(t("dashboard:alerts.batches_on_hold"));
    await page.goto(holdUrl);
    await page.getByTestId("hold-release-open").click();
    const dialog = page.getByRole("dialog");
    await choose(dialog, tr("en", "common:reason.code"), "Checked");
    await dialog.getByLabel(tr("en", "common:reason.note")).fill("The cold chain papers were checked with the supplier");
    await fits(page, "pharmacy-hold-release");
    await page.setViewportSize({ width: 1280, height: 900 });
    await dialog.getByRole("button", { name: t("pharmacy:holds.release") }).click();
    await expect(page.getByTestId("hold-release")).toContainText("The cold chain papers");
    // The list of patients stays: they were given it all the same.
    await expect(page.getByTestId("hold-recipient")).toHaveCount(1);
    await page.context().close();
  });

  test("the patients are listed only for those who may see them", async () => {
    const id = holdUrl.split("/").at(-1) ?? "";
    for (const who of ["cashier", "doctor", "reception"] as const) {
      const client = await apiAs(who);
      await expect(client.get(`/api/pharmacy/holds/${id}/recipients`), who).rejects.toMatchObject({ status: 403 });
    }
  });
});

test.describe("@pharmacy temperature log", () => {
  test.describe.configure({ mode: "serial", timeout: 150_000 });

  const mark = stamp();
  const place = `Freezer of the back store ${mark}`;
  let made: HoldItem;

  test.beforeAll(async () => {
    made = await holdItem(mark, "frozen");
  });
  test.afterAll(async () => {
    await disposeApiClients();
  });

  test("a reading outside the limits proposes a hold and a person decides", async ({ browser }) => {
    const page = await pageAs(browser, "pharmacist");
    await page.goto("/pharmacy/temperature");
    await page.getByTestId("point-new").click();
    const dialog = page.getByTestId("point-dialog");
    await dialog.getByTestId("point-name-en").fill(place);
    await dialog.getByTestId("point-name-ar").fill(`مجمّد المخزن الخلفي ${mark}`);
    await choose(dialog, t("pharmacy:temperature.point.storage"), t("pharmacy:storage.frozen"));
    await dialog.getByTestId("point-min").fill("-25");
    await dialog.getByTestId("point-max").fill("cold");
    await dialog.getByTestId("point-submit").click();
    await expect(dialog.getByText(t("pharmacy:temperature.valueInvalid"))).toBeVisible();
    await dialog.getByTestId("point-max").fill("-15");
    await choose(dialog, t("pharmacy:temperature.point.every"), "12");
    await fits(page, "pharmacy-temperature-place");
    await page.setViewportSize({ width: 1280, height: 900 });
    await dialog.getByTestId("point-submit").click();
    await expect(dialog).toBeHidden();

    const row = page.getByTestId("temperature-point").filter({ hasText: mark });
    await row.getByTestId("reading-new").click();
    const reading = page.getByTestId("reading-dialog");
    await reading.getByTestId("reading-value").fill("−٣٫٥");
    await fits(page, "pharmacy-temperature-reading");
    await page.setViewportSize({ width: 1280, height: 900 });
    await reading.getByTestId("reading-submit").click();
    await expect(reading.getByText(t("pharmacy:temperature.decisionIsYours"))).toBeVisible();
    await reading.getByTestId("reading-review").click();
    await expect(page).toHaveURL(/\/pharmacy\/temperature\/\d+$/);

    await page.getByTestId("review-open").click();
    const review = page.getByTestId("review-dialog");
    const kept = review.getByTestId("review-batch").filter({ hasText: mark });
    await expect(kept).toHaveCount(2);
    // One batch had been moved out of the freezer in time: the reason is asked for.
    await kept.filter({ hasText: made.far.no }).getByRole("checkbox").click();
    await review.getByTestId("review-submit").click();
    await expect(review.getByText(t("pharmacy:common.required"))).toBeVisible();
    await review.getByTestId("review-note").fill("The later batch was in the main store's freezer that night");
    await fits(page, "pharmacy-temperature-review");
    await page.setViewportSize({ width: 1280, height: 900 });
    await review.getByTestId("review-submit").click();
    await expect(review).toBeHidden();
    await expect(page.getByTestId("log-review")).toBeVisible();
    await expect(page.getByTestId("review-open")).toHaveCount(0);

    // A wrong reading is corrected by a new one; the first stays in the log.
    await page.getByTestId("reading-correct").click();
    await reading.getByTestId("reading-value").fill("-18.5");
    await reading.getByTestId("reading-note").fill("Read from the wrong thermometer");
    await reading.getByTestId("reading-submit").click();
    await expect(reading).toBeHidden();
    await expect(page.getByTestId("log-reading")).toHaveCount(2);
    await expect(page.getByTestId("log-reading").filter({ hasText: "-3.5" })).toContainText(
      t("pharmacy:temperature.corrected"),
    );
    await inArabic(page);
    await expect(page.getByTestId("log-reading").first()).toBeVisible();
    await fits(page, "pharmacy-temperature-log");

    await page.goto("/pharmacy/holds");
    await expect(page.getByText(made.near.no)).toBeVisible();
    await expect(page.getByText(made.far.no)).toHaveCount(0);
    await fits(page, "pharmacy-holds-list");
    await page.context().close();
  });
});
