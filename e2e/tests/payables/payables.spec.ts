/**
 * Supplier debts, expenses and payouts (FEATURES 6.13, 8.16), end to end: the accountant asks to
 * pay two receipts of a supplier and cannot approve it; the manager approves, the accountant
 * records the transfer, the debt is gone, and a reversal brings it back. A cashier pays an
 * expense a manager approved with their own login at the desk: it leaves the expected cash and
 * shows on the shift report. A receipt can be paid in cash on delivery, and goods of a posted
 * receipt go back to the supplier. A doctor sees none of it.
 */
import { expect, test, type Page } from "@playwright/test";

import { E2E_PASSWORD, USERS } from "../../fixtures/users";
import {
  apiAs,
  disposeApiClients,
  fixture,
  openShift,
  snap,
  tr,
} from "../../helpers";
import { noShift, sdg } from "../cashier/kit";
import { choose, pageAs, rowAction, t } from "../claims/kit";

interface SupplierCase {
  supplier: { id: number; code: string; name_en: string };
  receipts: { id: number; number: string }[];
}

const confirm = (page: Page, key: string) =>
  page
    .getByRole("alertdialog")
    .getByRole("button", { name: t(key), exact: true })
    .click();

test.describe("@payables", () => {
  test.describe.configure({ timeout: 150_000 });
  test.afterAll(disposeApiClients);

  test("request, approve, pay by transfer and reverse a supplier payment", async ({
    browser,
  }) => {
    const made = await fixture<SupplierCase>("supplier_case", {});
    const [first, second] = made.receipts;
    if (!first || !second) throw new Error("supplier_case made no receipts");
    const accountant = await pageAs(browser, "accountant");
    const account = `/payables/suppliers/${String(made.supplier.id)}`;
    await accountant.goto(account);
    await expect(accountant.getByTestId("supplier-totals")).toContainText(
      sdg("15000.00"),
    );
    await expect(accountant.getByTestId("supplier-aging")).toContainText(
      sdg("10000.00"),
    );

    await accountant.getByTestId("pay-supplier").click();
    const dialog = accountant.getByTestId("voucher-dialog");
    await dialog
      .getByRole("radio", { name: t("payables:voucher.choose") })
      .click();
    for (const receipt of [first, second])
      await dialog
        .getByTestId("debt-option")
        .filter({ hasText: receipt.number })
        .getByRole("checkbox")
        .click();
    // Part of the second receipt.
    await dialog
      .getByLabel(t("payables:voucher.payOf", { document: second.number }))
      .fill("2000");
    await expect(dialog.getByTestId("debt-picker")).toContainText(
      sdg("12000.00"),
    );
    await dialog
      .getByRole("radio", { name: t("payables:route.bankLong") })
      .click();
    await accountant.getByTestId("voucher-save").click();
    await expect(accountant.getByTestId("voucher-amount")).toContainText(
      sdg("12000.00"),
    );
    // The accountant asks; someone else decides.
    await expect(accountant.getByTestId("voucher-approve")).toHaveCount(0);
    await expect(accountant.getByTestId("voucher-pay")).toHaveCount(0);
    const path = new URL(accountant.url()).pathname;

    const manager = await pageAs(browser, "manager");
    await manager.goto(path);
    await manager.getByTestId("voucher-approve").click();
    await confirm(manager, "payables:detail.approve");
    await expect(manager.getByTestId("voucher-decided")).toBeVisible();

    await accountant.reload();
    await accountant.getByTestId("voucher-pay").click();
    await choose(
      accountant,
      t("payables:transfer.bank"),
      "Bank of Khartoum (Bankak)",
    );
    await accountant
      .getByLabel(t("payables:transfer.reference"))
      .fill(`PAY-${made.supplier.code}`);
    await accountant
      .getByRole("dialog")
      .getByRole("button", { name: t("payables:detail.payBank") })
      .click();
    await expect(accountant.getByTestId("voucher-paid")).toContainText(
      `PAY-${made.supplier.code}`,
    );
    await accountant.goto(account);
    await expect(accountant.getByTestId("supplier-totals")).toContainText(
      sdg("3000.00"),
    );

    await manager.reload();
    await manager.getByTestId("voucher-reverse").click();
    const reverse = manager.getByRole("dialog");
    await reverse
      .getByLabel(t("reason.code"))
      .fill("The bank returned the transfer");
    await reverse
      .getByRole("button", { name: t("payables:detail.reverse") })
      .click();
    await expect(manager.getByTestId("voucher-reversal")).toContainText(
      "The bank returned the transfer",
    );
    await accountant.reload();
    await expect(accountant.getByTestId("supplier-totals")).toContainText(
      sdg("15000.00"),
    );
  });

  test("a cashier pays an expense from the drawer and the shift report shows it", async ({
    browser,
  }) => {
    await noShift("cashier");
    await openShift({ opening_float: "20000" });
    const page = await pageAs(browser, "cashier");
    await page.goto("/cashier/payouts");
    await expect(page.getByTestId("drawer-cash")).toContainText(
      sdg("20000.00"),
    );
    const payee = `Generator shop ${String(Date.now())}`;
    const fill = async (amount: string) => {
      await page.getByTestId("new-drawer-expense").click();
      const dialog = page.getByRole("dialog");
      await dialog
        .getByRole("combobox", { name: t("payables:voucher.category") })
        .click();
      await page.getByRole("option").first().click();
      await dialog.getByLabel(t("payables:voucher.amount")).fill(amount);
      await dialog.getByLabel(t("payables:voucher.payee")).fill(payee);
      await dialog.getByLabel(t("payables:voucher.description")).fill("Diesel");
      await dialog.getByRole("switch").click();
      await dialog
        .getByLabel(t("approver.username"))
        .fill(USERS.manager.username);
      await dialog.getByLabel(t("approver.password")).fill(E2E_PASSWORD);
      await dialog
        .getByRole("button", { name: t("payables:drawer.payNow") })
        .click();
      return dialog;
    };
    // More than the drawer holds: refused, and nothing is written.
    const refused = await fill("20000.01");
    await expect(refused.getByRole("alert")).toBeVisible();
    await refused
      .getByRole("button", { name: tr("en", "actions.cancel") })
      .click();
    const dialog = await fill("4500");
    await expect(dialog).toBeHidden();
    await expect(page.getByTestId("drawer-cash")).toContainText(
      sdg("15500.00"),
    );
    await expect(page.getByTestId("drawer-mine")).toContainText(payee);
    await page.goto("/cashier/shift");
    await expect(page.getByTestId("report-paid-out")).toContainText(payee);
    await expect(page.getByTestId("report-paid-out")).toContainText(
      sdg("4500.00"),
    );
    await snap(page, "payables-shift-report");

    // Only the drawer's own screen is theirs.
    const cashier = await apiAs("cashier");
    for (const url of ["suppliers", "vouchers", "doctor-statements"])
      await expect(
        cashier.get(`/api/payables/${url}`),
        url,
      ).rejects.toMatchObject({ status: 403 });
    await expect(page.getByTestId("nav-payables")).toHaveCount(0);
  });

  test("goods go back to the supplier and the debt goes down", async ({
    browser,
  }) => {
    const made = await fixture<SupplierCase>("supplier_case", {});
    const [receipt] = made.receipts;
    if (!receipt) throw new Error("supplier_case made no receipts");
    const pharmacist = await pageAs(browser, "pharmacist");
    await pharmacist.goto("/pharmacy/receipts");
    await pharmacist
      .locator("tr")
      .filter({ hasText: receipt.number })
      .getByRole("button")
      .first()
      .click();
    await expect(pharmacist.getByTestId("receipt-owed")).toContainText(
      sdg("10000.00"),
    );
    await pharmacist.getByTestId("receipt-return").click();
    const dialog = pharmacist.getByTestId("return-dialog");
    await dialog.getByTestId("return-units").fill("101");
    await dialog.getByTestId("return-submit").click();
    await expect(dialog.getByRole("alert")).toContainText(
      t("pharmacy:receipts.returnNothing"),
    );
    await dialog.getByTestId("return-units").fill("30");
    await dialog.getByTestId("return-note").fill("Broken strips");
    await snap(pharmacist, "payables-return-dialog");
    await dialog.getByTestId("return-submit").click();
    await expect(dialog).toBeHidden();

    const manager = await pageAs(browser, "manager");
    await manager.goto("/pharmacy/adjustments");
    const row = manager.locator("tr").filter({ hasText: receipt.number });
    await rowAction(manager, row, t("pharmacy:adjustments.approve"));
    await manager
      .getByRole("dialog")
      .getByRole("button", { name: t("pharmacy:adjustments.approve") })
      .click();
    await expect(manager.getByRole("dialog")).toBeHidden();
    await manager.goto(`/payables/suppliers/${String(made.supplier.id)}`);
    await expect(manager.getByTestId("supplier-totals")).toContainText(
      sdg("12000.00"),
    );
  });

  test("a doctor sees nothing of it", async ({ browser }) => {
    const page = await pageAs(browser, "doctor");
    await page.goto("/clinic");
    await expect(page.getByTestId("user-menu")).toBeVisible();
    await expect(page.getByTestId("nav-payables")).toHaveCount(0);
    const doctor = await apiAs("doctor");
    for (const url of [
      "suppliers",
      "vouchers",
      "categories",
      "drawer",
      "doctor-statements",
    ])
      await expect(
        doctor.get(`/api/payables/${url}`),
        url,
      ).rejects.toMatchObject({ status: 403 });
  });
});
