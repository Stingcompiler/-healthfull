/** Named aliases of the payables API schemas (generated from openapi.json, never hand-written). */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];

export type PayableOptions = S["PayableOptionsOut"];
export type PayableCategory = S["PayableCategoryOut"];
export type SupplierRow = S["PayableSupplierRowOut"];
export type SupplierAccount = S["PayableSupplierOut"];
export type SupplierOpenItem = S["PayableOpenItemOut"];
export type SupplierAccountEntry = S["PayableEntryOut"];
export type SupplierAging = S["PayableAgingOut"];
export type Voucher = S["PayableVoucherOut"];
export type VoucherDetail = S["PayableVoucherDetailOut"];
export type VoucherIn = S["PayableVoucherIn"];
export type VoucherTransferIn = S["PayableBankIn"];
export type VoucherStatus = Voucher["status"];
export type VoucherKind = Voucher["kind"];
export type MoneyRoute = Voucher["route"];
export type Drawer = S["PayableDrawerOut"];
export type DrawerExpenseIn = S["PayableDrawerExpenseIn"];
export type DoctorPayable = S["PayableStatementOut"];

export const AGE_BUCKETS = ["days_0_30", "days_31_60", "days_61_90", "days_over_90"] as const;
