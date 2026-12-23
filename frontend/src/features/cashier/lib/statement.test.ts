import { describe, expect, it } from "vitest";

import type { StatementInspect } from "../types";
import {
  amountShape,
  layoutComplete,
  layoutFrom,
  parseStatementSearch,
  withAmountShape,
  withDateColumn,
} from "./statement";

function inspected(over: Partial<StatementInspect["layout"]> = {}): StatementInspect {
  return {
    header_row: 3,
    rows: [],
    columns: [
      { name: "Date", samples: ["13/06/2026"], date_order: "dmy" },
      { name: "Value date", samples: ["05/06/2026"], date_order: null },
      { name: "Credit", samples: ["5"], date_order: null },
    ],
    layout: { columns: { date: "Date", credit: "Credit" }, date_order: null, saved: false, ...over },
  };
}

describe("the statement column form", () => {
  it("starts from the guess and takes a date order only when the file proves it", () => {
    const layout = layoutFrom(inspected());
    expect(layout).toMatchObject({ date: "Date", credit: "Credit", reference: "", date_order: "dmy" });
    expect(layoutComplete(layout)).toBe(true);
    const unproven = layoutFrom(inspected({ columns: { date: "Value date", credit: "Credit" } }));
    expect(unproven.date_order).toBe("");
    expect(layoutComplete(unproven)).toBe(false);
  });

  it("keeps the bank's saved date order", () => {
    expect(layoutFrom(inspected({ date_order: "mdy", saved: true })).date_order).toBe("mdy");
  });

  it("follows the date column when another is chosen", () => {
    const start = layoutFrom(inspected({ columns: { date: "Value date" } }));
    expect(withDateColumn(start, "Date", inspected()).date_order).toBe("dmy");
    expect(withDateColumn({ ...start, date_order: "mdy" }, "Value date", inspected()).date_order).toBe("mdy");
  });

  it("sends one way of writing money, never both", () => {
    const start = { ...layoutFrom(inspected()), debit: "Debit" };
    expect(amountShape(start)).toBe("separate");
    const single = { ...withAmountShape(start, "single"), amount: "Amount" };
    expect(single).toMatchObject({ credit: "", debit: "", amount: "Amount" });
    expect(amountShape(single)).toBe("single");
    expect(withAmountShape(single, "separate").amount).toBe("");
  });
});

describe("parseStatementSearch", () => {
  it("keeps a bank and a known view only", () => {
    expect(parseStatementSearch({ bank: "BOK", view: "missing" })).toEqual({ bank: "BOK", view: "missing" });
    expect(parseStatementSearch({ bank: 5, view: "other", x: 1 })).toEqual({});
  });
});
