import { createRoute, type AnyRoute } from "@tanstack/react-router";

import { parseCashierSearch } from "./lib/search";
import { parseRefundSearch } from "./lib/refunds";
import { parseStatementSearch } from "./lib/statement";
import { BankStatementPage } from "./pages/BankStatementPage";
import { CashierPage } from "./pages/CashierPage";
import { CreditNotesPage } from "./pages/CreditNotesPage";
import { InvoicePrintPage } from "./pages/InvoicePrintPage";
import { PerformFirstPage } from "./pages/PerformFirstPage";
import { ReceiptCheckPage } from "./pages/ReceiptCheckPage";
import { ReceiptPage } from "./pages/ReceiptPage";
import { RefundPrintPage } from "./pages/RefundPrintPage";
import { RefundsPage } from "./pages/RefundsPage";
import { ReviewPage } from "./pages/ReviewPage";
import { ShiftDetailPage } from "./pages/ShiftDetailPage";
import { ShiftPage } from "./pages/ShiftPage";
import { TransfersPage } from "./pages/TransfersPage";

/** cashier module routes, mounted under the authenticated app layout. */
export function routes<TParent extends AnyRoute>(parent: TParent) {
  const index = createRoute({
    getParentRoute: () => parent,
    path: "/cashier",
    component: CashierPage,
    validateSearch: parseCashierSearch,
  });
  const shift = createRoute({ getParentRoute: () => parent, path: "/cashier/shift", component: ShiftPage });
  const shiftDetail = createRoute({
    getParentRoute: () => parent,
    path: "/cashier/shifts/$shiftId",
    component: ShiftDetailPage,
  });
  const review = createRoute({ getParentRoute: () => parent, path: "/cashier/review", component: ReviewPage });
  const transfers = createRoute({ getParentRoute: () => parent, path: "/cashier/transfers", component: TransfersPage });
  const bankStatement = createRoute({
    getParentRoute: () => parent,
    path: "/cashier/bank-statement",
    component: BankStatementPage,
    validateSearch: parseStatementSearch,
  });
  const creditNotes = createRoute({
    getParentRoute: () => parent,
    path: "/cashier/credit-notes",
    component: CreditNotesPage,
  });
  const refunds = createRoute({
    getParentRoute: () => parent,
    path: "/cashier/refunds",
    component: RefundsPage,
    validateSearch: parseRefundSearch,
  });
  const refundPrint = createRoute({
    getParentRoute: () => parent,
    path: "/cashier/refunds/$refundId/print",
    component: RefundPrintPage,
  });
  const performFirst = createRoute({
    getParentRoute: () => parent,
    path: "/cashier/perform-first",
    component: PerformFirstPage,
  });
  const receipt = createRoute({
    getParentRoute: () => parent,
    path: "/cashier/receipts/$paymentId",
    component: ReceiptPage,
    validateSearch: parseCashierSearch,
  });
  const receiptCheck = createRoute({
    getParentRoute: () => parent,
    path: "/cashier/receipt-check",
    component: ReceiptCheckPage,
    validateSearch: parseCashierSearch,
  });
  const invoicePrint = createRoute({
    getParentRoute: () => parent,
    path: "/cashier/invoices/$invoiceId/print",
    component: InvoicePrintPage,
  });
  return [
    index,
    shift,
    shiftDetail,
    review,
    transfers,
    bankStatement,
    creditNotes,
    refunds,
    refundPrint,
    performFirst,
    receipt,
    receiptCheck,
    invoicePrint,
  ] as const;
}
