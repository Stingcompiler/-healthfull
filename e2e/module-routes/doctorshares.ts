/**
 * Doctor fee share screens for the responsive matrix. Every screen is checked with data in it:
 * the backend fixture `doctor_shares_screens` builds, once for the run, last month's approved
 * statement, a draft and a service without a doctor. The doctor's own view is opened by the
 * approved statement's doctor, who also holds the admin role.
 */
import type { Locator, Page } from "@playwright/test";

import { E2E_PASSWORD } from "../fixtures/users";
import { apiLoginAs, fixture, setPrefs, type Lang, type Theme } from "../helpers";
import { appRoute, type AppRoute } from "../route-kit";

interface StatementRef {
  id: number;
  number: string | null;
  doctor: { id: number; username: string; name_en: string };
}

interface Screens {
  month: string;
  approved: StatementRef;
  draft: StatementRef;
}

let screens: Promise<Screens> | undefined;

/** The screens' data, built once per worker (the fixture itself is idempotent). */
export function shareScreens(): Promise<Screens> {
  screens ??= fixture<Screens>("doctor_shares_screens", {});
  return screens;
}

/** The first loaded row of a list: a card on phones, a table row from md up. */
function firstRow(page: Page, cardTestId: string): Locator {
  return page
    .locator(
      `[data-testid="${cardTestId}"], ` +
        '[data-slot="data-table"][data-mode="table"] tbody tr:not(:has([data-slot="skeleton"])):not(:has(td[colspan]))',
    )
    .first();
}

/**
 * Signs the test's page in as the approved statement's doctor, in the theme and language the test
 * has just saved for the admin (the server profile wins over the browser's cache).
 */
async function asDoctor(page: Page): Promise<void> {
  const { approved } = await shareScreens();
  const admin = (await (await page.context().request.get("/api/auth/me")).json()) as {
    theme: Theme;
    language: Lang;
  };
  // Without the admin's cookies: signing in over them would end the session every test shares.
  await page.context().clearCookies();
  await apiLoginAs(page.context().request, approved.doctor.username, E2E_PASSWORD);
  await setPrefs(page, { theme: admin.theme, lang: admin.language });
}

const approvedPath = async (prefix: string, suffix = "") =>
  `${prefix}/${String((await shareScreens()).approved.id)}${suffix}`;

export const routes: readonly AppRoute[] = [
  appRoute("doctor-shares", "/doctor-shares", {
    resolve: async () => `/doctor-shares?month=${(await shareScreens()).month}`,
    ready: (page) => firstRow(page, "share-row"),
  }),
  appRoute("doctor-shares-unassigned", "/doctor-shares/unassigned", {
    resolve: async () => `/doctor-shares/unassigned?month=${(await shareScreens()).month}`,
    ready: (page) => page.getByTestId("choose-line").first(),
  }),
  appRoute("doctor-shares-rules", "/doctor-shares/rules", {
    resolve: async () => {
      await shareScreens();
      return "/doctor-shares/rules";
    },
    ready: (page) => page.getByTestId("share-value").first(),
  }),
  appRoute("doctor-shares-statement", "/doctor-shares/$statementId", {
    resolve: () => approvedPath("/doctor-shares"),
    ready: (page) => page.getByTestId("share-value").first(),
  }),
  appRoute("doctor-shares-draft", "/doctor-shares/$statementId", {
    resolve: async () => `/doctor-shares/${String((await shareScreens()).draft.id)}`,
    ready: (page) => page.getByTestId("statement-approve"),
  }),
  appRoute("doctor-shares-print", "/doctor-shares/$statementId/print", {
    resolve: () => approvedPath("/doctor-shares", "/print"),
    ready: (page) => page.getByTestId("statement-print"),
  }),
  appRoute("my-statements", "/my-statements", {
    prepare: asDoctor,
    ready: (page) => firstRow(page, "my-statement"),
  }),
  appRoute("my-statement", "/my-statements/$statementId", {
    resolve: () => approvedPath("/my-statements"),
    prepare: asDoctor,
    ready: (page) => page.getByTestId("share-value").first(),
  }),
  appRoute("my-statement-print", "/my-statements/$statementId/print", {
    resolve: () => approvedPath("/my-statements", "/print"),
    prepare: asDoctor,
    ready: (page) => page.getByTestId("statement-print"),
  }),
];
