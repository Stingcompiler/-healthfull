import { describe, expect, it } from "vitest";

import type { TemperatureLog } from "../types";
import { parseTemperature } from "./qty";
import { logEntries } from "./temperature-log";

const reading = (id: number, read_at: string) => ({ id, read_at }) as TemperatureLog["readings"][number];

describe("the log of a place", () => {
  it("puts a gap between the readings around it and a decision where it was made", () => {
    const entries = logEntries({
      readings: [reading(3, "2026-12-03T08:00:00Z"), reading(1, "2026-12-01T08:00:00Z")],
      gaps: [{ start: "2026-12-01T08:00:00Z", end: "2026-12-03T08:00:00Z", open: false }],
      reviews: [{ id: 9, decided_at: "2026-12-03T09:00:00Z" } as TemperatureLog["reviews"][number]],
    });
    expect(entries.map((e) => e.key)).toEqual(["review-9", "reading-3", "gap-2026-12-01T08:00:00Z", "reading-1"]);
  });
});

describe("a temperature typed by hand", () => {
  it("takes Arabic digits, the Arabic decimal mark and any minus sign", () => {
    expect(parseTemperature("5")).toBe("5");
    expect(parseTemperature(" 5.4 ")).toBe("5.4");
    expect(parseTemperature("٥٫٤")).toBe("5.4");
    expect(parseTemperature("−18")).toBe("-18");
    expect(parseTemperature("-١٨٫٥")).toBe("-18.5");
    expect(parseTemperature("+4")).toBe("4");
  });

  it("refuses what is not one, two decimals included", () => {
    for (const bad of ["", "-", "warm", "5.55", "5,5x", "1234", "5-", "--5x"]) {
      expect(parseTemperature(bad), bad).toBeNull();
    }
  });
});
