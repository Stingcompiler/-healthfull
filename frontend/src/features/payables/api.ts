/**
 * TanStack Query hooks of supplier debts, expenses and doctor payouts (ARCHITECTURE 5.5). Every
 * rule and every amount is the server's: these hooks only fetch, send and refresh.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "@/lib/api/client";

import type { DrawerExpenseIn, MoneyRoute, VoucherIn, VoucherKind, VoucherStatus, VoucherTransferIn } from "./types";

const all = ["payables"] as const;

export const PAGE_SIZE = 25;

// --- reads ------------------------------------------------------------------------------------

export function usePayableOptions(enabled = true) {
  return useQuery({
    queryKey: [...all, "options"],
    queryFn: () => unwrap(api.GET("/api/payables/options")),
    enabled,
  });
}

export function useSupplierAccounts() {
  return useQuery({
    queryKey: [...all, "suppliers"],
    queryFn: () => unwrap(api.GET("/api/payables/suppliers")),
  });
}

export function useSupplierAccount(supplierId: number) {
  return useQuery({
    queryKey: [...all, "supplier", supplierId],
    queryFn: () =>
      unwrap(api.GET("/api/payables/suppliers/{supplier_id}", { params: { path: { supplier_id: supplierId } } })),
  });
}

export function useSupplierEntries(supplierId: number, page: number, pageSize = PAGE_SIZE) {
  return useQuery({
    queryKey: [...all, "entries", supplierId, page, pageSize],
    queryFn: () =>
      unwrap(
        api.GET("/api/payables/suppliers/{supplier_id}/entries", {
          params: { path: { supplier_id: supplierId }, query: { page, page_size: pageSize } },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

export function useExpenseCategories() {
  return useQuery({
    queryKey: [...all, "categories"],
    queryFn: () => unwrap(api.GET("/api/payables/categories")),
  });
}

export interface VoucherFilters {
  page: number;
  status?: VoucherStatus;
  kind?: VoucherKind;
  q?: string;
}

export function useVouchers(filters: VoucherFilters) {
  return useQuery({
    queryKey: [...all, "vouchers", filters],
    queryFn: () =>
      unwrap(
        api.GET("/api/payables/vouchers", {
          params: {
            query: {
              page: filters.page,
              page_size: PAGE_SIZE,
              status: filters.status ?? null,
              kind: filters.kind ?? null,
              ...(filters.q ? { q: filters.q } : {}),
            },
          },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

const voucherPath = (voucherId: number) => ({ params: { path: { voucher_id: voucherId } } });

export function useVoucher(voucherId: number) {
  return useQuery({
    queryKey: [...all, "voucher", voucherId],
    queryFn: () => unwrap(api.GET("/api/payables/vouchers/{voucher_id}", voucherPath(voucherId))),
  });
}

export function useDrawer() {
  return useQuery({
    queryKey: [...all, "drawer"],
    queryFn: () => unwrap(api.GET("/api/payables/drawer")),
  });
}

export function useDoctorPayables(filters: { page: number; openOnly?: boolean; statementId?: number }, enabled = true) {
  return useQuery({
    queryKey: [...all, "doctor-statements", filters],
    queryFn: () =>
      unwrap(
        api.GET("/api/payables/doctor-statements", {
          params: {
            query: {
              page: filters.page,
              page_size: PAGE_SIZE,
              open_only: filters.openOnly ?? false,
              statement_id: filters.statementId ?? null,
            },
          },
        }),
      ),
    placeholderData: keepPreviousData,
    enabled,
  });
}

// --- commands ---------------------------------------------------------------------------------

/**
 * A command touches a voucher, an account, a drawer or a receipt's debt, and any of them may be
 * on another screen: the module, the shift and the pharmacy's receipts are read again, after a
 * refusal too (somebody else may have paid meanwhile).
 */
function usePayablesMutation<TArgs, TResult>(fn: (args: TArgs) => Promise<TResult>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSettled: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: all }),
        queryClient.invalidateQueries({ queryKey: ["cashier"] }),
        queryClient.invalidateQueries({ queryKey: ["pharmacy"] }),
      ]);
    },
  });
}

export function useStartAccounts() {
  return usePayablesMutation(() => unwrap(api.POST("/api/payables/start")));
}

export function useAddOpening() {
  return usePayablesMutation(
    ({ supplierId, ...body }: { supplierId: number; amount: string; dated: string; note: string }) =>
      unwrap(
        api.POST("/api/payables/suppliers/{supplier_id}/openings", {
          params: { path: { supplier_id: supplierId } },
          body,
        }),
      ),
  );
}

export function useReverseOpening() {
  return usePayablesMutation(({ entryId, reason }: { entryId: number; reason: string }) =>
    unwrap(
      api.POST("/api/payables/entries/{entry_id}/reverse", {
        params: { path: { entry_id: entryId } },
        body: { reason },
      }),
    ),
  );
}

export function useSpendAdvance() {
  return usePayablesMutation((supplierId: number) =>
    unwrap(
      api.POST("/api/payables/suppliers/{supplier_id}/use-advance", {
        params: { path: { supplier_id: supplierId } },
      }),
    ),
  );
}

export function useSaveCategory() {
  return usePayablesMutation(
    ({ id, active, ...names }: { id: number | null; name_ar: string; name_en: string; active: boolean }) =>
      id === null
        ? unwrap(api.POST("/api/payables/categories", { body: names }))
        : unwrap(
            api.PUT("/api/payables/categories/{category_id}", {
              params: { path: { category_id: id } },
              body: { ...names, active },
            }),
          ),
  );
}

export function useCreateVoucher() {
  return usePayablesMutation((body: VoucherIn) => unwrap(api.POST("/api/payables/vouchers", { body })));
}

export function useApproveVoucher() {
  return usePayablesMutation((voucherId: number) =>
    unwrap(api.POST("/api/payables/vouchers/{voucher_id}/approve", voucherPath(voucherId))),
  );
}

export function useRejectVoucher() {
  return usePayablesMutation(({ voucherId, note }: { voucherId: number; note: string }) =>
    unwrap(api.POST("/api/payables/vouchers/{voucher_id}/reject", { ...voucherPath(voucherId), body: { note } })),
  );
}

export function usePayVoucher() {
  return usePayablesMutation(({ voucherId, transfer }: { voucherId: number; transfer: VoucherTransferIn | null }) =>
    unwrap(api.POST("/api/payables/vouchers/{voucher_id}/pay", { ...voucherPath(voucherId), body: { transfer } })),
  );
}

export function useReverseVoucher() {
  return usePayablesMutation(({ voucherId, reason, route }: { voucherId: number; reason: string; route: MoneyRoute }) =>
    unwrap(
      api.POST("/api/payables/vouchers/{voucher_id}/reverse", {
        ...voucherPath(voucherId),
        body: { reason, route },
      }),
    ),
  );
}

export function useDrawerExpense() {
  return usePayablesMutation((body: DrawerExpenseIn) => unwrap(api.POST("/api/payables/drawer/expenses", { body })));
}

export function usePayFromDrawer() {
  return usePayablesMutation((voucherId: number) =>
    unwrap(api.POST("/api/payables/drawer/{voucher_id}/pay", voucherPath(voucherId))),
  );
}

export function useWithdrawVoucher() {
  return usePayablesMutation(({ voucherId, note }: { voucherId: number; note: string }) =>
    unwrap(api.POST("/api/payables/drawer/{voucher_id}/withdraw", { ...voucherPath(voucherId), body: { note } })),
  );
}
