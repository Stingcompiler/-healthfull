/**
 * Supplier debts, expenses and payouts for the responsive matrix. Every screen is checked with
 * data in it: the backend fixture `payables_screens` builds, once for the run, a supplier with
 * a long name, aged debts and payments, vouchers in several states and an approved doctor
 * statement.
 */
import type { Locator, Page } from "@playwright/test";

import { fixture } from "../helpers";
import { appRoute, type AppRoute } from "../route-kit";

interface VoucherRef {
  id: number;
  number: string;
}

interface Screens {
  supplier: { id: number; name_ar: string; name_en: string };
  paid: VoucherRef;
  waiting: VoucherRef;
  today: string;
}

let screens: Promise<Screens> | undefined;

/** The screens' data, built once per worker (the fixture itself is idempotent). */
export function payableScreens(): Promise<Screens> {
  screens ??= fixture<Screens>("payables_screens", {});
  return screens;
}

const LOADED_ROW =
  '[data-slot="data-table"][data-mode="table"] tbody tr:not(:has([data-slot="skeleton"])):not(:has(td[colspan])), ' +
  '[data-slot="data-table-cards"] [role="listitem"]:not(:has([data-slot="skeleton"]))';

const firstRow = (page: Page): Locator => page.locator(LOADED_ROW).first();

const withData = (path: (s: Screens) => string) => async () =>
  path(await payableScreens());

export const routes: readonly AppRoute[] = [
  appRoute("payables", "/payables", {
    resolve: withData(() => "/payables"),
    ready: firstRow,
  }),
  appRoute("payables-supplier", "/payables/suppliers/$supplierId", {
    resolve: withData((s) => `/payables/suppliers/${String(s.supplier.id)}`),
    ready: firstRow,
  }),
  appRoute("payables-supplier-print", "/payables/suppliers/$supplierId/print", {
    resolve: withData(
      (s) => `/payables/suppliers/${String(s.supplier.id)}/print`,
    ),
    ready: (page) => page.getByTestId("supplier-print"),
  }),
  appRoute("payables-vouchers", "/payables/vouchers", {
    resolve: withData(() => "/payables/vouchers"),
    ready: firstRow,
  }),
  appRoute("payables-voucher", "/payables/vouchers/$voucherId", {
    resolve: withData((s) => `/payables/vouchers/${String(s.paid.id)}`),
    ready: (page) => page.getByTestId("voucher-bills"),
  }),
  appRoute("payables-voucher-waiting", "/payables/vouchers/$voucherId", {
    resolve: withData((s) => `/payables/vouchers/${String(s.waiting.id)}`),
    ready: (page) => page.getByTestId("voucher-approve"),
  }),
  appRoute("payables-voucher-print", "/payables/vouchers/$voucherId/print", {
    resolve: withData((s) => `/payables/vouchers/${String(s.paid.id)}/print`),
    ready: (page) => page.getByTestId("voucher-print"),
  }),
  appRoute("payables-doctors", "/payables/doctors", {
    resolve: withData(() => "/payables/doctors"),
    ready: firstRow,
  }),
  appRoute("payables-categories", "/payables/categories", { ready: firstRow }),
  appRoute("cashier-payouts", "/cashier/payouts", {
    resolve: withData(() => "/cashier/payouts"),
    ready: firstRow,
  }),
  appRoute("reports-operating-result", "/reports/$reportKey", {
    resolve: withData(() => "/reports/operating_result"),
    ready: firstRow,
  }),
  appRoute("reports-expenses", "/reports/$reportKey", {
    resolve: withData(() => "/reports/expenses"),
    ready: firstRow,
  }),
  appRoute("reports-supplier-debts", "/reports/$reportKey", {
    resolve: withData(() => "/reports/supplier_debts"),
    ready: firstRow,
  }),
];
