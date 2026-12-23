/**
 * Prices that change now (ADR 0031, invariant 6): single prices are prepared in a version and
 * started at once with a reason; a draft whose total moved is not approved until the cashier
 * saw the new total; and a percentage or an imported sheet can take effect at once too.
 * The cash list only gains a service of this spec, so other specs keep their prices.
 */
import { expect, test, type Page } from "@playwright/test";

import {
  apiAs,
  createPatient,
  createVisit,
  disposeApiClients,
  expectNoHorizontalScroll,
  orderLines,
  seededCatalog,
  setPrefs,
  snap,
  tr,
} from "../../helpers";
import { openVisit, pageAs, sdg, t } from "../cashier/kit";
import { importSheet } from "../ops/kit";

const VIEWPORTS = [
  { width: 375, height: 812 },
  { width: 768, height: 1024 },
  { width: 1280, height: 900 },
];

interface Version {
  id: number;
  effective_from: string;
  started_at_once: boolean;
  start_reason: string;
}
interface PriceList {
  id: number;
  current_version_id: number | null;
  versions: Version[];
}

/** Some later day at the center, never the 1st: the seeded CASH list has a version there. */
function laterDay(): string {
  const days = [12, 13].map((n) => new Date(Date.now() + n * 86_400_000).toISOString().slice(0, 10));
  return days.find((d) => !d.endsWith("-01")) ?? "";
}

const admin = (key: string, vars: Record<string, string> = {}) => tr("en", `admin:prices.${key}`, vars);

/** The dialog or page fits at every width of the responsive check, in both languages' layout. */
async function fits(page: Page, name: string): Promise<void> {
  for (const size of VIEWPORTS) {
    await page.setViewportSize(size);
    await expectNoHorizontalScroll(page);
    await snap(page, name);
  }
}

test.describe("@admin prices that change now", () => {
  test.describe.configure({ mode: "serial", timeout: 120_000 });
  test.afterAll(disposeApiClients);

  const stamp = String(Date.now()).slice(-6);
  const code = `E2E-NOW-${stamp}`;
  const listCode = `E2ENOW${stamp}`;
  const day = laterDay();
  let serviceId = 0;

  test("a single price starts now, and a stale draft total is told again before approval", async ({ browser }) => {
    const page = await pageAs(browser, "admin");
    const boss = await apiAs("admin");
    const cash = (await seededCatalog()).price_lists.CASH ?? 0;
    serviceId = (
      await boss.post<{ id: number }>("/api/catalog/services", {
        code,
        name_en: `Price now ${stamp}`,
        name_ar: "خدمة بسعر جديد",
        kind: "procedure",
      })
    ).id;

    // 1. Prepared in a version of a later day, copied from the prices in effect, then started.
    const now = await boss.get<PriceList>(`/api/catalog/price-lists/${String(cash)}`);
    await boss.post(`/api/catalog/price-lists/${String(cash)}/versions`, {
      effective_from: day,
      copy_from_id: now.current_version_id,
    });
    await setPrefs(page, { theme: "light", lang: "en" });
    await page.goto(`/administration/price-lists/${String(cash)}`);
    await page.getByTestId(`version-${day}`).click();
    await expect(page.getByTestId(`version-${day}`)).toHaveAttribute("aria-current", "true");
    await page.getByRole("button", { name: admin("addService") }).first().click();
    let dialog = page.getByRole("dialog");
    await dialog.getByRole("searchbox").fill(code);
    await dialog.getByRole("combobox", { name: admin("service") }).click();
    await page.getByRole("option", { name: new RegExp(code) }).click();
    await dialog.getByLabel(admin("unitPrice")).fill("9000");
    await dialog.getByRole("button", { name: tr("en", "actions.save") }).click();
    await expect(dialog).toBeHidden();
    await page.getByRole("searchbox").fill(code);
    // Unsaved prices are not part of what would start: save them first.
    await page.getByTestId(`price-${code}`).fill("10000");
    await expect(page.getByTestId("start-version-now")).toBeDisabled();
    await page.getByRole("button", { name: admin("saveChanges") }).click();
    await expect(page.getByTestId("start-version-now")).toBeEnabled();

    await page.getByTestId("start-version-now").click();
    dialog = page.getByRole("dialog");
    await expect(dialog.getByText(admin("nowTitle"))).toBeVisible();
    await dialog.getByRole("button", { name: admin("startNowConfirm") }).click();
    await expect(dialog.getByText(tr("en", "validation.required"))).toBeVisible();
    await fits(page, "price-start-now");
    await dialog.getByLabel(admin("nowReason")).fill("Exchange rate rose");
    await dialog.getByRole("button", { name: admin("startNowConfirm") }).click();
    await expect(dialog).toBeHidden();
    await expect(page.getByTestId("version-started-now")).toContainText("Exchange rate rose");
    await expect(page.getByText(admin("lockedTitle"))).toBeVisible();
    await expect(page.getByTestId(`version-${day}`)).toHaveCount(0);
    const started = await boss.get<PriceList>(`/api/catalog/price-lists/${String(cash)}`);
    const current = started.versions.find((v) => v.id === started.current_version_id);
    expect(current).toMatchObject({ started_at_once: true, start_reason: "Exchange rate rose" });

    // 2. The cashier drafts at 10,000; the price changes; the approval is refused and shows it.
    const { patient } = await createPatient();
    const { visit } = await createVisit({ patient });
    await orderLines({ visit, items: [{ service: code }] });
    const desk = await pageAs(browser, "cashier");
    await openVisit(desk, patient.file_no, visit.number);
    await desk.keyboard.press("F4");
    const draft = desk.getByTestId("draft-invoice");
    await expect(draft.getByTestId("invoice-totals")).toContainText(sdg("25000.00")); // with the visit

    const next = await boss.post<Version>(`/api/catalog/price-lists/${String(cash)}/versions`, {
      effective_from: day,
      copy_from_id: started.current_version_id,
    });
    await boss.put(`/api/catalog/versions/${String(next.id)}/items`, {
      items: [{ service_id: serviceId, unit_price: "12000" }],
    });
    await boss.post(`/api/catalog/versions/${String(next.id)}/start-now`, { reason: "Rose again" });

    await draft.getByTestId("approve-invoice").click();
    const confirm = desk.getByRole("alertdialog");
    await expect(confirm.getByTestId("approve-total")).toContainText(sdg("25000.00"));
    await confirm.getByRole("button", { name: t("cashier:invoice.approve") }).click();
    await expect(confirm.getByRole("alert")).toContainText("27000.00");
    await expect(confirm.getByTestId("approve-total")).toContainText(sdg("27000.00"));
    await expect(draft).toBeAttached(); // still a draft
    await fits(desk, "cashier-total-changed");
    await confirm.getByRole("button", { name: t("cashier:invoice.approve") }).click();
    const invoice = desk.getByTestId("approved-invoice");
    await expect(invoice.getByTestId("invoice-totals")).toContainText(sdg("27000.00"));
    await desk.context().close();
  });

  test("a percentage and an imported sheet take effect at once", async ({ browser }) => {
    const page = await pageAs(browser, "admin");
    const boss = await apiAs("admin");
    const cash = (await seededCatalog()).price_lists.CASH ?? 0;
    const source = await boss.get<PriceList>(`/api/catalog/price-lists/${String(cash)}`);
    const list = await boss.post<PriceList>("/api/catalog/price-lists", {
      code: listCode,
      name_en: `Contract now ${stamp}`,
      name_ar: "عقد فوري",
      kind: "payer",
    });
    await boss.post(`/api/catalog/price-lists/${String(list.id)}/versions`, {
      start_now: true,
      reason: "New contract",
      copy_from_id: source.current_version_id,
    });

    // The percentage: previewed, said to apply at once, then in effect.
    await setPrefs(page, { theme: "light", lang: "ar" });
    const ar = (key: string, vars: Record<string, string> = {}) => tr("ar", `admin:prices.${key}`, vars);
    await page.goto(`/administration/price-lists/${String(list.id)}`);
    await page.getByRole("button", { name: ar("bulk") }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel(ar("percent")).fill("10");
    await dialog.getByRole("radio", { name: ar("startAtOnce") }).click();
    await dialog.getByRole("button", { name: ar("preview") }).click();
    await expect(dialog.getByText(tr("ar", "validation.required"))).toBeVisible();
    await dialog.getByLabel(ar("nowReason")).fill("ارتفاع سعر الصرف");
    await fits(page, "price-bulk-now");
    await dialog.getByRole("button", { name: ar("preview") }).click();
    await expect(dialog.getByText(ar("nowTitle"))).toBeVisible();
    await fits(page, "price-bulk-now-preview");
    await dialog.getByTestId("bulk-apply").click();
    await expect(dialog).toBeHidden();
    await expect(page.getByTestId("version-started-now")).toContainText("ارتفاع سعر الصرف");
    await expect(page.getByTestId(/^version-now-/)).toHaveCount(2);
    await fits(page, "price-list-now");

    // The sheet: it starts when the import is confirmed.
    await setPrefs(page, { theme: "light", lang: "en" });
    const ops = (key: string, vars: Record<string, string> = {}) => tr("en", `ops:imports.${key}`, vars);
    await page.goto("/administration/imports");
    await page.locator("#import-kind-prices").click();
    await page.getByRole("combobox", { name: ops("priceList") }).click();
    await page.getByRole("option", { name: `Contract now ${stamp}` }).click();
    await page.locator("#import-start-now").click();
    await page.locator("#import-file").setInputFiles(await importSheet("prices", [[code, 13000]]));
    const check = page.getByRole("button", { name: ops("check") });
    await expect(check).toBeDisabled(); // no reason yet
    await page.getByLabel(ops("startReason")).fill("Supplier list");
    await fits(page, "import-prices-now");
    await check.click();
    await expect(page.getByText(ops("nowTitle", { list: listCode }))).toBeVisible();
    await fits(page, "import-prices-now-review");
    await page.getByRole("button", { name: ops("confirm"), exact: true }).click();
    await page
      .getByRole("alertdialog")
      .getByRole("button", { name: ops("confirmNowButton") })
      .click();
    await expect(page.getByRole("alertdialog")).toBeHidden();
    const after = await boss.get<PriceList>(`/api/catalog/price-lists/${String(list.id)}`);
    const current = after.versions.find((v) => v.id === after.current_version_id);
    expect(current).toMatchObject({ started_at_once: true, start_reason: "Supplier list" });
    const items = await boss.get<{ items: { unit_price: string }[] }>(
      `/api/catalog/versions/${String(after.current_version_id)}/items?q=${code}`,
    );
    expect(items.items[0]?.unit_price).toBe("13000.00");
  });
});
