/** Months as their first day, "YYYY-MM-01", the way the API names them. */

export function monthOf(day: string): string {
  return `${day.slice(0, 7)}-01`;
}

export function shiftMonth(month: string, by: number): string {
  const index = Number(month.slice(0, 4)) * 12 + Number(month.slice(5, 7)) - 1 + by;
  return `${String(Math.floor(index / 12)).padStart(4, "0")}-${String((index % 12) + 1).padStart(2, "0")}-01`;
}

/** The day after an ISO day (calendar arithmetic, no time zone). */
export function dayAfter(day: string): string {
  const next = new Date(`${day}T00:00:00Z`);
  next.setUTCDate(next.getUTCDate() + 1);
  return next.toISOString().slice(0, 10);
}

/** The month a screen shows, from its address. */
export interface MonthSearch {
  month?: string;
}

export function parseMonthSearch(search: Record<string, unknown>): MonthSearch {
  const month = search.month;
  return typeof month === "string" && /^20\d{2}-(0[1-9]|1[0-2])(-\d{2})?$/.test(month) ? { month: monthOf(month) } : {};
}
