import { z } from "zod";

import { isApiError } from "@/lib/api/errors";
import { vmsg } from "@/lib/validation";

import type { RefundRecipientIn } from "../types";

/** The lists of the refunds screen, in the order money moves; the address names the open one. */
export const REFUND_FILTERS = ["requested", "approved", "sending", "paid", "rejected", "all"] as const;
export type RefundFilter = (typeof REFUND_FILTERS)[number];

export interface RefundSearch {
  status?: RefundFilter;
}

export function parseRefundSearch(search: Record<string, unknown>): RefundSearch {
  const status = REFUND_FILTERS.find((f) => f === search.status);
  return status ? { status } : {};
}

const required = (max: number) => z.string().trim().min(1, vmsg("validation.required")).max(max);

export const recipientSchema = z.object({
  name: required(200),
  bank_name: required(100),
  account: required(60),
  explanation: z.string().trim().max(300),
});

export const EMPTY_RECIPIENT: RefundRecipientIn = { name: "", bank_name: "", account: "", explanation: "" };

/** The server compared the name with whoever paid and wants to hear why it is somebody else. */
export function needsExplanation(error: unknown): boolean {
  return isApiError(error) && error.code === "REFUND_RECIPIENT_DIFFERS";
}
