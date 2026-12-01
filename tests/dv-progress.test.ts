import { describe, expect, it } from "vitest";
import { displayPercent, type ProgressItem } from "../src/lib/dv-progress";

const item = (over: Partial<ProgressItem>): ProgressItem => ({
  job_id: "1",
  account_id: "1",
  account_name: "SANDY MEAT SHOP",
  customer_number: null,
  requested_by: null,
  source: "crm_button",
  stage: "READING",
  label: "Reading the pages (OCR)",
  percent: 30,
  next_percent: 62,
  finished: false,
  outcome: null,
  documents: null,
  started_at: null,
  stage_since: new Date(0).toISOString(),
  review_id: null,
  review_number: null,
  ...over,
});

describe("live progress percent", () => {
  it("starts at the stage and creeps towards, never reaching, the next stage", () => {
    const i = item({});
    expect(displayPercent(i, 0)).toBe(30);
    const a = displayPercent(i, 10_000);
    const b = displayPercent(i, 60_000);
    expect(a).toBeGreaterThan(30);
    expect(b).toBeGreaterThanOrEqual(a);
    expect(displayPercent(i, 3_600_000)).toBeLessThan(62);
  });
  it("is full when finished and never above 99 while running", () => {
    expect(displayPercent(item({ finished: true, outcome: "ok" }), 0)).toBe(100);
    expect(displayPercent(item({ percent: 97, next_percent: 100 }), 9e9)).toBeLessThanOrEqual(99);
  });
});
