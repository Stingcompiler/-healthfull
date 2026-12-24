/**
 * Refund after a credit note (FEATURES 5.11, 6.7, FLOW 8): the cashier drafts a credit note
 * on an approved and paid invoice, a supervisor approves it (the released money opens a refund
 * request in the supervisor's name, ADR 0009), so a second person (the accountant) approves the
 * refund, and the cashier pays it in cash from their own shift. Or the drawer is short, and the
 * accountant sends it by bank transfer (FEATURES 6.14, ADR 0038).
 */
import { expect, test, type Page } from "@playwright/test";

import { disposeApiClients, fixture, paidVisit, tr } from "../../helpers";
import { choose, noShift, openVisit, pageAs, sdg, t } from "./kit";

test.describe("@cashier refund", () => {
  test.describe.configure({ timeout: 150_000 });
  test.afterAll(disposeApiClients);

  test("credit note, supervisor approval, accountant refund approval, cash refund", async ({ browser }) => {
    await noShift("cashier");
    // A consultation invoiced and paid in cash (15,000) in the cashier's new shift.
    const paid = await paidVisit();
    if (!paid.invoice || !paid.shift) throw new Error("paidVisit() returned no invoice or shift");

    const cashier = await pageAs(browser, "cashier");
    await openVisit(cashier, paid.patient.file_no, paid.visit.number);
    const invoice = cashier.getByTestId("approved-invoice");
    await invoice.getByTestId("open-credit-note").click();
    const dialog = cashier.getByTestId("credit-note-dialog");
    const qty = dialog.locator("[data-testid^=credit-qty-]").first();
    await choose(cashier, tr("en", "reason.code"), "Service cancelled");
    // No unit chosen: a validation message under the lines, not a system error.
    await dialog.getByRole("button", { name: t("cashier:creditNote.submit") }).click();
    await expect(dialog.getByTestId("credit-lines-error")).toHaveText(t("cashier:creditNote.chooseLines"));
    // More than the line holds is refused on the line itself.
    await qty.fill("5");
    await dialog.getByRole("button", { name: t("cashier:creditNote.submit") }).click();
    await expect(dialog.getByText(t("cashier:creditNote.qtyInvalid", { max: "1" }))).toBeVisible();
    // Arabic-Indic digits are read as the number they are.
    await qty.fill("١");
    await dialog.getByRole("button", { name: t("cashier:creditNote.submit") }).click();
    await expect(dialog.getByText(t("cashier:creditNote.createdTitle"))).toBeVisible();
    await dialog.getByRole("button", { name: tr("en", "actions.close") }).first().click();

    // The supervisor approves the credit note; a refund request opens for the released money.
    const sup = await pageAs(browser, "cashsup");
    await sup.goto("/cashier/credit-notes");
    const noteRow = sup.locator("tr").filter({ hasText: paid.invoice.number ?? "" });
    await expect(noteRow).toBeVisible();
    await noteRow.getByRole("button", { name: tr("en", "table.rowActions") }).click();
    await sup.getByRole("menuitem", { name: t("cashier:creditNotes.approve") }).click();
    await sup.getByTestId("approve-credit-note").click();
    await expect(noteRow).toHaveCount(0);

    // The supervisor asked for the refund, so a second person (the accountant) approves it.
    const accountant = await pageAs(browser, "accountant");
    await accountant.goto("/cashier/refunds");
    const refundRow = accountant.locator("tr").filter({ hasText: paid.patient.full_name_en });
    await expect(refundRow).toBeVisible();
    await expect(refundRow).toContainText(sdg("15000.00"));
    await expect(refundRow).toContainText("Hala Ibrahim");
    await refundRow.getByRole("button", { name: tr("en", "table.rowActions") }).click();
    await accountant.getByRole("menuitem", { name: t("cashier:refunds.approve") }).click();
    await accountant.getByRole("dialog").getByRole("button", { name: t("cashier:refunds.approve") }).click();
    await expect(refundRow).toHaveCount(0);
    await accountant.context().close();

    // The cashier pays it in cash from their open shift.
    await cashier.goto("/cashier/refunds");
    await cashier.getByRole("tab", { name: t("cashier:refunds.status.approved") }).click();
    const payRow = cashier.locator("tr").filter({ hasText: paid.patient.full_name_en });
    await payRow.getByRole("button", { name: tr("en", "table.rowActions") }).click();
    await cashier.getByRole("menuitem", { name: t("cashier:refunds.pay") }).click();
    await cashier.getByRole("alertdialog").getByRole("button", { name: t("cashier:refunds.pay") }).click();
    await expect(payRow).toHaveCount(0);

    // The refund shows in the shift report and leaves the drawer.
    await cashier.goto("/cashier/shift");
    await expect(cashier.getByTestId("shift-report")).toContainText(t("cashier:report.refundsPaid"));
    await expect(cashier.getByTestId("shift-report")).toContainText(sdg("15000.00"));
    await cashier.context().close();
    await sup.context().close();
  });

  test("a refund the drawer cannot pay is sent by bank transfer, and comes back", async ({ browser }) => {
    await noShift("cashier");
    const paid = await paidVisit();
    if (!paid.invoice) throw new Error("paidVisit() returned no invoice");
    await fixture("refund_requested", { invoice: paid.invoice.id });

    const act = async (page: Page, status: string, action: string) => {
      await page.goto(`/cashier/refunds?status=${status}`);
      const row = page.locator("tr").filter({ hasText: paid.patient.full_name_en });
      await row.getByRole("button", { name: tr("en", "table.rowActions") }).click();
      await page.getByRole("menuitem", { name: t(action) }).click();
    };
    const row = (page: Page) => page.locator("tr").filter({ hasText: paid.patient.full_name_en });

    // The cashier names the account; somebody else's name needs an explanation.
    const cashier = await pageAs(browser, "cashier");
    await act(cashier, "requested", "cashier:refunds.toTransfer");
    const dialog = cashier.getByRole("dialog");
    await dialog.getByLabel(t("cashier:refunds.recipient.name")).fill("Osman Ali Mohamed");
    await dialog.getByLabel(t("cashier:refunds.recipient.bank")).fill("Bankak");
    await dialog.getByLabel(t("cashier:refunds.recipient.account")).fill("0912345678");
    await dialog.getByRole("button", { name: t("cashier:refunds.request") }).click();
    await dialog.getByLabel(t("cashier:refunds.recipient.explanation")).fill("Her brother, she has no account");
    await dialog.getByRole("button", { name: t("cashier:refunds.request") }).click();
    await expect(dialog).toHaveCount(0);
    // Whoever only asked sees the last digits of the account.
    await expect(row(cashier)).toContainText("5678");
    await expect(row(cashier)).not.toContainText("0912345678");

    const sup = await pageAs(browser, "cashsup");
    await act(sup, "requested", "cashier:refunds.approve");
    await expect(row(sup)).toContainText("0912345678");
    await sup
      .getByRole("dialog")
      .getByRole("button", { name: t("cashier:refunds.approve") })
      .click();
    await expect(row(sup)).toHaveCount(0);

    // One person takes it to the bank's app, then records the transfer.
    const accountant = await pageAs(browser, "accountant");
    await act(accountant, "approved", "cashier:refunds.start");
    await accountant
      .getByRole("alertdialog")
      .getByRole("button", { name: t("cashier:refunds.start") })
      .click();
    await expect(row(accountant)).toContainText("Her brother, she has no account");
    await expect(
      accountant.getByRole("tab", { name: t("cashier:refunds.status.sending"), selected: true }),
    ).toBeVisible();
    await act(accountant, "sending", "cashier:refunds.complete");
    await choose(accountant, t("cashier:refunds.sentFrom"), "Bank of Khartoum (Bankak)");
    const reference = `OUT-${paid.visit.number}`;
    await accountant.getByLabel(t("cashier:refunds.reference")).fill(reference);
    await accountant
      .getByRole("dialog")
      .getByRole("button", { name: t("cashier:refunds.complete") })
      .click();
    await expect(row(accountant)).toHaveCount(0);

    // The receipt; the drawer never gave the money.
    await act(cashier, "paid", "cashier:refunds.print.action");
    await expect(cashier.getByTestId("refund-print")).toContainText(reference);
    await expect(cashier.getByTestId("refund-print")).not.toContainText("0912345678");

    // The bank returned it: the money is the patient's credit again.
    await act(sup, "paid", "cashier:refunds.reverse");
    await sup.getByRole("dialog").getByLabel(t("cashier:refunds.why")).fill("Account closed");
    await sup
      .getByRole("dialog")
      .getByRole("button", { name: t("cashier:refunds.reverse") })
      .click();
    await expect(row(sup)).toContainText(t("cashier:refunds.status.returned"));
    await cashier.context().close();
    await sup.context().close();
    await accountant.context().close();
  });
});
