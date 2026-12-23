import { PRICE_STATUSES, type PriceStatus } from "../types";

export interface MarginSearch {
  /** Opens the margin list on one status (the manager's alert opens it on "below cost"). */
  status?: PriceStatus;
}

export function marginSearch(raw: Record<string, unknown>): MarginSearch {
  const status = PRICE_STATUSES.find((s) => s === raw.status);
  return status ? { status } : {};
}
