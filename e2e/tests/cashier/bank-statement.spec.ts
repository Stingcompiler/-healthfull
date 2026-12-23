/**
 * Bank statement matching (FEATURES 6.10, ADR 0034): the accountant reads a file with the bank's
 * own columns under a title block, loads it, confirms the exact match from the list and the weak
 * one by choosing its deposit, and sees the transfer the bank does not have and the deposit
 * nobody recorded. Loading confirms nothing by itself, and the same file adds nothing twice.
 * The file's layout is invented: it is not a real bank's.
 */
import { expect, test, type Page } from "@playwright/test";

import {
  apiAs,
  createPatient,
  disposeApiClients,
  expectNoHorizontalScroll,
  openShift,
  pay,
  setPrefs,
  snap,
  type PaymentRef,
} from "../../helpers";
import { pageAs, sdg, t } from "./kit";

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

/** `daysAgo` in the center's calendar, as the API and as the file write it. */
function day(daysAgo: number): { iso: string; file: string } {
  const iso = new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Khartoum" }).format(
    new Date(Date.now() - daysAgo * 86_400_000),
  );
  const [y = "", m = "", d = ""] = iso.split("-");
  return { iso, file: `${d}/${m}/${y}` };
}

test.describe("@cashier bank statement", () => {
  test.describe.configure({ timeout: 180_000 });
  test.afterAll(disposeApiClients);

  test("a statement proposes, a person confirms, and what is missing shows", async ({ browser }) => {
    // ONB: no other fixture or spec takes a transfer at it.
    const bank = "ONB";
    const stamp = String(Date.now()).slice(-7);
    await openShift({ opening_float: "0", if_open: "reuse" });
    const on = day(3);
    const take = async (reference: string, amount: string): Promise<PaymentRef> => {
      const { patient } = await createPatient();
      const made = await pay({
        patient,
        amount,
        method: "bank_transfer",
        bank,
        reference,
        transfer_date: on.iso,
        allocate: "none",
      });
      return made.payment;
    };
    const exact = await take(`NB-${stamp}-1`, "15000");
    const weak = await take(`NB-${stamp}-2`, "8500");
    const missing = await take(`NB-${stamp}-3`, "9100");
    const file = {
      name: "june.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(
        [
          "كشف حساب,,,,",
          `الفترة,${on.file},,,`,
          "التاريخ,البيان,رقم العملية,مدين,دائن",
          `${on.file},تحويل وارد,NB${stamp}1,,"15,000.00"`,
          `${on.file},تحويل بلا مرجع,,,"8,500.00"`,
          `${on.file},تحويل من عثمان,NB${stamp}9,,"7,777.00"`,
          `${on.file},رسوم,,50,`,
          "الإجمالي,,,50,31277",
        ].join("\n"),
      ),
    };

    const page = await pageAs(browser, "accountant");
    await page.goto(`/cashier/bank-statement?bank=${bank}`);
    await expect(page.getByTestId("statement-covered")).toHaveText(t("cashier:statement.coversNothing"));
    const load = async (): Promise<void> => {
      // The button toggles; after a reload the address already shows the form.
      if (!page.url().includes("view=load")) await page.getByTestId("statement-upload").click();
      await page.locator("#statement-file").setInputFiles(file);
      await page.getByTestId("statement-read").click();
      await expect(page.getByTestId("statement-columns")).toBeVisible();
    };

    // The columns are guessed from the header words; the day comes first only if shown or chosen.
    await load();
    const columns = page.getByTestId("statement-columns");
    await expect(columns.getByRole("combobox", { name: t("cashier:statement.roles.credit") })).toHaveText("دائن");
    await columns.getByLabel(t("cashier:statement.upload.dmy")).check();
    await page.getByTestId("statement-check").click();
    const preview = page.getByTestId("statement-preview");
    await expect(preview).toContainText(sdg("31277.00"));
    await expect(preview.getByTestId("unread-rows").locator("li")).toHaveCount(1); // the totals row
    await fits(page, "bank-statement-preview");

    // The period printed on the statement, wider than its movements.
    await preview.getByLabel(t("cashier:statement.upload.from"), { exact: true }).fill(day(5).iso);
    await preview.getByLabel(t("cashier:statement.upload.to"), { exact: true }).fill(day(1).iso);
    await page.getByTestId("statement-load").click();

    // Loading confirmed nothing.
    await expect(page.getByTestId("statement-tab-ready")).toContainText("1");
    const accountant = await apiAs("accountant");
    const seen = await accountant.get<{ verification: string }>(`/api/payments/payments/${String(exact.id)}`);
    expect(seen.verification).toBe("pending");

    // The exact match: tick, note, confirm.
    const row = page.getByTestId("statement-match").filter({ hasText: exact.number });
    await expect(row).toContainText(`NB${stamp}1`);
    await page.getByTestId("select-all").click();
    await page.getByTestId("confirm-selected").click();
    const selection = page.getByTestId("confirm-selection-dialog");
    await selection.getByLabel(t("cashier:transfers.checked")).fill("June statement");
    await selection.getByRole("button", { name: t("cashier:statement.ready.confirm_one", { count: "1" }) }).click();
    await expect(page.getByText(t("cashier:statement.ready.done_one", { count: "1" }))).toBeVisible();
    await expect(row).toHaveCount(0);

    // The weak one is not in that list: its deposit is chosen by hand.
    await page.getByTestId("statement-tab-review").click();
    const review = page.getByTestId("statement-match").filter({ hasText: weak.number });
    await expect(review).toHaveAttribute("data-grade", "weak");
    // On a phone the bank's text keeps a readable width: the amount and the button go below it.
    await page.setViewportSize({ width: 375, height: 812 });
    const text = await review.getByTestId("deposit-text").first().boundingBox();
    expect(text?.width ?? 0).toBeGreaterThan(200);
    await snap(page, "bank-statement-review");
    await page.setViewportSize({ width: 1280, height: 900 });
    await review.getByRole("button", { name: t("cashier:statement.review.confirm") }).click();
    const one = page.getByTestId("confirm-deposit-dialog");
    await one.getByLabel(t("cashier:transfers.checked")).fill("Called the sender");
    await one.getByRole("button", { name: t("cashier:transfers.confirm"), exact: true }).click();
    await expect(review).toHaveCount(0);

    // What the bank does not have, and what nobody recorded.
    await page.getByTestId("statement-tab-missing").click();
    await expect(page.getByTestId("statement-match").filter({ hasText: missing.number })).toContainText(
      t("cashier:statement.missing.covered"),
    );
    await page.getByTestId("statement-tab-unclaimed").click();
    await expect(page.getByTestId("unclaimed-deposit").filter({ hasText: `NB${stamp}9` })).toContainText(
      sdg("7777.00"),
    );

    // The same file again: the columns are remembered and nothing is new.
    await load();
    await expect(columns).toContainText(t("cashier:statement.upload.columnsSaved"));
    await page.getByTestId("statement-check").click();
    await expect(preview).toContainText(t("cashier:statement.upload.nothingNew"));

    // The same screens in Arabic.
    await setPrefs(page, { theme: "light", lang: "ar" });
    await load();
    await page.getByTestId("statement-check").click();
    await expect(preview).toBeVisible();
    await fits(page, "bank-statement-preview");
    await page.goto(`/cashier/bank-statement?bank=${bank}&view=missing`);
    await expect(page.getByTestId("statement-match").first()).toBeVisible();
    await fits(page, "bank-statement-missing");

    // Leave no pending transfer behind for the queue specs.
    await accountant.post(`/api/payments/payments/${String(missing.id)}/confirm`, { note: "Seen in the bank app" });
  });

  test("a cashier has no statement screen", async ({ browser }) => {
    const page = await pageAs(browser, "cashier");
    await page.goto("/cashier");
    await expect(page.getByTestId("cashier-nav-workspace")).toBeVisible();
    await expect(page.getByTestId("cashier-nav-bankStatement")).toHaveCount(0);
  });
});
