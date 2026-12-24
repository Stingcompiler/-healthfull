import { createRoute, type AnyRoute } from "@tanstack/react-router";

import { CategoriesPage } from "./pages/CategoriesPage";
import { DoctorPayoutsPage } from "./pages/DoctorPayoutsPage";
import { DrawerPayoutsPage } from "./pages/DrawerPayoutsPage";
import { SupplierPage } from "./pages/SupplierPage";
import { SupplierPrintPage } from "./pages/SupplierPrintPage";
import { SuppliersPage } from "./pages/SuppliersPage";
import { VoucherPage } from "./pages/VoucherPage";
import { VoucherPrintPage } from "./pages/VoucherPrintPage";
import { VouchersPage } from "./pages/VouchersPage";

/** Supplier debts, expenses and payouts, mounted under the authenticated app layout. */
export function routes<TParent extends AnyRoute>(parent: TParent) {
  const suppliers = createRoute({ getParentRoute: () => parent, path: "/payables", component: SuppliersPage });
  const supplier = createRoute({
    getParentRoute: () => parent,
    path: "/payables/suppliers/$supplierId",
    component: SupplierPage,
  });
  const supplierPrint = createRoute({
    getParentRoute: () => parent,
    path: "/payables/suppliers/$supplierId/print",
    component: SupplierPrintPage,
  });
  const vouchers = createRoute({ getParentRoute: () => parent, path: "/payables/vouchers", component: VouchersPage });
  const voucher = createRoute({
    getParentRoute: () => parent,
    path: "/payables/vouchers/$voucherId",
    component: VoucherPage,
  });
  const voucherPrint = createRoute({
    getParentRoute: () => parent,
    path: "/payables/vouchers/$voucherId/print",
    component: VoucherPrintPage,
  });
  const doctors = createRoute({
    getParentRoute: () => parent,
    path: "/payables/doctors",
    component: DoctorPayoutsPage,
  });
  const categories = createRoute({
    getParentRoute: () => parent,
    path: "/payables/categories",
    component: CategoriesPage,
  });
  /** A cashier's screen: it sits with the other cashier tabs. */
  const drawer = createRoute({ getParentRoute: () => parent, path: "/cashier/payouts", component: DrawerPayoutsPage });
  return [suppliers, supplier, supplierPrint, vouchers, voucher, voucherPrint, doctors, categories, drawer] as const;
}
