/**
 * Cost against selling price (FEATURES 8.15, 5.16, 12.15; ADR 0032): goods that cost more than
 * they sell for are received and sold as usual, with a warning; the manager reviews the
 * suggested price and applies it as one new version; the gross margin report shows the loss and
 * says what it leaves out; and nobody without the codes gets a cost.
 * The cash list only gains an item of this spec, and the policy is put back at the end.
 */
import { expect, test, type Page } from "@playwright/test";

import {
  apiAs,
  disposeApiClients,
  expectNoHorizontalScroll,
  seededCatalog,
  setPrefs,
  snap,
  tr,
} from "../../helpers";
import {
  dayFromNow,
  openDispense,
  pageAs,
  prescription,
  stamp,
  t,
} from "./kit";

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

interface Version {
  id: number;
  started_at_once: boolean;
  start_reason: string;
}
interface PriceList {
  id: number;
  current_version_id: number;
  versions: Version[];
}
type Policy = Record<string, unknown>;

test.describe("@pharmacy cost and price", () => {
  test.describe.configure({ mode: "serial", timeout: 150_000 });

  const mark = stamp();
  const code = `E2E-GM-${mark}`;
  const name = `Cefixime ${mark}`;
  const m = (key: string, vars: Record<string, string> = {}) =>
    t(`pharmacy:margins.${key}`, vars);
  let cash = 0;
  let itemId = 0;
  let receipt = { id: 0, number: "" };
  let policy: Policy | null = null;

  test.beforeAll(async () => {
    const boss = await apiAs("admin");
    const pharmacist = await apiAs("pharmacist");
    const seeded = await seededCatalog();
    cash = seeded.price_lists.CASH ?? 0;
    const service = await boss.post<{ id: number }>("/api/catalog/services", {
      code,
      name_en: name,
      name_ar: `سيفيكسيم ${mark}`,
      kind: "drug",
    });
    itemId = (
      await boss.post<{ id: number }>("/api/pharmacy/items", {
        service_id: service.id,
        generic_name: name,
        generic_name_ar: `سيفيكسيم ${mark}`,
        base_unit_code: "tablet",
        base_unit_name_ar: "قرص",
        base_unit_name_en: "tablet",
      })
    ).id;
    const before = await boss.get<PriceList>(
      `/api/catalog/price-lists/${String(cash)}`,
    );
    await boss.post(
      `/api/catalog/price-lists/${String(cash)}/reviewed-prices`,
      {
        items: [{ service_id: service.id, unit_price: "100" }],
        seen_version_id: before.current_version_id,
        start_now: true,
        reason: "New item",
      },
    );
    policy = await boss.get<Policy>("/api/core/policy");
    await boss.put("/api/core/policy", {
      ...policy,
      target_markup_percent: "30",
      suggested_price_step: "50",
    });
    const [supplier] = await pharmacist.get<{ id: number }[]>(
      "/api/pharmacy/suppliers",
    );
    receipt = await pharmacist.post("/api/pharmacy/receipts", {
      supplier_id: supplier?.id,
      store_id: seeded.stores.PHA,
      supplier_invoice_no: `GM-${mark}`,
      lines: [
        {
          item_id: itemId,
          batch_no: `GM-${mark}`,
          expiry_date: dayFromNow(500),
          quantity: 40,
          unit_cost: "120.25",
        },
      ],
    });
  });

  test.afterAll(async () => {
    if (policy) await (await apiAs("admin")).put("/api/core/policy", policy);
    await disposeApiClients();
  });

  test("goods that cost more than they sell for are received, with a warning", async ({
    browser,
  }) => {
    const page = await pageAs(browser, "pharmacist");
    await page.goto("/pharmacy/receipts");
    await page
      .getByRole("button", {
        name: t("pharmacy:receipts.open", { number: receipt.number }),
      })
      .click();
    const detail = page.getByTestId("receipt-detail");
    const warning = detail.getByTestId("receipt-price-warnings");
    await expect(warning).toContainText(name);
    await expect(warning).toContainText("120.25");
    await expect(warning).toContainText("100.00");
    await expect(warning).toContainText(m("receiptText"));
    await fits(page, "pharmacy-receipt-below-cost");

    await detail.getByTestId("receipt-post").click();
    const confirm = page.getByRole("alertdialog");
    await expect(confirm.getByTestId("receipt-price-warnings")).toContainText(
      name,
    );
    await fits(page, "pharmacy-receipt-post-below-cost");
    await confirm
      .getByRole("button", { name: t("pharmacy:receipts.post") })
      .click();
    await expect(detail.locator('[data-status="posted"]')).toBeVisible();
    await expect(warning).toBeVisible(); // still to be dealt with

    // The pharmacist sees the margin but does not set prices.
    await page.goto("/pharmacy/margins");
    await page.getByRole("searchbox").fill(code);
    await expect(page.getByText(name)).toBeVisible();
    await expect(
      page
        .getByText(m("belowCostOn", { lists: "Cash" }), { exact: false })
        .first(),
    ).toBeVisible();
    await expect(page.getByTestId(`margin-price-${code}`)).toHaveCount(0);
    await page.context().close();
  });

  test("a price below cost never stops the sale", async ({ browser }) => {
    const visit = await prescription(code, 2);
    const page = await pageAs(browser, "pharmacist");
    const dialog = await openDispense(page, visit);
    await dialog.getByTestId("dispense-submit").click();
    await expect(dialog.getByTestId("dispense-done")).toBeVisible();
    await page.context().close();
  });

  test("the manager reviews the suggested price and applies it now", async ({
    browser,
  }) => {
    const page = await pageAs(browser, "manager");
    await page.goto("/");
    const alert = page.getByTestId("dashboard-alerts");
    await expect(alert).toContainText(t("dashboard:alerts.prices_below_cost"));
    await page.getByTestId("notifications-bell").click();
    await expect(page.getByTestId("notifications-list")).toContainText(
      receipt.number,
    );

    await page.goto("/pharmacy/margins?status=below_cost");
    await page.getByRole("searchbox").fill(code);
    await expect(page.getByText(name)).toBeVisible();
    // 120.25 + 30% = 156.33, rounded up to the next 50.
    const suggest = page.getByTestId(`margin-suggest-${code}`);
    await expect(suggest).toContainText("200.00");
    await fits(page, "pharmacy-margins");
    await suggest.click();
    const price = page.getByTestId(`margin-price-${code}`);
    await expect(price).toHaveValue("200.00");
    await price.fill("250.255");
    await expect(page.getByTestId("margin-review")).toBeDisabled();
    await price.fill("250");
    await page.getByTestId("margin-review").click();

    const dialog = page.getByRole("dialog");
    await expect(dialog.getByTestId("margin-review-list")).toContainText(
      "250.00",
    );
    const applyNow = dialog.getByRole("button", {
      name: t("admin:prices.applyBulkNow"),
    });
    await applyNow.click();
    await expect(
      dialog.getByText(tr("en", "validation.required")),
    ).toBeVisible();
    await dialog
      .getByLabel(t("admin:prices.nowReason"))
      .fill("Supplier raised the price");
    await fits(page, "pharmacy-margins-review");
    await applyNow.click();
    await expect(dialog).toBeHidden();
    await expect(page.getByTestId("margin-drafts")).toHaveCount(0);
    await expect(page.getByText(m("empty"))).toBeVisible(); // no longer below cost

    const boss = await apiAs("admin");
    const list = await boss.get<PriceList>(
      `/api/catalog/price-lists/${String(cash)}`,
    );
    const current = list.versions.find((v) => v.id === list.current_version_id);
    expect(current).toMatchObject({
      started_at_once: true,
      start_reason: "Supplier raised the price",
    });

    await page.goto(`/pharmacy/items/${String(itemId)}`);
    const margin = page.getByTestId("item-margin");
    await expect(margin.locator('[data-status="ok"]').first()).toBeVisible();
    await expect(margin).toContainText("120.25");
    await setPrefs(page, { theme: "light", lang: "ar" });
    await page.reload();
    await expect(page.getByTestId("item-margin")).toContainText(
      tr("ar", "pharmacy:margins.status.ok"),
    );
    await fits(page, "pharmacy-item-margin");
    await page.goto("/pharmacy/margins");
    await page.getByRole("searchbox").fill(code);
    await expect(page.getByText(`سيفيكسيم ${mark}`)).toBeVisible();
    await fits(page, "pharmacy-margins");
    await page.context().close();
  });

  test("the gross margin report shows the loss and what it leaves out", async ({
    browser,
  }) => {
    const page = await pageAs(browser, "manager");
    await page.goto("/reports/gross_margin");
    await expect(page.getByTestId("report-notes")).toContainText(/salaries/i);
    const row = page
      .getByTestId("section-items")
      .getByRole("row")
      .filter({ hasText: name });
    await expect(row).toContainText("200.00"); // two at 100, as invoiced
    await expect(row).toContainText("240.50");
    await expect(row).toContainText("-40.50");
    await fits(page, "report-gross-margin");
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.getByTestId("report-print").click();
    await expect(
      page.getByTestId("report-print-document").getByTestId("report-notes"),
    ).toBeVisible();
    await page.context().close();
  });

  test("the admin sets the target, and an empty one means none", async ({
    browser,
  }) => {
    const page = await pageAs(browser, "admin");
    await page.goto("/administration/policies");
    const target = page.getByLabel(t("admin:policies.targetMarkup"));
    await expect(target).toHaveValue("30.00");
    await target.fill("2000");
    await page.getByRole("button", { name: t("admin:common.save") }).click();
    await expect(
      page.getByText(t("admin:policies.range", { min: "1", max: "1000" })),
    ).toBeVisible();
    await fits(page, "admin-policies-target");
    await target.fill("");
    await page.getByRole("button", { name: t("admin:common.save") }).click();
    await expect(page.getByText(t("admin:policies.saved"))).toBeVisible();
    await page.goto("/pharmacy/margins");
    await expect(page.getByText(m("noTargetTitle"))).toBeVisible();
    await page.context().close();
  });

  test("the cost stays with those who may see it", async () => {
    for (const who of ["cashier", "doctor", "reception"] as const) {
      const client = await apiAs(who);
      for (const path of [
        "/api/pharmacy/margins",
        `/api/pharmacy/items/${String(itemId)}/margin`,
        `/api/pharmacy/receipts/${String(receipt.id)}/price-warnings`,
        "/api/reports/gross_margin",
      ]) {
        await expect(client.get(path), `${who} ${path}`).rejects.toMatchObject({
          status: 403,
        });
      }
    }
  });
});
