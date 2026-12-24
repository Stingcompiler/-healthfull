import { describe, expect, it } from "vitest";

import { dayAfter, monthOf, parseMonthSearch, shiftMonth } from "./months";

describe("months", () => {
  it("steps over year ends", () => {
    expect(shiftMonth("2026-12-01", 1)).toBe("2027-01-01");
    expect(shiftMonth("2026-01-01", -1)).toBe("2025-12-01");
    expect(shiftMonth("2026-03-01", -15)).toBe("2024-12-01");
  });

  it("knows the first day and the next day", () => {
    expect(monthOf("2026-02-28")).toBe("2026-02-01");
    expect(dayAfter("2028-02-28")).toBe("2028-02-29");
    expect(dayAfter("2026-12-31")).toBe("2027-01-01");
  });

  it("takes a month from the address and nothing else", () => {
    expect(parseMonthSearch({ month: "2026-11" })).toEqual({ month: "2026-11-01" });
    expect(parseMonthSearch({ month: "2026-11-17" })).toEqual({ month: "2026-11-01" });
    for (const month of ["2026-13", "x", 5, undefined, "2026-1", "2026-11-17T00"])
      expect(parseMonthSearch({ month })).toEqual({});
  });
});
