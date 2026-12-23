/**
 * Contract guard: the report catalog the screens list is the backend's registry
 * (backend/apps/reports/registry.py): same keys, same areas, same permission per report. A
 * report added on one side only, or listed under another code, fails here.
 */
import { describe, expect, it } from "vitest";

import { en } from "@/i18n/resources";

import { REPORT_AREAS, REPORT_CATALOG, REPORT_PERMISSIONS, reportPermissions } from "./catalog";

const sources = import.meta.glob<string>("../../../../backend/apps/reports/registry.py", {
  query: "?raw",
  import: "default",
  eager: true,
});
const registry = Object.values(sources)[0];

interface BackendEntry {
  key: string;
  area: string;
  permissions: string[];
}

function backendEntries(text: string): BackendEntry[] {
  const entries: BackendEntry[] = [];
  for (const spec of text.split("ReportSpec(").slice(1)) {
    const head = /^\s*"([a-z_]+)",\s*"([a-z_]+)",\s*"([a-z_.]+)"/.exec(spec);
    if (!head) continue;
    const also = /also=\(([^)]*)\)/.exec(spec)?.[1] ?? "";
    const further = [...also.matchAll(/"([a-z_.]+)"/g)].map((m) => m[1] ?? "");
    entries.push({ key: head[1] ?? "", area: head[2] ?? "", permissions: [head[3] ?? "", ...further] });
  }
  return entries;
}

describe.skipIf(registry === undefined)("report catalog", () => {
  const backend = backendEntries(registry ?? "");

  it("reads the backend registry (the scan itself works)", () => {
    expect(backend.length).toBeGreaterThanOrEqual(14);
  });

  it("lists exactly the backend's reports with the same area and permissions", () => {
    const front = REPORT_CATALOG.map((r) => ({ key: r.key, area: r.area, permissions: reportPermissions(r) }));
    const sort = (a: BackendEntry, b: BackendEntry) => a.key.localeCompare(b.key);
    expect([...front].sort(sort)).toEqual([...backend].sort(sort));
  });

  it("uses only known areas and reports.view_* codes", () => {
    for (const entry of REPORT_CATALOG) {
      expect(REPORT_AREAS).toContain(entry.area);
      expect(entry.permission).toMatch(/^reports\.view_[a-z]+$/);
    }
    expect(backend.find((r) => r.key === "gross_margin")?.permissions).toEqual([
      "reports.view_finance",
      "reports.view_stock",
    ]);
    expect(REPORT_PERMISSIONS).not.toContain("reports.view_dashboard");
  });

  it("has a title and a description for every report", () => {
    for (const entry of REPORT_CATALOG) {
      expect(en.reports.catalog[entry.key].title).toBeTruthy();
      expect(en.reports.catalog[entry.key].description).toBeTruthy();
    }
  });
});
