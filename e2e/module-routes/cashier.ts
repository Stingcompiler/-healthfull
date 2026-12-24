/**
 * Cashier, billing and shifts screens for the responsive matrix, besides /cashier (listed in
 * e2e/routes.ts). Owned by the cashier module. Screens with parameters share one paid visit
 * (invoice, cash payment and the seed cashier's shift), built once per worker. The queues and
 * shift screens are checked with data in them (backend fixture `cashier_screens`, built once
 * for the run as the e2e admin, who views the matrix): each `ready` waits for loaded content,
 * never for the page heading alone (it renders before the data).
 */
import type { Locator, Page } from "@playwright/test";

import {
  approveInvoice,
  createPatient,
  createVisit,
  fixture,
  orderLines,
  paidVisit,
  pay,
  type PaidVisitResult,
} from "../helpers";
import { appRoute, type AppRoute } from "../route-kit";

let paid: Promise<PaidVisitResult> | undefined;

function paidOnce(): Promise<PaidVisitResult> {
  paid ??= paidVisit();
  return paid;
}

interface Screens {
  open_shift: number;
  closed_shift: number;
  transfer: { id: number; number: string };
}

let screens: Promise<Screens> | undefined;

function screensOnce(): Promise<Screens> {
  screens ??= fixture<Screens>("cashier_screens", {});
  return screens;
}

let refunds: Promise<{ returned: number }> | undefined;

/** Refunds by bank transfer with long names, one in each state. */
function refundTransfersOnce(): Promise<{ returned: number }> {
  refunds ??= fixture<{ returned: number }>("refund_transfer_screens", {});
  return refunds;
}

let statementBank: Promise<string> | undefined;

/** The bank whose statement and claims fill every matching list. */
function statementBankOnce(): Promise<string> {
  statementBank ??= fixture<{ bank: string }>("bank_statement_screens", {}).then((r) => r.bank);
  return statementBank;
}

function required<T>(value: T | null, what: string): T {
  if (value === null) throw new Error(`paidVisit() returned no ${what}`);
  return value;
}

/** A visit on the 70% payer: one approved invoice still owed and one requested line. */
async function deskVisit(): Promise<string> {
  await fixture("cashier_payer", {});
  const { patient } = await createPatient({ payer: "CSH70" });
  const { visit } = await createVisit({ patient });
  await orderLines({
    visit,
    items: [{ service: "PRC-ECG" }, { service: "LAB-CBC" }],
  });
  await approveInvoice({ visit, services: ["CONS-GEN", "PRC-ECG"] });
  return `/cashier?visit=${String(visit.id)}`;
}

/**
 * A visit whose invoice is paid by a transfer still pending: the invoice lists the payment with
 * its "Pending verification" badge (the longest payment row at 375).
 */
async function deskTransferVisit(): Promise<string> {
  const { patient } = await createPatient();
  const { visit } = await createVisit({ patient });
  await approveInvoice({ visit });
  await pay({ visit, method: "bank_transfer", sender_name: "Osman Ali" });
  return `/cashier?visit=${String(visit.id)}`;
}

/** The first loaded row of a cashier queue: a card on phones, a table row from md up. */
function firstRow(page: Page, cardTestId: string): Locator {
  return page
    .locator(
      `[data-testid="${cardTestId}"], ` +
        '[data-slot="data-table"][data-mode="table"] tbody tr:not(:has([data-slot="skeleton"])):not(:has(td[colspan]))',
    )
    .first();
}

function statementRoute(name: string, view: string, testId: string): AppRoute {
  return appRoute(name, "/cashier/bank-statement", {
    resolve: async () => `/cashier/bank-statement?bank=${await statementBankOnce()}&view=${view}`,
    ready: (page) => page.getByTestId(testId).first(),
  });
}

/** One list of refunds, with a refund by transfer in it. */
function refundRoute(name: string, status: string): AppRoute {
  return appRoute(name, "/cashier/refunds", {
    resolve: async () => {
      await refundTransfersOnce();
      return `/cashier/refunds?status=${status}`;
    },
    ready: (page) => firstRow(page, "refund-row"),
  });
}

export const routes: readonly AppRoute[] = [
  appRoute("cashier-desk-visit", "/cashier", {
    resolve: deskVisit,
    ready: (page) => page.getByTestId("payment-panel"),
  }),
  appRoute("cashier-desk-transfer", "/cashier", {
    resolve: deskTransferVisit,
    ready: (page) => page.getByTestId("approved-invoice").locator('[data-status="pending_verification"]').first(),
  }),
  // The admin's open shift: report, a handover to the safe in transit, the close form.
  appRoute("cashier-shift", "/cashier/shift", {
    resolve: async () => {
      await screensOnce();
      return "/cashier/shift";
    },
    ready: (page) => page.getByTestId("handovers-in-transit"),
  }),
  appRoute("cashier-shift-report", "/cashier/shifts/$shiftId", {
    resolve: async () => `/cashier/shifts/${String(required((await paidOnce()).shift, "shift").id)}`,
    ready: (page) => page.getByTestId("shift-report"),
  }),
  // A closed shift with a variance, unreviewed: the manager's sign-off form shows.
  appRoute("cashier-shift-signoff", "/cashier/shifts/$shiftId", {
    resolve: async () => `/cashier/shifts/${String((await screensOnce()).closed_shift)}`,
    ready: (page) => page.getByTestId("review-form"),
  }),
  appRoute("cashier-review", "/cashier/review", {
    resolve: async () => {
      await screensOnce();
      return "/cashier/review";
    },
    ready: (page) => firstRow(page, "shift-row"),
  }),
  appRoute("cashier-transfers", "/cashier/transfers", {
    resolve: async () => {
      await screensOnce();
      return "/cashier/transfers";
    },
    ready: (page) => page.getByTestId("transfer-sender").first(),
  }),
  // Bank statement matching with something in every list, and the empty upload form.
  statementRoute("cashier-statement-ready", "ready", "statement-match"),
  statementRoute("cashier-statement-review", "review", "statement-match"),
  statementRoute("cashier-statement-missing", "missing", "statement-match"),
  statementRoute("cashier-statement-unclaimed", "unclaimed", "unclaimed-deposit"),
  statementRoute("cashier-statement-files", "statements", "statement-file"),
  statementRoute("cashier-statement-load", "load", "statement-read"),
  appRoute("cashier-credit-notes", "/cashier/credit-notes", {
    resolve: async () => {
      await screensOnce();
      return "/cashier/credit-notes";
    },
    ready: (page) => firstRow(page, "credit-note-row"),
  }),
  appRoute("cashier-refunds", "/cashier/refunds", {
    resolve: async () => {
      await screensOnce();
      return "/cashier/refunds";
    },
    ready: (page) => firstRow(page, "refund-row"),
  }),
  refundRoute("cashier-refunds-approved", "approved"),
  refundRoute("cashier-refunds-sending", "sending"),
  refundRoute("cashier-refunds-paid", "paid"),
  appRoute("cashier-refund-print", "/cashier/refunds/$refundId/print", {
    resolve: async () => `/cashier/refunds/${String((await refundTransfersOnce()).returned)}/print`,
    ready: (page) => page.getByTestId("refund-print"),
  }),
  appRoute("cashier-perform-first", "/cashier/perform-first"),
  appRoute("cashier-receipt", "/cashier/receipts/$paymentId", {
    resolve: async () => `/cashier/receipts/${String(required((await paidOnce()).payment, "payment").id)}`,
    ready: (page) => page.getByTestId("receipt"),
  }),
  appRoute("cashier-receipt-check", "/cashier/receipt-check", {
    resolve: async () => {
      const { transfer } = await screensOnce();
      return `/cashier/receipt-check?q=${encodeURIComponent(transfer.number)}`;
    },
    ready: (page) => page.getByTestId("receipt-check-result"),
  }),
  appRoute("cashier-invoice-print", "/cashier/invoices/$invoiceId/print", {
    resolve: async () => `/cashier/invoices/${String(required((await paidOnce()).invoice, "invoice").id)}/print`,
    ready: (page) => page.getByTestId("invoice-print"),
  }),
];
