/**
 * Confirmed money before performing (ADR 0033): a forged "approved" notice buys nothing. With
 * the policy on for a service kind, a line paid by an unconfirmed transfer waits; every desk
 * says why and what to do; confirming the transfer releases it without a reload.
 */
import { expect, test, type Browser, type Page } from "@playwright/test";

import {
  apiAs,
  approveInvoice,
  createPatient,
  createVisit,
  disposeApiClients,
  expectNoHorizontalScroll,
  orderLines,
  pay,
  setPrefs,
  snap,
  tr,
} from "../../helpers";
import type { SeedUser } from "../../fixtures/users";
import { lineState, openVisit, pageAs, t } from "./kit";

type Policy = Record<string, unknown>;

const WIDTHS = [
  { width: 375, height: 812 },
  { width: 768, height: 1024 },
  { width: 1280, height: 900 },
] as const;

/** No horizontal scroll at the three widths; screenshots in Arabic, the staff's language. */
async function everyWidth(page: Page, name: string, ready: string): Promise<void> {
  await setPrefs(page, { theme: "light", lang: "ar" });
  for (const size of WIDTHS) {
    await page.setViewportSize(size);
    await expect(page.locator(ready).first()).toBeVisible();
    await page.waitForLoadState("networkidle");
    await expectNoHorizontalScroll(page);
    await snap(page, `g3-${name}`);
  }
  await page.setViewportSize({ width: 1280, height: 900 });
  await setPrefs(page, { theme: "light", lang: "en" });
}

test.describe("@cashier confirmed money", () => {
  test.describe.configure({ mode: "serial", timeout: 240_000 });
  let policy: Policy | null = null;

  test.beforeAll(async () => {
    policy = await (await apiAs("admin")).get<Policy>("/api/core/policy");
  });
  test.afterAll(async () => {
    if (policy) await (await apiAs("admin")).put("/api/core/policy", policy);
    await disposeApiClients();
  });

  async function deskAt(browser: Browser, who: SeedUser, path: string): Promise<Page> {
    const page = await pageAs(browser, who);
    await page.goto(path);
    return page;
  }

  test("the administrator chooses which services wait", async ({ browser }) => {
    expect(policy?.confirmed_money_kinds).toEqual([]); // off until chosen
    const page = await deskAt(browser, "admin", "/administration/policies");
    const group = page.getByRole("group", { name: t("admin:policies.confirmedMoney") });
    for (const kind of ["consultation", "lab", "procedure", "drug", "consumable"]) {
      const box = group.getByLabel(t(`admin:kinds.${kind}`), { exact: true });
      await expect(box).not.toBeChecked();
      await box.check();
    }
    await expect(group.getByRole("checkbox")).toHaveCount(5); // no bed days
    await page.getByRole("button", { name: t("admin:common.save") }).click();
    await expect(page.getByText(t("admin:policies.saved"))).toBeVisible();
    const saved = await (await apiAs("admin")).get<Policy>("/api/core/policy");
    expect(saved.confirmed_money_kinds).toEqual(["consultation", "consumable", "drug", "lab", "procedure"]);
    await everyWidth(page, "policies", "#pol-confirmed");
    await page.context().close();
  });

  test("a line paid by an unconfirmed transfer waits everywhere, until it is confirmed", async ({ browser }) => {
    const { patient } = await createPatient();
    const { visit } = await createVisit({ patient, coverage: "cash" });
    await orderLines({
      visit,
      items: [{ service: "DRG-PARA500", quantity: 10 }, { service: "LAB-CBC" }, { service: "PRC-ECG" }],
    });
    const { invoice } = await approveInvoice({ visit });
    const { payment } = await pay({ invoice, method: "bank_transfer" });
    expect(payment.verification).toBe("pending");
    const waits = (page: Page, service: string) =>
      page.getByTestId("awaiting-line").filter({ hasText: patient.file_no }).filter({ hasText: service });

    // The pharmacist searches for the patient: not in the queue, and the page says why.
    const pharmacist = await deskAt(browser, "pharmacist", "/pharmacy");
    await pharmacist.getByTestId("queue-scan").fill(visit.number);
    await expect(waits(pharmacist, "Paracetamol")).toBeVisible();
    await expect(pharmacist.getByTestId("awaiting-confirmation")).toContainText(tr("en", "awaiting.hint"));
    await expect(pharmacist.getByTestId("queue-visit")).toHaveCount(0);

    const lab = await deskAt(browser, "labtech", `/lab?q=${visit.number}`);
    await expect(waits(lab, "CBC").or(waits(lab, "blood count"))).toBeVisible();
    const nurse = await deskAt(browser, "nurse", "/nursing");
    await nurse.getByRole("searchbox").fill(patient.file_no);
    await expect(waits(nurse, "Electrocardiogram")).toBeVisible();

    // Reception: the consultation cannot be called, and is not shown as unpaid.
    const reception = await deskAt(browser, "reception", "/queue");
    const token = reception.locator("tr").filter({ hasText: patient.file_no });
    await expect(token.getByTestId("fee-awaiting")).toBeVisible();
    await expect(reception.getByTestId("queue-awaiting")).toBeVisible();

    // The cashier's invoice says the services wait.
    const cashier = await pageAs(browser, "cashier");
    await openVisit(cashier, patient.file_no, visit.number);
    await expect(cashier.getByTestId("invoice-awaiting")).toBeVisible();
    await expect(cashier.locator(lineState("awaiting_confirmation"))).toHaveCount(4);

    // The doctor sees the status, and no amount.
    const doctor = await deskAt(browser, "doctor", `/clinic/visits/${String(visit.id)}`);
    await doctor.getByTestId("tab-orders").click();
    await expect(doctor.locator('[data-slot="status-badge"][data-status="awaiting_confirmation"]').first()).toBeVisible();
    await expect(doctor.locator("#main")).not.toContainText("SDG");

    const sup = await deskAt(browser, "cashsup", "/cashier/transfers");
    const transfer = sup.locator("tr").filter({ hasText: payment.reference });
    await expect(transfer.getByTestId("transfer-waiting")).toContainText("Paracetamol");

    await everyWidth(pharmacist, "pharmacy", '[data-testid="awaiting-line"]');
    await everyWidth(lab, "lab", '[data-testid="awaiting-line"]');
    await everyWidth(nurse, "nursing", '[data-testid="awaiting-line"]');
    await everyWidth(reception, "queue", '[data-testid="queue-awaiting"]');
    await everyWidth(sup, "transfers", '[data-testid="transfer-waiting"]');
    await everyWidth(cashier, "cashier", "#main h1");

    // The bank statement shows the money: the supervisor confirms.
    await transfer.getByRole("button", { name: tr("en", "table.rowActions") }).click();
    await sup.getByRole("menuitem", { name: t("cashier:transfers.confirm") }).click();
    const dialog = sup.getByTestId("confirm-transfer-dialog");
    await expect(dialog.getByTestId("transfer-waiting")).toBeVisible();
    await dialog.getByLabel(t("cashier:transfers.checked")).fill("Seen in the bank statement");
    await dialog.getByRole("button", { name: t("cashier:transfers.confirm") }).click();
    await expect(transfer).toHaveCount(0);

    // Every desk gets the patient without a reload.
    const soon = { timeout: 25_000 };
    await pharmacist.getByTestId("queue-scan").fill(visit.number);
    await expect(pharmacist.locator(`[data-visit-number="${visit.number}"]`)).toBeVisible(soon);
    await expect(waits(pharmacist, "Paracetamol")).toHaveCount(0);
    await expect(waits(lab, "")).toHaveCount(0, soon);
    await expect(lab.locator("tr").filter({ hasText: patient.file_no })).toBeVisible();
    await expect(waits(nurse, "Electrocardiogram")).toHaveCount(0, soon);
    await expect(token.getByTestId("fee-awaiting")).toHaveCount(0, soon);
    for (const page of [pharmacist, lab, nurse, reception, cashier, doctor, sup]) await page.context().close();
  });

  test("cash never waits, and a supervisor's authorization is the only way past a waiting line", async () => {
    const boss = await apiAs("cashsup");
    const { patient } = await createPatient();
    const { visit } = await createVisit({ patient, coverage: "cash" });
    const [cash] = await orderLines({ visit, items: [{ service: "PRC-INJ" }] });
    const first = await approveInvoice({ visit, services: ["PRC-INJ"] });
    await pay({ invoice: first.invoice, method: "cash" });
    const [held] = await orderLines({ visit, items: [{ service: "PRC-ECG" }] });
    const second = await approveInvoice({ visit, services: ["PRC-ECG"] });
    await pay({ invoice: second.invoice, method: "card" });
    if (!cash || !held) throw new Error("no lines ordered");

    const nurse = await apiAs("nurse");
    const done = (id: number) => `/api/orders/procedures/${String(id)}/done`;
    await nurse.post(done(cash.id), { note: "" });
    await expect(nurse.post(done(held.id), { note: "" })).rejects.toThrow(/LINE_AWAITING_CONFIRMATION/);
    await boss.post("/api/orders/perform-first", {
      line_ids: [held.id],
      kind: "emergency",
      reason: "EMERGENCY",
      note: "Chest pain",
      approval_reference: "",
      requested_by_id: null,
    });
    await nurse.post(done(held.id), { note: "" });
  });
});
