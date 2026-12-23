/**
 * Doctor fee share (FEATURES 5.14, 12.12), end to end: the accountant finds the injection a nurse
 * marked as done, records which doctor did it, prepares the month's statement and cannot approve
 * it; the manager approves it and it is numbered and frozen; the Excel export is a real workbook.
 * The doctor sees none of it, in the menu or by address, because the permission is off by
 * default. A rule is added, changed from tomorrow and cancelled before it starts.
 */
import { readFileSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import { E2E_PASSWORD } from "../../fixtures/users";
import { apiLoginAs, disposeApiClients, fixture, setPrefs } from "../../helpers";
import { choose, pageAs, rowAction, sdg, t, unzip } from "../claims/kit";

interface ShareCase {
  doctor: { id: number; username: string; name_en: string };
  month: string;
  patient: { id: number; file_no: string };
  visit: { id: number; number: string };
}

const confirm = (page: Page, key: string) =>
  page.getByRole("alertdialog").getByRole("button", { name: t(key), exact: true }).click();

test.describe("@doctorshares statements", () => {
  test.describe.configure({ timeout: 120_000 });
  test.afterAll(disposeApiClients);

  test("record the doctor, prepare, approve by someone else, export", async ({ browser }) => {
    const made = await fixture<ShareCase>("doctor_share_case", {});
    const accountant = await pageAs(browser, "accountant");

    // The injection was marked by a nurse: a person says whose work it was.
    await accountant.goto(`/doctor-shares/unassigned?month=${made.month}`);
    const line = accountant.locator("tr").filter({ hasText: made.patient.file_no });
    await expect(line).toHaveCount(1);
    await line.getByRole("checkbox").click();
    await accountant.getByTestId("assign").click();
    await choose(accountant, t("doctorshares:assign.doctor"), made.doctor.name_en);
    await accountant.getByTestId("assign-save").click();
    await expect(accountant.getByTestId("assign-dialog")).toBeHidden();
    await expect(line).toHaveCount(0);

    // 40% of 10,000 and of 2,000.
    await accountant.goto(`/doctor-shares?month=${made.month}`);
    await accountant.getByTestId("prepare-statements").click();
    const row = accountant.locator("tr").filter({ hasText: made.doctor.name_en });
    await expect(row).toContainText(sdg("4800.00"));
    await row.getByRole("button", { name: t("doctorshares:month.open", { doctor: made.doctor.name_en }) }).click();
    await expect(accountant.getByTestId("statement-totals")).toContainText(sdg("4800.00"));
    await expect(accountant.getByTestId("statement-approve")).toHaveCount(0);

    // A draft may be thrown away and prepared again: nothing was posted.
    await accountant.getByTestId("statement-discard").click();
    await confirm(accountant, "doctorshares:statement.discard");
    await expect(accountant).toHaveURL(/\/doctor-shares\?month=/);
    await expect(row).toHaveCount(0);
    await accountant.getByTestId("prepare-statements").click();
    await expect(row).toContainText(sdg("4800.00"));
    await row.getByRole("button", { name: t("doctorshares:month.open", { doctor: made.doctor.name_en }) }).click();
    await expect(accountant.getByTestId("statement-discard")).toBeVisible();
    const path = new URL(accountant.url()).pathname;

    const manager = await pageAs(browser, "manager");
    await manager.goto(path);
    await manager.getByTestId("statement-approve").click();
    await expect(manager.getByRole("alertdialog")).toContainText(sdg("4800.00"));
    await confirm(manager, "doctorshares:statement.approve");
    await expect(manager.getByTestId("statement-number")).toHaveText(/^DRS-\d{4}-\d+$/);
    await expect(manager.getByTestId("statement-approve")).toHaveCount(0);
    await expect(manager.getByTestId("statement-discard")).toHaveCount(0);

    const download = manager.waitForEvent("download");
    await manager.getByTestId("statement-export").click();
    const parts = unzip(readFileSync(await (await download).path()));
    const sheet = (parts.get("xl/worksheets/sheet1.xml") ?? "") + (parts.get("xl/sharedStrings.xml") ?? "");
    expect(sheet).toContain(made.doctor.name_en);
  });

  test("a doctor sees no statement and no amount by default", async ({ browser }) => {
    const made = await fixture<ShareCase>("doctor_share_case", {});
    const context = await browser.newContext();
    const page = await context.newPage();
    await apiLoginAs(context.request, made.doctor.username, E2E_PASSWORD);
    await setPrefs(page, { theme: "light", lang: "en" });
    await page.goto("/clinic");
    await expect(page.getByTestId("user-menu")).toBeVisible();
    await expect(page.getByTestId("nav-my-statements")).toHaveCount(0);
    await expect(page.getByTestId("nav-doctor-shares")).toHaveCount(0);
    for (const url of ["mine", "rules", `month?month=${made.month}`, `unassigned?month=${made.month}`])
      expect((await context.request.get(`/api/doctor_shares/${url}`)).status(), url).toBe(403);
    await context.close();
  });

  test("add a rule, change it from tomorrow, cancel the new one", async ({ browser }) => {
    const made = await fixture<ShareCase>("doctor_share_case", {});
    const page = await pageAs(browser, "manager");
    await page.goto("/doctor-shares/rules");
    const rows = page.locator("tr").filter({ hasText: made.doctor.name_en });
    await expect(rows).toHaveCount(1); // last month's, ended

    await page.getByTestId("add-rule").click();
    const dialog = page.getByTestId("rule-dialog");
    await choose(page, t("doctorshares:rules.doctor"), made.doctor.name_en);
    await dialog.getByRole("textbox", { name: t("doctorshares:rules.percent") }).fill("140");
    // Today: nothing was performed under a weaker rule, so the first rule may start at once.
    const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Khartoum" }).format(new Date());
    await dialog.getByLabel(t("doctorshares:rules.startsOn")).fill(today);
    await page.getByTestId("rule-save").click();
    await expect(dialog).toContainText(t("doctorshares:validation.percent"));
    await dialog.getByRole("textbox", { name: t("doctorshares:rules.percent") }).fill("35");
    await page.getByTestId("rule-save").click();
    await expect(dialog).toBeHidden();
    const active = rows.filter({ has: page.locator('[data-status="active"]') });
    await expect(active).toContainText("35%");

    await rowAction(page, active, t("doctorshares:rules.change"));
    await dialog.getByRole("textbox", { name: t("doctorshares:rules.percent") }).fill("45");
    await page.getByTestId("rule-save").click();
    await expect(dialog).toBeHidden();
    const next = rows.filter({ has: page.locator('[data-status="upcoming"]') });
    await expect(next).toContainText("45%");
    await expect(active).toContainText("35%");

    await rowAction(page, next, t("doctorshares:rules.cancel"));
    await confirm(page, "doctorshares:rules.cancel");
    await expect(next).toHaveCount(0);
  });
});
