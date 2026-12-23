/** The bank statement screen (FEATURES 6.10, ADR 0034): its address and the column form. */
import type { StatementInspect } from "../types";

/** What the screen shows: a list of claims or deposits, the loaded files, or the upload form. */
export const STATEMENT_VIEWS = ["ready", "review", "missing", "uncovered", "unclaimed", "statements", "load"] as const;
export type StatementView = (typeof STATEMENT_VIEWS)[number];

export interface StatementSearch {
  bank?: string;
  view?: StatementView;
}

export function parseStatementSearch(search: Record<string, unknown>): StatementSearch {
  const view = STATEMENT_VIEWS.find((v) => v === search.view);
  const bank = typeof search.bank === "string" ? search.bank.slice(0, 40) : "";
  return { ...(bank ? { bank } : {}), ...(view ? { view } : {}) };
}

/** What a column of the file may hold, in the order the form asks. */
export const STATEMENT_ROLES = [
  "date",
  "credit",
  "debit",
  "amount",
  "direction",
  "reference",
  "description",
  "sender",
] as const;
export type StatementRole = (typeof STATEMENT_ROLES)[number];

/** The columns as the server reads them; "" when the file has no such column. */
export type StatementLayout = Record<StatementRole, string> & { date_order: "" | "dmy" | "mdy" };

/** How the file writes money: columns for in and out, or one column with a sign or a mark. */
export type AmountShape = "separate" | "single";

export const AMOUNT_ROLES: Record<AmountShape, readonly StatementRole[]> = {
  separate: ["credit", "debit"],
  single: ["amount", "direction"],
};

/** The form's start: the bank's saved columns, else the guess, and only a proven date order. */
export function layoutFrom(inspected: StatementInspect): StatementLayout {
  const columns = inspected.layout.columns;
  const layout = { date_order: inspected.layout.date_order ?? "" } as StatementLayout;
  for (const role of STATEMENT_ROLES) layout[role] = columns[role] ?? "";
  return layout.date_order ? layout : withDateColumn(layout, layout.date, inspected);
}

/** Choose the date column; its values may prove whether the day or the month comes first. */
export function withDateColumn(layout: StatementLayout, column: string, inspected: StatementInspect): StatementLayout {
  const proven = inspected.columns.find((c) => c.name === column)?.date_order;
  return { ...layout, date: column, date_order: proven ?? layout.date_order };
}

export function amountShape(layout: StatementLayout): AmountShape {
  return layout.amount && !layout.credit ? "single" : "separate";
}

/** Keep one way of writing money: the columns of the other are cleared. */
export function withAmountShape(layout: StatementLayout, shape: AmountShape): StatementLayout {
  const next = { ...layout };
  for (const role of AMOUNT_ROLES[shape === "single" ? "separate" : "single"]) next[role] = "";
  return next;
}

/** The columns a file may lack without harm to the figures. */
export const OPTIONAL_ROLES: readonly StatementRole[] = ["reference", "description", "sender"];
/** The first and last day a statement covers. */
export const PERIOD_EDGES = ["from", "to"] as const;

/** Whether the server can be asked: a date, its order and one column of incoming money. */
export function layoutComplete(layout: StatementLayout): boolean {
  return Boolean(layout.date && layout.date_order && (layout.credit || layout.amount));
}
